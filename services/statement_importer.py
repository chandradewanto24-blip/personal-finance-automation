"""Batch Auto-Import mutasi CSV Bank / E-Wallet dengan dry-run preview dan deduplikasi.

Prinsip arsitektur:
- Seluruh nominal dikonversi ke integer rupiah (`int`) via `Decimal` (tanpa `float`).
- Mendukung berbagai format kolom CSV bank/e-wallet Indonesia (kolom tunggal Amount + Type,
  atau kolom terpisah Debit & Kredit).
- Deteksi duplikat deterministik melalui `idempotency_hash` (SHA-256).
- Wajib dry-run preview terlebih dahulu tanpa menulis apa pun ke database sebelum commit.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from models.validators import ValidationError
from services.budget_service import BudgetControlService
from services.smart_parser import auto_categorize_description, detect_income_source

DATE_COL_ALIASES = ("date", "tanggal", "tgl", "transaction_date", "trx_date", "waktu")
DESC_COL_ALIASES = (
    "description",
    "deskripsi",
    "keterangan",
    "uraian",
    "merchant",
    "memo",
    "notes",
    "catatan",
    "berita",
)
AMOUNT_COL_ALIASES = ("amount", "nominal", "jumlah", "nilai", "total", "mutasi")
DEBIT_COL_ALIASES = ("debit", "keluar", "pengeluaran", "db", "uang_keluar")
CREDIT_COL_ALIASES = ("credit", "kredit", "masuk", "pemasukan", "cr", "uang_masuk")
TYPE_COL_ALIASES = ("type", "tipe", "jenis", "dc", "db_cr", "db/cr", "posisi", "mutasi_type")
CATEGORY_COL_ALIASES = ("category", "kategori")
REWARD_COL_ALIASES = ("is_reward", "reward")

CREDIT_TYPE_MARKERS = {"cr", "credit", "kredit", "masuk", "income", "pemasukan", "in", "+"}
DEBIT_TYPE_MARKERS = {"db", "dr", "debit", "debet", "keluar", "expense", "pengeluaran", "out", "-"}


@dataclass(frozen=True)
class CsvColumnMapping:
    """Pemetaan nama kolom CSV sumber ke field transaksi terstandar."""

    date_col: str | None = None
    description_col: str | None = None
    amount_col: str | None = None
    debit_col: str | None = None
    credit_col: str | None = None
    type_col: str | None = None
    category_col: str | None = None
    reward_col: str | None = None


@dataclass
class CsvImportPreviewRow:
    """Satu baris hasil analisis dry-run impor CSV sebelum commit."""

    row_number: int
    status: str  # "ready" | "duplicate" | "closed_period" | "error"
    kind: str  # "expense" | "income"
    entry_date: date | None
    amount: int | None
    description: str
    category_id: int | None
    category_name: str | None
    income_source: str | None
    is_reward: bool
    idempotency_hash: str | None
    message: str


@dataclass
class CsvImportPreview:
    """Ringkasan hasil dry-run preview impor CSV (tanpa mutasi database)."""

    headers: list[str]
    delimiter: str
    mapping: CsvColumnMapping
    account_id: int | None
    rows: list[CsvImportPreviewRow] = field(default_factory=list)

    @property
    def ready_rows(self) -> list[CsvImportPreviewRow]:
        return [r for r in self.rows if r.status == "ready"]

    @property
    def ready_count(self) -> int:
        return sum(1 for r in self.rows if r.status == "ready")

    @property
    def duplicate_count(self) -> int:
        return sum(1 for r in self.rows if r.status == "duplicate")

    @property
    def closed_period_count(self) -> int:
        return sum(1 for r in self.rows if r.status == "closed_period")

    @property
    def error_count(self) -> int:
        return sum(1 for r in self.rows if r.status == "error")

    @property
    def total_ready_expense(self) -> int:
        return sum(
            r.amount for r in self.rows if r.status == "ready" and r.kind == "expense" and r.amount
        )

    @property
    def total_ready_income(self) -> int:
        return sum(
            r.amount for r in self.rows if r.status == "ready" and r.kind == "income" and r.amount
        )


@dataclass
class CsvImportCommitResult:
    """Hasil eksekusi penyimpanan batch impor CSV ke database."""

    imported_expenses: int = 0
    imported_incomes: int = 0
    skipped_duplicates: int = 0
    skipped_closed_period: int = 0
    skipped_errors: int = 0
    errors: list[str] = field(default_factory=list)


def compute_idempotency_hash(
    *,
    kind: str,
    account_id: int | None,
    entry_date: date,
    amount: int,
    description: str,
    occurrence_index: int = 0,
) -> str:
    """Menghitung hash SHA-256 deterministik untuk pencegahan duplikat saat impor ulang."""
    normalized_desc = " ".join((description or "").lower().split())
    payload = (
        f"{kind.lower()}|{account_id or 0}|{entry_date.isoformat()}|"
        f"{int(amount)}|{normalized_desc}|{int(occurrence_index)}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _detect_delimiter(csv_text: str) -> str:
    sample = csv_text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        return dialect.delimiter
    except csv.Error:
        first_line = sample.splitlines()[0] if sample.splitlines() else ""
        if first_line.count(";") > first_line.count(","):
            return ";"
        if first_line.count("\t") > first_line.count(","):
            return "\t"
        return ","


def _match_header(headers: list[str], aliases: tuple[str, ...]) -> str | None:
    normalized = {h.strip().lower().replace(" ", "_"): h for h in headers}
    for alias in aliases:
        if alias in normalized:
            return normalized[alias]
    for alias in aliases:
        for norm_key, orig in normalized.items():
            if alias in norm_key:
                return orig
    return None


def detect_csv_columns(headers: list[str]) -> CsvColumnMapping:
    """Mendeteksi pemetaan kolom secara otomatis dari baris header CSV."""
    return CsvColumnMapping(
        date_col=_match_header(headers, DATE_COL_ALIASES),
        description_col=_match_header(headers, DESC_COL_ALIASES),
        amount_col=_match_header(headers, AMOUNT_COL_ALIASES),
        debit_col=_match_header(headers, DEBIT_COL_ALIASES),
        credit_col=_match_header(headers, CREDIT_COL_ALIASES),
        type_col=_match_header(headers, TYPE_COL_ALIASES),
        category_col=_match_header(headers, CATEGORY_COL_ALIASES),
        reward_col=_match_header(headers, REWARD_COL_ALIASES),
    )


def _parse_csv_date(raw: str) -> date | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    # Ambil bagian tanggal saja jika ada timestamp (misal "2026-11-15 10:30:00")
    date_part = cleaned.split("T")[0].split(" ")[0].strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue
    return None


def _parse_csv_rupiah(raw: str) -> tuple[int | None, bool]:
    """Mengurai nilai nominal CSV menjadi `(signed_integer_rupiah, is_valid_integer)`.

    Mendukung format Indonesia maupun internasional (`Rp 45.000`, `-35,000`, `45.000,00`, `45000.00`).
    Menolak angka desimal non-nol (misal `45000.55`) demi integritas integer rupiah.
    """
    text = (raw or "").strip()
    if not text or text in ("-", "--"):
        return None, True

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    if text.startswith("-"):
        negative = True
        text = text[1:].strip()
    elif text.startswith("+"):
        text = text[1:].strip()

    text = re.sub(r"(?i)^rp\.?\s*", "", text).replace(" ", "")
    if not text:
        return None, True

    # Deteksi pola desimal vs ribuan:
    # 1. Ada koma dan titik sekaligus: simbol terakhir adalah desimal (misal 1.250.000,00 atau 1,250,000.00)
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            normalized = text.replace(".", "").replace(",", ".")
        else:
            normalized = text.replace(",", "")
    elif "," in text:
        parts = text.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            normalized = f"{parts[0]}.{parts[1]}"
        else:
            normalized = text.replace(",", "")
    elif "." in text:
        parts = text.split(".")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            normalized = text
        else:
            normalized = text.replace(".", "")
    else:
        normalized = text

    try:
        dec = Decimal(normalized)
    except InvalidOperation:
        return None, False

    if not dec.is_finite():
        return None, False
    if dec != int(dec):
        return None, False

    val = int(dec)
    if negative:
        val = -val
    return val, True


def _parse_bool_flag(raw: str) -> bool:
    return (raw or "").strip().lower() in ("1", "true", "ya", "yes", "y", "reward")


def preview_csv_import(
    csv_content: str | bytes,
    *,
    service: BudgetControlService,
    account_id: int | None = None,
    mapping: CsvColumnMapping | None = None,
) -> CsvImportPreview:
    """Menganalisis file CSV secara dry-run (0 penulisan database) dengan auto-kategorisasi & deteksi duplikat."""
    if isinstance(csv_content, bytes):
        text = csv_content.decode("utf-8-sig", errors="replace")
    else:
        text = csv_content.lstrip("\ufeff")

    if not text.strip():
        return CsvImportPreview(
            headers=[],
            delimiter=",",
            mapping=CsvColumnMapping(),
            account_id=account_id,
            rows=[],
        )

    delimiter = _detect_delimiter(text)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    headers = [h for h in (reader.fieldnames or []) if h is not None]
    active_mapping = mapping or detect_csv_columns(headers)

    categories = service.list_categories(active_only=True)
    cat_by_lower = {c.name.lower(): c for c in categories if c.id is not None}

    # Cache status penutupan periode per (year, month) agar hemat query
    closed_period_cache: dict[tuple[int, int], bool] = {}

    def _is_period_closed(y: int, m: int) -> bool:
        key = (y, m)
        if key not in closed_period_cache:
            period = service.get_budget_period(y, m)
            closed_period_cache[key] = bool(period is not None and period.period_closed)
        return closed_period_cache[key]

    seen_in_file: dict[tuple[str, date, int, str], int] = defaultdict(int)
    preview_rows: list[CsvImportPreviewRow] = []

    for row_idx, raw_row in enumerate(reader, start=2):
        # Lewati baris benar-benar kosong
        if not any((v or "").strip() for v in raw_row.values()):
            continue

        raw_date = raw_row.get(active_mapping.date_col or "", "") if active_mapping.date_col else ""
        raw_desc = (
            raw_row.get(active_mapping.description_col or "", "")
            if active_mapping.description_col
            else ""
        ).strip()

        parsed_date = _parse_csv_date(raw_date)
        if parsed_date is None:
            preview_rows.append(
                CsvImportPreviewRow(
                    row_number=row_idx,
                    status="error",
                    kind="expense",
                    entry_date=None,
                    amount=None,
                    description=raw_desc or "(tanpa deskripsi)",
                    category_id=None,
                    category_name=None,
                    income_source=None,
                    is_reward=False,
                    idempotency_hash=None,
                    message=f"Tanggal tidak valid: '{raw_date}'.",
                )
            )
            continue

        # Tentukan jenis (expense vs income) dan nominal integer positif
        kind = "expense"
        final_amount: int | None = None
        amount_error: str | None = None

        if active_mapping.debit_col or active_mapping.credit_col:
            debit_raw = raw_row.get(active_mapping.debit_col or "", "") if active_mapping.debit_col else ""
            credit_raw = raw_row.get(active_mapping.credit_col or "", "") if active_mapping.credit_col else ""
            debit_val, debit_ok = _parse_csv_rupiah(debit_raw)
            credit_val, credit_ok = _parse_csv_rupiah(credit_raw)
            if not debit_ok or not credit_ok:
                amount_error = "Nominal debit/kredit bukan bilangan bulat rupiah yang valid."
            elif credit_val and abs(credit_val) > 0 and (not debit_val or debit_val == 0):
                kind = "income"
                final_amount = abs(credit_val)
            elif debit_val and abs(debit_val) > 0:
                kind = "expense"
                final_amount = abs(debit_val)
            else:
                amount_error = "Baris tidak memiliki nominal debit maupun kredit (> Rp0)."
        elif active_mapping.amount_col:
            amt_raw = raw_row.get(active_mapping.amount_col, "")
            parsed_amt, amt_ok = _parse_csv_rupiah(amt_raw)
            if not amt_ok or parsed_amt is None or parsed_amt == 0:
                amount_error = f"Nominal bukan bilangan bulat rupiah > Rp0: '{amt_raw}'."
            else:
                type_raw = (
                    raw_row.get(active_mapping.type_col, "").strip().lower()
                    if active_mapping.type_col
                    else ""
                )
                if type_raw in CREDIT_TYPE_MARKERS:
                    kind = "income"
                    final_amount = abs(parsed_amt)
                elif type_raw in DEBIT_TYPE_MARKERS:
                    kind = "expense"
                    final_amount = abs(parsed_amt)
                elif parsed_amt > 0 and not type_raw and detect_income_source(raw_desc):
                    # Jika tidak ada tanda +/- atau kolom tipe, periksa kata kunci pemasukan
                    kind = "income"
                    final_amount = parsed_amt
                else:
                    # Konvensi umum CSV mutasi bertanda: negatif = keluar (expense),
                    # jika seluruh baris positif tanpa tipe, default = expense kecuali terdeteksi income
                    kind = "expense"
                    final_amount = abs(parsed_amt)
        else:
            amount_error = "Kolom nominal (Amount atau Debit/Kredit) belum dipetakan."

        if amount_error or final_amount is None or final_amount <= 0:
            preview_rows.append(
                CsvImportPreviewRow(
                    row_number=row_idx,
                    status="error",
                    kind=kind,
                    entry_date=parsed_date,
                    amount=None,
                    description=raw_desc or "(tanpa deskripsi)",
                    category_id=None,
                    category_name=None,
                    income_source=None,
                    is_reward=False,
                    idempotency_hash=None,
                    message=amount_error or "Nominal tidak valid.",
                )
            )
            continue

        is_reward = (
            _parse_bool_flag(raw_row.get(active_mapping.reward_col, ""))
            if active_mapping.reward_col and kind == "expense"
            else False
        )
        if kind == "expense" and not is_reward and re.search(r"\breward\b", raw_desc, re.IGNORECASE):
            is_reward = True

        # Auto-kategorisasi atau gunakan kolom kategori eksplisit dari CSV
        category_id: int | None = None
        category_name: str | None = None
        income_source: str | None = None

        if kind == "income":
            income_source = detect_income_source(raw_desc) or "Lainnya"
            if account_id is None:
                preview_rows.append(
                    CsvImportPreviewRow(
                        row_number=row_idx,
                        status="error",
                        kind="income",
                        entry_date=parsed_date,
                        amount=final_amount,
                        description=raw_desc or income_source,
                        category_id=None,
                        category_name=None,
                        income_source=income_source,
                        is_reward=False,
                        idempotency_hash=None,
                        message="Pemasukan memerlukan Akun Tujuan (pilih akun di pengaturan impor).",
                    )
                )
                continue
        else:
            explicit_cat = (
                raw_row.get(active_mapping.category_col, "").strip()
                if active_mapping.category_col
                else ""
            )
            if explicit_cat and explicit_cat.lower() in cat_by_lower:
                matched_cat = cat_by_lower[explicit_cat.lower()]
                category_id = int(matched_cat.id)  # type: ignore[arg-type]
                category_name = matched_cat.name
            else:
                category_id, category_name = auto_categorize_description(
                    raw_desc, categories, is_reward=is_reward
                )

        clean_desc = raw_desc or (income_source or "Transaksi impor CSV")
        norm_key = (kind, parsed_date, final_amount, " ".join(clean_desc.lower().split()))
        occ_idx = seen_in_file[norm_key]
        seen_in_file[norm_key] += 1

        idem_hash = compute_idempotency_hash(
            kind=kind,
            account_id=account_id,
            entry_date=parsed_date,
            amount=final_amount,
            description=clean_desc,
            occurrence_index=occ_idx,
        )

        # Cek duplikat di database
        is_duplicate = False
        if kind == "expense":
            is_duplicate = service.transaction_repo.exists_by_idempotency_hash(idem_hash)
        elif service.income_repo is not None:
            is_duplicate = service.income_repo.exists_by_idempotency_hash(idem_hash)

        if is_duplicate:
            status = "duplicate"
            msg = "Duplikat — transaksi identik sudah tersimpan di database (akan dilewati)."
        elif _is_period_closed(parsed_date.year, parsed_date.month):
            status = "closed_period"
            msg = "Periode sudah ditutup & dikonfirmasi — baris ditolak sampai periode dibuka kembali."
        else:
            status = "ready"
            msg = "Siap diimpor."

        preview_rows.append(
            CsvImportPreviewRow(
                row_number=row_idx,
                status=status,
                kind=kind,
                entry_date=parsed_date,
                amount=final_amount,
                description=clean_desc,
                category_id=category_id,
                category_name=category_name,
                income_source=income_source,
                is_reward=is_reward,
                idempotency_hash=idem_hash,
                message=msg,
            )
        )

    return CsvImportPreview(
        headers=headers,
        delimiter=delimiter,
        mapping=active_mapping,
        account_id=account_id,
        rows=preview_rows,
    )


def commit_csv_import(
    preview: CsvImportPreview,
    *,
    service: BudgetControlService,
    selected_row_numbers: set[int] | None = None,
) -> CsvImportCommitResult:
    """Menyimpan baris siap impor dari dry-run preview melalui `BudgetControlService`."""
    result = CsvImportCommitResult()

    for row in preview.rows:
        if selected_row_numbers is not None and row.row_number not in selected_row_numbers:
            continue

        if row.status == "duplicate":
            result.skipped_duplicates += 1
            continue
        if row.status == "closed_period":
            result.skipped_closed_period += 1
            continue
        if row.status != "ready" or row.entry_date is None or row.amount is None:
            result.skipped_errors += 1
            continue

        try:
            if row.kind == "income":
                if preview.account_id is None:
                    raise ValidationError("Akun tujuan wajib dipilih untuk impor pemasukan.")
                service.record_income(
                    account_id=preview.account_id,
                    entry_date=row.entry_date,
                    amount=row.amount,
                    source=row.income_source or "Lainnya",
                    notes=row.description,
                    idempotency_hash=row.idempotency_hash,
                )
                result.imported_incomes += 1
            else:
                service.record_expense(
                    transaction_date=row.entry_date,
                    amount=row.amount,
                    category_id=row.category_id,
                    description=row.description,
                    is_reward=row.is_reward,
                    is_complete=True,
                    require_category=True,
                    account_id=preview.account_id,
                    idempotency_hash=row.idempotency_hash,
                )
                result.imported_expenses += 1
        except ValidationError as exc:
            err_msg = str(exc)
            if "duplikat" in err_msg.lower():
                result.skipped_duplicates += 1
            elif "ditutup" in err_msg.lower():
                result.skipped_closed_period += 1
            else:
                result.skipped_errors += 1
                result.errors.append(f"Baris {row.row_number}: {err_msg}")

    return result


def generate_sample_statement_csv(reference_date: date | None = None) -> str:
    """Menghasilkan contoh file CSV mutasi sintetis (dummy) untuk uji coba batch auto-import."""
    ref = reference_date or date.today()
    y, m = ref.year, ref.month
    d1 = min(2, ref.day)
    d2 = min(5, ref.day)
    d3 = min(7, ref.day)
    d4 = min(10, ref.day)
    return "\n".join(
        [
            "Tanggal,Keterangan,Debit,Kredit",
            f"{date(y, m, d1).isoformat()},Kopi Kenangan Pagi (contoh CSV),32000,0",
            f"{date(y, m, d2).isoformat()},Indomaret Belanja Mingguan (contoh CSV),64500,0",
            f"{date(y, m, d3).isoformat()},GoRide Komuter Kantor (contoh CSV),24000,0",
            f"{date(y, m, d4).isoformat()},Bonus Proyek Freelance Desain (contoh CSV),0,750000",
        ]
    ) + "\n"
