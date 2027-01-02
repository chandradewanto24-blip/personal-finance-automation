"""Parser bahasa alami (Smart Quick-Input) dan auto-kategorisasi transaksi Indonesia.

Prinsip arsitektur:
- 100% deterministik dan bebas ketergantungan Streamlit/SQLite.
- Seluruh parsing nominal menggunakan `Decimal` lalu dikonversi ke integer rupiah (`int`)
  tanpa menggunakan `float`.
- Mendukung 4 jenis pencatatan cepat:
  1. Pengeluaran reguler (contoh: `"makan siang 35rb bca"`)
  2. Pengeluaran reward (contoh: `"kopi 45k reward gopay"`)
  3. Pemasukan / income (contoh: `"gaji bulanan 8.5jt mandiri"`)
  4. Transfer antar-akun + biaya admin (contoh: `"tf bca ke gopay 200rb admin 2500"`)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from models.domain import Account, Category, MoneyAmount
from utils.date_utils import get_today_wib
from utils.formatting import parse_nominal_decimal, to_money_number

# Urutan evaluasi kategori: keyword spesifik dulu agar tidak salah klasifikasi.
CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Makanan & Minuman",
        (
            "makan",
            "sarapan",
            "lunch",
            "dinner",
            "kopi",
            "coffee",
            "cafe",
            "kafe",
            "starbucks",
            "kenangan",
            "janji jiwa",
            "fore",
            "warteg",
            "bakso",
            "mie",
            "nasi",
            "gofood",
            "grabfood",
            "shopeefood",
            "resto",
            "restoran",
            "minuman",
            "boba",
            "teh",
            "roti",
            "bakery",
            "snack",
            "camilan",
            "kantin",
            "ayam",
            "soto",
            "sate",
            "pizza",
            "burger",
            "sushi",
            "warteg",
            "kuliner",
            "bekal",
        ),
    ),
    (
        "Transportasi",
        (
            "gojek",
            "grab",
            "goride",
            "gocar",
            "grabcar",
            "grabbike",
            "ojek",
            "ojol",
            "taksi",
            "taxi",
            "bluebird",
            "mrt",
            "krl",
            "lrt",
            "transjakarta",
            "komuter",
            "kereta",
            "kai",
            "bensin",
            "bbm",
            "pertamina",
            "pertalite",
            "pertamax",
            "shell",
            "parkir",
            "tol",
            "etoll",
            "e-toll",
            "flazz",
            "pesawat",
            "busway",
            "angkot",
            "transport",
        ),
    ),
    (
        "Kebutuhan Harian",
        (
            "indomaret",
            "alfamart",
            "alfamidi",
            "superindo",
            "transmart",
            "hypermart",
            "lotte",
            "supermarket",
            "minimarket",
            "sayur",
            "buah",
            "dapur",
            "beras",
            "galon",
            "aqua",
            "sabun",
            "sampo",
            "shampoo",
            "detergen",
            "tisu",
            "sembako",
            "pasar",
            "grocery",
            "groceries",
            "kebutuhan",
            "rumah tangga",
            "laundry",
        ),
    ),
    (
        "Tagihan & Utilitas",
        (
            "listrik",
            "pln",
            "token",
            "pdam",
            "internet",
            "wifi",
            "indihome",
            "biznet",
            "firstmedia",
            "pulsa",
            "paket data",
            "telkomsel",
            "xl",
            "indosat",
            "byu",
            "bpjs",
            "pajak",
            "iuran",
            "sewa",
            "kos",
            "kost",
            "kontrakan",
            "cicilan",
            "biaya admin",
            "biaya transfer",
            "biaya bank",
            "tagihan",
            "utilitas",
            "air minum",
        ),
    ),
    (
        "Kesehatan",
        (
            "apotek",
            "apotik",
            "obat",
            "vitamin",
            "dokter",
            "klinik",
            "rumah sakit",
            "halodoc",
            "alodokter",
            "puskesmas",
            "gigi",
            "kesehatan",
            "suplemen",
            "gym",
            "fitness",
            "olahraga",
            "masker",
            "kimia farma",
            "k24",
            "guardian",
            "watsons",
        ),
    ),
    (
        "Pendidikan & Pengembangan",
        (
            "kursus",
            "kelas",
            "udemy",
            "coursera",
            "kuliah",
            "seminar",
            "workshop",
            "bootcamp",
            "sertifikasi",
            "pelatihan",
            "belajar",
            "materi",
            "chatgpt",
            "claude",
            "software",
            "pendidikan",
            "ebook",
        ),
    ),
    (
        "Hiburan & Gaya Hidup",
        (
            "bioskop",
            "xxi",
            "cgv",
            "cinepolis",
            "nonton",
            "netflix",
            "spotify",
            "youtube",
            "disney",
            "game",
            "steam",
            "playstation",
            "konser",
            "liburan",
            "hotel",
            "traveloka",
            "mall",
            "baju",
            "sepatu",
            "fashion",
            "uniqlo",
            "zara",
            "salon",
            "barbershop",
            "potong rambut",
            "hobi",
            "buku",
            "gramedia",
            "pameran",
            "hiburan",
        ),
    ),
    (
        "Reward Pribadi",
        (
            "reward",
            "self-reward",
            "self reward",
            "hadiah",
            "traktir",
            "treat",
        ),
    ),
)

INCOME_SOURCE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Gaji Bulanan", ("gaji", "salary", "payroll", "upah")),
    ("Bonus & Tunjangan", ("bonus", "tunjangan", "thr", "insentif", "komisi")),
    ("Freelance & Proyek", ("freelance", "proyek", "project", "honor", "fee proyek", "jasa")),
    ("Investasi & Dividen", ("dividen", "kupon", "bunga", "deposito", "investasi", "reksadana", "saham")),
    ("Pengembalian / Cashback", ("cashback", "refund", "reimburse", "reimbursement", "pengembalian")),
    ("Lainnya", ("pemasukan", "income", "uang masuk")),
)

TRANSFER_TRIGGER_WORDS = ("tf", "transfer", "topup", "top-up", "pindah", "pindahkan", "kirim")
REWARD_TRIGGER_WORDS = (
    "reward",
    "self-reward",
    "hadiah",
    "treat",
    "non-harian",
    "nonharian",
    "khusus",
)

_AMOUNT_RE = re.compile(
    r"^(?:rp\.?)?(\d+(?:[.,]\d+)?)(rb|ribu|k|jt|juta|m)?$",
    re.IGNORECASE,
)
_THOUSANDS_RE = re.compile(r"^(?:rp\.?)?(\d{1,3}(?:[.,]\d{3})+)$", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")


@dataclass
class ParsedQuickInput:
    """Hasil parsing terstruktur untuk pratinjau 1-klik sebelum disimpan ke database."""

    raw_text: str
    kind: str  # "expense" | "income" | "transfer"
    entry_date: date
    amount: MoneyAmount | None
    fee_amount: MoneyAmount = 0
    description: str = ""
    category_id: int | None = None
    category_name: str | None = None
    income_source: str | None = None
    account_id: int | None = None
    account_name: str | None = None
    from_account_id: int | None = None
    from_account_name: str | None = None
    to_account_id: int | None = None
    to_account_name: str | None = None
    is_reward: bool = False
    confidence: str = "tinggi"  # "tinggi" | "sedang" | "rendah"
    warnings: list[str] = field(default_factory=list)

    @property
    def is_ready(self) -> bool:
        if self.amount is None or self.amount <= 0:
            return False
        if self.kind == "transfer":
            return (
                self.from_account_id is not None
                and self.to_account_id is not None
                and self.from_account_id != self.to_account_id
            )
        if self.kind == "income":
            return self.account_id is not None and bool(self.income_source)
        return self.category_id is not None


def parse_indonesian_amount(token: str) -> MoneyAmount | None:
    """Mengonversi shorthand maupun nominal desimal rupiah Indonesia menjadi angka eksak hingga 2 sen.

    Contoh yang didukung:
    - `"35rb"`, `"35.5rb"`, `"35,5ribu"`, `"45k"` -> 35000, 35500, 35500, 45000
    - `"8.5jt"`, `"8,5juta"`, `"2m"` -> 8500000, 8500000, 2000000
    - `"2500"`, `"25.000"`, `"Rp45.000"`, `"1.250.000"` -> 2500, 25000, 45000, 1250000
    - `"745142.89"`, `"745.142,89"`, `"745,142.89"` -> 745142.89
    """
    cleaned = token.strip().strip(";()[]").rstrip(",")
    if not cleaned:
        return None
    lower = cleaned.lower()

    # Cek format shorthand dengan suffix (rb/ribu/k/jt/juta/m) terlebih dahulu
    m = _AMOUNT_RE.match(lower)
    if m and m.group(2):
        num_str, suffix = m.group(1), m.group(2).lower()
        multiplier_map = {
            "rb": Decimal("1000"),
            "ribu": Decimal("1000"),
            "k": Decimal("1000"),
            "jt": Decimal("1000000"),
            "juta": Decimal("1000000"),
            "m": Decimal("1000000"),
        }
        multiplier = multiplier_map[suffix]
        try:
            dec_val = Decimal(num_str.replace(",", ".")) * multiplier
        except InvalidOperation:
            return None
        if dec_val <= 0:
            return None
        return to_money_number(dec_val)

    # Selain shorthand, gunakan parser nominal tunggal (mendukung ribuan & hingga 2 digit sen)
    try:
        dec_val = parse_nominal_decimal(cleaned, allow_zero=False, allow_negative=False)
    except ValueError:
        return None
    return to_money_number(dec_val)


def _extract_kw_pair(entry: Any) -> tuple[str, int] | None:
    if isinstance(entry, tuple) and len(entry) >= 2:
        kw, cid = str(entry[0] or "").strip().lower(), entry[1]
        return (kw, int(cid)) if kw and cid is not None else None
    kw_attr = getattr(entry, "keyword", None)
    cid_attr = getattr(entry, "category_id", None)
    if kw_attr and cid_attr is not None:
        clean_kw = str(kw_attr).strip().lower()
        return (clean_kw, int(cid_attr)) if clean_kw else None
    return None


def auto_categorize_description(
    description: str,
    categories: list[Category],
    *,
    is_reward: bool = False,
    custom_keywords: list[Any] | tuple[Any, ...] | None = None,
) -> tuple[int | None, str | None]:
    """Memilih kategori pengeluaran paling relevan berdasarkan Kamus Keyword pengguna lalu heuristik."""
    by_lower_name = {
        c.name.lower(): c for c in categories if c.is_active and c.id is not None
    }
    by_id = {
        int(c.id): c for c in categories if c.is_active and c.id is not None
    }
    if not by_lower_name:
        return None, None

    if is_reward and "reward pribadi" in by_lower_name:
        cat = by_lower_name["reward pribadi"]
        return int(cat.id), cat.name  # type: ignore[arg-type]

    text_lower = f" {description.lower()} "

    # Prioritas 1: Kamus Keyword pribadi pengguna (diurutkan dari kata kunci terpanjang)
    if custom_keywords:
        pairs: list[tuple[str, int]] = []
        for entry in custom_keywords:
            extracted = _extract_kw_pair(entry)
            if extracted is not None and extracted[1] in by_id:
                pairs.append(extracted)
        pairs.sort(key=lambda item: (-len(item[0]), item[0]))
        for kw, cid in pairs:
            if " " in kw:
                matched = kw in text_lower
            else:
                matched = bool(re.search(rf"\b{re.escape(kw)}\b", text_lower))
                if not matched and not kw.isalnum():
                    matched = kw in text_lower
            if matched:
                cat = by_id[cid]
                return int(cat.id), cat.name  # type: ignore[arg-type]

    # Prioritas 2: Heuristik kata kunci bawaan
    for category_name, keywords in CATEGORY_KEYWORDS:
        if category_name.lower() not in by_lower_name:
            continue
        for kw in keywords:
            if " " in kw:
                if kw in text_lower:
                    cat = by_lower_name[category_name.lower()]
                    return int(cat.id), cat.name  # type: ignore[arg-type]
            else:
                if re.search(rf"\b{re.escape(kw)}\b", text_lower):
                    cat = by_lower_name[category_name.lower()]
                    return int(cat.id), cat.name  # type: ignore[arg-type]

    if "lainnya" in by_lower_name:
        fallback = by_lower_name["lainnya"]
        return int(fallback.id), fallback.name  # type: ignore[arg-type]

    first = next(iter(by_lower_name.values()))
    return int(first.id), first.name  # type: ignore[arg-type]


def detect_income_source(text: str) -> str | None:
    """Mendeteksi sumber pemasukan standar apabila teks mengandung kata kunci income."""
    lower = text.lower()
    for source_name, keywords in INCOME_SOURCE_KEYWORDS:
        for kw in keywords:
            if " " in kw:
                if kw in lower:
                    return source_name
            elif re.search(rf"\b{re.escape(kw)}\b", lower):
                return source_name
    return None


def _build_account_aliases(accounts: list[Account]) -> list[tuple[tuple[str, ...], Account]]:
    """Membangun daftar alias token untuk pencocokan nama akun yang fleksibel."""
    alias_entries: list[tuple[tuple[str, ...], Account]] = []
    generic_prefixes = {"bank", "dompet", "akun", "rekening", "tabungan"}

    for acc in accounts:
        if not acc.is_active or acc.id is None:
            continue
        full_tokens = tuple(re.findall(r"[a-z0-9]+", acc.name.lower()))
        if full_tokens:
            alias_entries.append((full_tokens, acc))
        # Tambahkan alias tanpa prefix umum (misal "Bank BCA" -> ("bca",), "Dompet Tunai" -> ("tunai",))
        if len(full_tokens) >= 2 and full_tokens[0] in generic_prefixes:
            short = full_tokens[1:]
            if short and short != ("utama",):
                alias_entries.append((short, acc))
        # Alias khusus berdasarkan account_type
        if acc.account_type == "cash":
            alias_entries.append((("cash",), acc))
            alias_entries.append((("tunai",), acc))
        elif acc.account_type == "savings":
            alias_entries.append((("tabungan",), acc))
            alias_entries.append((("savings",), acc))
        elif acc.account_type == "reward_wallet":
            alias_entries.append((("dompet", "reward"), acc))

    # Urutkan dari alias terpanjang agar match multi-kata menang atas match satu kata
    alias_entries.sort(key=lambda item: (-len(item[0]), len(item[1].name)))
    return alias_entries


def _match_account_text(fragment: str, accounts: list[Account]) -> Account | None:
    """Mencocokkan potongan teks pendek (misal 'bca' atau 'gopay') ke satu akun aktif."""
    tokens = tuple(re.findall(r"[a-z0-9]+", fragment.lower()))
    if not tokens:
        return None
    aliases = _build_account_aliases(accounts)
    for alias_tokens, acc in aliases:
        if tokens == alias_tokens:
            return acc
    for alias_tokens, acc in aliases:
        n = len(alias_tokens)
        for i in range(len(tokens) - n + 1):
            if tokens[i : i + n] == alias_tokens:
                return acc
    return None


def _extract_account_from_tokens(
    tokens: list[str],
    accounts: list[Account],
) -> tuple[Account | None, list[str]]:
    """Mencari dan menghapus token nama akun dari daftar kata input."""
    if not tokens or not accounts:
        return None, tokens

    norm_tokens = [re.sub(r"[^a-z0-9]", "", t.lower()) for t in tokens]
    aliases = _build_account_aliases(accounts)

    for alias_tokens, acc in aliases:
        n = len(alias_tokens)
        # Cari dari kanan ke kiri karena pengguna biasanya menulis akun di akhir kalimat
        for i in range(len(norm_tokens) - n, -1, -1):
            if tuple(norm_tokens[i : i + n]) == alias_tokens:
                remaining = tokens[:i] + tokens[i + n :]
                return acc, remaining
    return None, tokens


def _extract_date_from_text(text: str, reference_date: date) -> tuple[date, str]:
    """Mengekstrak tanggal eksplisit atau relatif ('kemarin', 'hari ini') dari teks."""
    working = text

    iso_match = _ISO_DATE_RE.search(working)
    if iso_match:
        try:
            parsed = date.fromisoformat(iso_match.group(1))
            working = (working[: iso_match.start()] + " " + working[iso_match.end() :]).strip()
            return parsed, working
        except ValueError:
            pass

    dmy_match = _DMY_DATE_RE.search(working)
    if dmy_match:
        day_i, month_i, year_i = (
            int(dmy_match.group(1)),
            int(dmy_match.group(2)),
            int(dmy_match.group(3)),
        )
        try:
            parsed = date(year_i, month_i, day_i)
            working = (working[: dmy_match.start()] + " " + working[dmy_match.end() :]).strip()
            return parsed, working
        except ValueError:
            pass

    if re.search(r"\bkemarin\b", working, flags=re.IGNORECASE):
        working = re.sub(r"\bkemarin\b", " ", working, count=1, flags=re.IGNORECASE).strip()
        return reference_date - timedelta(days=1), working

    if re.search(r"\bhari\s+ini\b", working, flags=re.IGNORECASE):
        working = re.sub(r"\bhari\s+ini\b", " ", working, count=1, flags=re.IGNORECASE).strip()
        return reference_date, working

    return reference_date, working


def parse_quick_input(
    text: str,
    *,
    categories: list[Category],
    accounts: list[Account],
    reference_date: date | None = None,
    custom_keywords: list[Any] | tuple[Any, ...] | None = None,
) -> ParsedQuickInput:
    """Mengurai teks transaksi natural Bahasa Indonesia menjadi struktur siap pratinjau.

    Contoh input yang didukung penuh:
    - `"makan siang 35rb bca"` -> Expense Rp35.000, Makanan & Minuman, Bank BCA
    - `"kopi 45k reward gopay"` -> Reward Expense Rp45.000, Reward Pribadi, GoPay
    - `"gaji bulanan 8.5jt mandiri"` -> Income Rp8.500.000, Gaji Bulanan, Bank Mandiri
    - `"tf bca ke gopay 200rb admin 2500"` -> Transfer Bank BCA -> GoPay Rp200.000 + fee Rp2.500
    """
    ref_date = reference_date or get_today_wib()
    raw = (text or "").strip()
    if not raw:
        return ParsedQuickInput(
            raw_text="",
            kind="expense",
            entry_date=ref_date,
            amount=None,
            confidence="rendah",
            warnings=["Masukkan catatan transaksi terlebih dahulu."],
        )

    entry_date, working = _extract_date_from_text(raw, ref_date)
    # Normalisasi "Rp 35.000" -> "Rp35.000" agar nominal menjadi satu token
    working = re.sub(r"\brp\.?\s+(\d)", r"Rp\1", working, flags=re.IGNORECASE)
    working = re.sub(r"\btop\s+up\b", "topup", working, flags=re.IGNORECASE)
    working = re.sub(r"\bself\s+reward\b", "self-reward", working, flags=re.IGNORECASE)
    working = re.sub(r"\bnon\s+harian\b", "non-harian", working, flags=re.IGNORECASE)

    tokens = working.split()
    first_lower = tokens[0].lower() if tokens else ""

    # ------------------------------------------------------------------
    # 1. Deteksi Transfer Antar-Akun (misal: "tf bca ke gopay 200rb admin 2500")
    # ------------------------------------------------------------------
    has_transfer_trigger = first_lower in TRANSFER_TRIGGER_WORDS or (
        any(t.lower() in ("tf", "transfer", "topup") for t in tokens)
        and any(t.lower() == "ke" for t in tokens)
    )
    if has_transfer_trigger:
        warnings: list[str] = []
        fee_amount = 0
        # Ekstrak biaya admin: "admin 2500" / "biaya 2500" / "fee 2.5rb"
        fee_match = re.search(
            r"\b(?:admin|biaya(?:\s+admin)?|fee)\s+(\S+)",
            working,
            flags=re.IGNORECASE,
        )
        cleaned_for_transfer = working
        if fee_match:
            parsed_fee = parse_indonesian_amount(fee_match.group(1))
            if parsed_fee is not None:
                fee_amount = parsed_fee
                cleaned_for_transfer = (
                    cleaned_for_transfer[: fee_match.start()]
                    + " "
                    + cleaned_for_transfer[fee_match.end() :]
                ).strip()

        # Ekstrak nominal utama transfer
        transfer_tokens = cleaned_for_transfer.split()
        amount: int | None = None
        remaining_tokens: list[str] = []
        for tok in transfer_tokens:
            if amount is None:
                parsed_amt = parse_indonesian_amount(tok)
                if parsed_amt is not None:
                    amount = parsed_amt
                    continue
            remaining_tokens.append(tok)

        # Hapus trigger word di awal ("tf", "transfer", "dari")
        while remaining_tokens and remaining_tokens[0].lower() in (
            *TRANSFER_TRIGGER_WORDS,
            "dari",
        ):
            remaining_tokens.pop(0)

        from_acc: Account | None = None
        to_acc: Account | None = None
        lower_rem = [t.lower() for t in remaining_tokens]
        if "ke" in lower_rem:
            ke_idx = lower_rem.index("ke")
            left_frag = " ".join(remaining_tokens[:ke_idx])
            right_frag = " ".join(remaining_tokens[ke_idx + 1 :])
            from_acc = _match_account_text(left_frag, accounts)
            to_acc = _match_account_text(right_frag, accounts)
        else:
            # Fallback: ekstrak dua akun berurutan
            first_acc, rest_after_first = _extract_account_from_tokens(remaining_tokens, accounts)
            second_acc, _ = _extract_account_from_tokens(rest_after_first, accounts)
            from_acc, to_acc = second_acc, first_acc

        if amount is None:
            warnings.append("Nominal transfer belum terdeteksi. Mohon isi nominal sebelum menyimpan.")
        if from_acc is None:
            warnings.append("Akun asal transfer belum terdeteksi. Pilih akun asal di pratinjau.")
        if to_acc is None:
            warnings.append("Akun tujuan transfer belum terdeteksi. Pilih akun tujuan di pratinjau.")
        if from_acc is not None and to_acc is not None and from_acc.id == to_acc.id:
            warnings.append("Akun asal dan tujuan transfer harus berbeda.")

        desc = (
            f"Transfer {from_acc.name} ke {to_acc.name}"
            if from_acc is not None and to_acc is not None
            else "Transfer antar-akun"
        )
        confidence = "tinggi" if not warnings else ("sedang" if amount else "rendah")
        return ParsedQuickInput(
            raw_text=raw,
            kind="transfer",
            entry_date=entry_date,
            amount=amount,
            fee_amount=fee_amount,
            description=desc,
            from_account_id=from_acc.id if from_acc else None,
            from_account_name=from_acc.name if from_acc else None,
            to_account_id=to_acc.id if to_acc else None,
            to_account_name=to_acc.name if to_acc else None,
            confidence=confidence,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # 2. Deteksi Flag Reward & Pemasukan (Income) vs Pengeluaran (Expense)
    # ------------------------------------------------------------------
    warnings = []
    is_reward = False
    tokens_no_reward: list[str] = []
    for tok in tokens:
        if tok.lower().strip(",.;:()") in REWARD_TRIGGER_WORDS:
            is_reward = True
        else:
            tokens_no_reward.append(tok)

    # Ekstrak nominal rupiah
    amount = None
    tokens_no_amount: list[str] = []
    for tok in tokens_no_reward:
        if amount is None:
            parsed_amt = parse_indonesian_amount(tok)
            if parsed_amt is not None:
                amount = parsed_amt
                continue
        tokens_no_amount.append(tok)

    # Ekstrak akun
    matched_acc, desc_tokens = _extract_account_from_tokens(tokens_no_amount, accounts)
    # Hapus kata penghubung ujung ("pakai", "via", "dari", "ke", "di") jika tertinggal di akhir
    while desc_tokens and desc_tokens[-1].lower() in ("pakai", "via", "dari", "ke", "lewat"):
        desc_tokens.pop()

    clean_desc = " ".join(desc_tokens).strip()
    if clean_desc:
        clean_desc = clean_desc[0].upper() + clean_desc[1:]

    # Cek apakah teks merupakan pemasukan (jika tidak ditandai reward)
    income_source = None if is_reward else detect_income_source(" ".join(tokens_no_amount))
    if income_source is not None:
        if amount is None:
            warnings.append("Nominal pemasukan belum terdeteksi. Mohon isi nominal sebelum menyimpan.")
        if matched_acc is None:
            warnings.append("Akun tujuan pemasukan belum terdeteksi. Pilih akun tujuan di pratinjau.")
        confidence = "tinggi" if not warnings else ("sedang" if amount else "rendah")
        return ParsedQuickInput(
            raw_text=raw,
            kind="income",
            entry_date=entry_date,
            amount=amount,
            description=clean_desc or income_source,
            income_source=income_source,
            account_id=matched_acc.id if matched_acc else None,
            account_name=matched_acc.name if matched_acc else None,
            is_reward=False,
            confidence=confidence,
            warnings=warnings,
        )

    # Default: Pengeluaran (Reguler atau Reward)
    cat_id, cat_name = auto_categorize_description(
        clean_desc or raw,
        categories,
        is_reward=is_reward,
        custom_keywords=custom_keywords,
    )
    if amount is None:
        warnings.append("Nominal pengeluaran belum terdeteksi. Mohon isi nominal sebelum menyimpan.")
    if cat_id is None:
        warnings.append("Kategori belum terdeteksi. Pilih kategori di pratinjau.")
    if matched_acc is None and accounts:
        warnings.append("Akun belum disebut (opsional, bisa dipilih di pratinjau).")

    hard_missing = amount is None or cat_id is None
    confidence = "tinggi" if not hard_missing and matched_acc is not None else (
        "sedang" if not hard_missing else "rendah"
    )
    return ParsedQuickInput(
        raw_text=raw,
        kind="expense",
        entry_date=entry_date,
        amount=amount,
        description=clean_desc or ("Pengeluaran reward" if is_reward else "Pengeluaran harian"),
        category_id=cat_id,
        category_name=cat_name,
        account_id=matched_acc.id if matched_acc else None,
        account_name=matched_acc.name if matched_acc else None,
        is_reward=is_reward,
        confidence=confidence,
        warnings=warnings,
    )
