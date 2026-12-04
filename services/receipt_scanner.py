"""Layanan Scan Struk & Screenshot Pintar berbasis Gemini Vision REST API.

Prinsip arsitektur:
- Ringan: menggunakan `httpx` langsung ke Gemini Vision REST API tanpa SDK berat.
- Cerdas: menyertakan daftar akun/dompet & kategori aktif pengguna ke prompt agar
  jenis transaksi (pengeluaran/pemasukan/transfer), akun asal/tujuan, kategori,
  nominal hingga 2 angka sen, biaya admin, tanggal, judul singkat, dan catatan
  langsung terpetakan akurat.
- Aman: bila `GEMINI_API_KEY` belum dipasang, melempar `ReceiptScannerNotConfiguredError`
  agar UI menampilkan pesan ramah tanpa error aplikasi.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import date, datetime
from typing import Any

import httpx

from config.settings import (
    ACCOUNT_TYPE_LABELS,
    DEFAULT_INCOME_SOURCES,
    get_gemini_api_key,
    get_gemini_model,
)
from models.domain import Account, Category
from services.smart_parser import (
    _match_account_text,
    auto_categorize_description,
    detect_income_source,
)
from utils.formatting import format_rupiah, parse_nominal_decimal, to_money_number

SUPPORTED_IMAGE_MIME_TYPES: frozenset[str] = frozenset(
    {
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/webp",
        "image/heic",
        "image/heif",
        "image/gif",
    }
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB

_GEMINI_ENDPOINT_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

_BANK_APP_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("bca", ("m-bca", "mbca", "mybca", "bca mobile", "bank central asia", "blu", "flazz")),
    ("seabank", ("seabank", "sea bank", "bank seabank")),
    ("mandiri", ("livin", "mandiri", "bank mandiri")),
    ("bri", ("brimo", "bank rakyat indonesia", "bri")),
    ("bni", ("wondr", "bni mobile", "bank negara indonesia", "bni")),
    ("jago", ("bank jago", "jago")),
    ("jenius", ("jenius", "btpn")),
    ("gopay", ("gopay", "go-pay", "gojek")),
    ("shopeepay", ("shopeepay", "shopee pay", "spay")),
    ("ovo", ("ovo",)),
    ("dana", ("dana",)),
    ("linkaja", ("linkaja", "link aja")),
    ("tunai", ("tunai", "cash", "uang tunai")),
)


class ReceiptScannerError(RuntimeError):
    """Error umum saat membaca atau memproses gambar struk/screenshot."""


class ReceiptScannerNotConfiguredError(ReceiptScannerError):
    """Dilempar saat `GEMINI_API_KEY` belum dipasang di environment server."""


def _sanitize_text(raw: Any, max_len: int = 200) -> str:
    if raw is None:
        return ""
    text = str(raw).strip()
    text = text.replace("\u2014", ", ").replace("\u2013", "-")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len]


def _parse_optional_date(raw: Any, fallback: date) -> tuple[date, bool]:
    """Mengurai tanggal hasil ekstraksi AI (YYYY-MM-DD / DD-MM-YYYY / DD/MM/YYYY)."""
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw, True
    text = str(raw or "").strip()
    if not text:
        return fallback, False
    date_part = text.split("T")[0].split(" ")[0].strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            parsed = datetime.strptime(date_part, fmt).date()
            if 2000 <= parsed.year <= 2100:
                return parsed, True
        except ValueError:
            continue
    return fallback, False


def _parse_money_value(raw: Any, *, allow_zero: bool = True) -> int | float:
    if raw is None or isinstance(raw, bool):
        return 0
    if isinstance(raw, str) and not raw.strip():
        return 0
    try:
        dec = parse_nominal_decimal(
            raw,
            allow_zero=allow_zero,
            allow_negative=False,
            round_extra_decimals=True,
        )
        return to_money_number(dec)
    except ValueError:
        return 0


def _match_user_account(
    candidate_name: str | None,
    accounts: list[Account],
    *,
    exclude_id: int | None = None,
) -> Account | None:
    """Mencocokkan nama dompet/bank hasil pembacaan AI dengan daftar akun aktif pengguna."""
    active_accounts = [
        a for a in accounts if a.is_active and a.id is not None and a.id != exclude_id
    ]
    if not active_accounts or not candidate_name:
        return None

    clean = _sanitize_text(candidate_name, max_len=120)
    if not clean:
        return None
    lower = clean.lower()

    # 1. Cocok persis (case-insensitive)
    for acc in active_accounts:
        if acc.name.lower() == lower:
            return acc

    # 2. Cocok lewat token alias smart_parser (mis. "BCA" -> "Bank BCA")
    matched = _match_account_text(clean, active_accounts)
    if matched is not None:
        return matched

    # 3. Cocok lewat substring langsung
    for acc in active_accounts:
        acc_low = acc.name.lower()
        if acc_low in lower or lower in acc_low:
            return acc

    # 4. Cocok lewat alias aplikasi m-Banking / e-Wallet Indonesia (m-BCA, Livin, BRImo, SeaBank, dll.)
    for canonical, hints in _BANK_APP_HINTS:
        if any(h in lower for h in hints):
            for acc in active_accounts:
                acc_low = acc.name.lower()
                if canonical in acc_low or any(h in acc_low for h in hints):
                    return acc
            if canonical == "tunai":
                cash_acc = next((a for a in active_accounts if a.account_type == "cash"), None)
                if cash_acc is not None:
                    return cash_acc

    return None


def _match_user_category(
    candidate_name: str | None,
    description: str,
    notes: str,
    categories: list[Category],
) -> tuple[int | None, str | None]:
    """Mencocokkan kategori pengeluaran ke daftar kategori aktif milik pengguna."""
    active_cats = [c for c in categories if c.is_active and c.id is not None]
    if not active_cats:
        return None, None

    if candidate_name:
        lower = _sanitize_text(candidate_name, max_len=100).lower()
        for cat in active_cats:
            if cat.name.lower() == lower:
                return int(cat.id), cat.name  # type: ignore[arg-type]
        for cat in active_cats:
            if lower in cat.name.lower() or cat.name.lower() in lower:
                return int(cat.id), cat.name  # type: ignore[arg-type]

    # Fallback deterministik memakai kata kunci deskripsi + catatan
    combined = f"{description} {notes}".strip()
    return auto_categorize_description(combined, active_cats, is_reward=False)


def _match_income_source(
    candidate_category: str | None,
    description: str,
    notes: str,
) -> str:
    """Memilih sumber pemasukan standar yang paling pas untuk transaksi income."""
    candidates = [candidate_category or "", description, notes]
    for cand in candidates:
        lower = cand.strip().lower()
        if not lower:
            continue
        for src in DEFAULT_INCOME_SOURCES:
            if src.lower() == lower or lower in src.lower():
                return src
        detected = detect_income_source(cand)
        if detected:
            return detected
    return "Lainnya"


def _build_gemini_prompt(
    *,
    accounts: list[Account],
    categories: list[Category],
    reference_date: date,
) -> str:
    """Menyusun prompt terstruktur untuk Gemini Vision dengan konteks akun & kategori aktif."""
    active_accounts = [a for a in accounts if a.is_active]
    active_categories = [c for c in categories if c.is_active]

    if active_accounts:
        accounts_list = "\n".join(
            f"- {a.name} ({ACCOUNT_TYPE_LABELS.get(a.account_type, a.account_type)})"
            for a in active_accounts
        )
    else:
        accounts_list = "- (belum ada akun terdaftar)"

    if active_categories:
        categories_list = "\n".join(f"- {c.name}" for c in active_categories)
    else:
        categories_list = "- Makanan & Minuman\n- Transportasi\n- Kebutuhan Harian\n- Tagihan & Utilitas\n- Lainnya"

    income_sources_list = "\n".join(f"- {s}" for s in DEFAULT_INCOME_SOURCES)

    return (
        "Kamu adalah asisten pencatat keuangan pribadi Indonesia yang sangat teliti.\n"
        "Analisis gambar struk belanja, bukti QRIS, e-wallet, atau screenshot m-Banking Indonesia ini "
        "(seperti m-BCA, myBCA, SeaBank, Livin' by Mandiri, BRImo, BNI, Jago, GoPay, ShopeePay, OVO, DANA).\n\n"
        f"Tanggal hari ini (acuan fallback jika tanggal tidak tercantum di gambar): {reference_date.isoformat()}\n\n"
        "DAFTAR AKUN / DOMPET AKTIF PENGGUNA:\n"
        f"{accounts_list}\n\n"
        "DAFTAR KATEGORI PENGELUARAN AKTIF PENGGUNA:\n"
        f"{categories_list}\n\n"
        "DAFTAR SUMBER PEMASUKAN STANDAR:\n"
        f"{income_sources_list}\n\n"
        "ATURAN EKSTRAKSI:\n"
        "1. `type`: pilih tepat satu dari `expense`, `income`, atau `transfer`.\n"
        "   - `transfer`: pindah dana/topup antar dua dompet/rekening milik pengguna sendiri (cocokkan sumber ke `account_name` dan tujuan ke `target_account_name`).\n"
        "   - `income`: uang masuk, gaji, transfer masuk dari orang lain, cashback, refund, bunga, dividen.\n"
        "   - `expense`: belanja, bayar QRIS, tagihan, makanan/minuman, topup pulsa/token, atau transfer keluar untuk bayar barang/jasa.\n"
        "2. `amount`: angka numerik total transaksi utama (tanpa biaya admin jika biaya admin terpisah pada transfer). Pertahankan hingga 2 digit sen bila ada (contoh 745142.89 atau 35000).\n"
        "3. `admin_fee`: angka numerik biaya admin transfer/topup jika terlihat terpisah (0 jika tidak ada atau sudah termasuk belanja biasa).\n"
        "4. `date`: format `YYYY-MM-DD` sesuai tanggal di struk/bukti. Jika tidak ada tanggal di gambar, kembalikan string kosong \"\".\n"
        "5. `account_name`: pilihkan nama persis dari DAFTAR AKUN AKTIF PENGGUNA yang paling cocok (contoh bukti m-BCA cocokkan ke akun BCA pengguna). Kosongkan jika tidak jelas.\n"
        "6. `target_account_name`: khusus jika `type` = `transfer`, pilihkan nama akun tujuan dari DAFTAR AKUN AKTIF PENGGUNA. Kosongkan jika bukan transfer.\n"
        "7. `category_name`: jika `type` = `expense`, pilih tepat satu nama dari DAFTAR KATEGORI PENGELUARAN AKTIF PENGGUNA. Jika `type` = `income`, pilih dari DAFTAR SUMBER PEMASUKAN STANDAR. Kosongkan jika `transfer`.\n"
        "8. `description`: buat judul transaksi singkat, bersih, dan natural dalam Bahasa Indonesia (maksimal 5 kata, contoh 'Kopi Fore', 'Indomaret', 'PLN Token Kos', 'Transfer ke GoPay'). Jangan pakai tanda strip panjang.\n"
        "9. `notes`: rangkum detail item penting, merchant, atau nomor referensi ringkas jika berguna (maksimal 120 karakter, kosongkan jika tidak perlu). Jangan pakai tanda strip panjang.\n\n"
        "Kembalikan HANYA objek JSON valid tanpa teks tambahan dengan skema tepat berikut:\n"
        "{\n"
        '  "type": "expense",\n'
        '  "amount": 0,\n'
        '  "admin_fee": 0,\n'
        '  "date": "",\n'
        '  "account_name": "",\n'
        '  "target_account_name": "",\n'
        '  "category_name": "",\n'
        '  "description": "",\n'
        '  "notes": ""\n'
        "}"
    )


def _extract_json_from_gemini_response(payload: dict[str, Any]) -> dict[str, Any]:
    """Mengambil objek JSON terstruktur dari respons Gemini Vision API."""
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        block_reason = ""
        feedback = payload.get("promptFeedback")
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            block_reason = f" ({feedback['blockReason']})"
        raise ReceiptScannerError(
            f"AI tidak dapat membaca isi gambar ini{block_reason}. Coba foto/screenshot yang lebih jelas."
        )

    parts = candidates[0].get("content", {}).get("parts", [])
    raw_text = "".join(
        str(p.get("text", "")) for p in parts if isinstance(p, dict) and "text" in p
    ).strip()
    if not raw_text:
        raise ReceiptScannerError("AI tidak mengembalikan hasil pembacaan struk.")

    # Bersihkan markdown code fence bila model membungkus JSON dengan ```json ... ```
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw_text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ReceiptScannerError("Format hasil pembacaan struk dari AI tidak valid.")
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise ReceiptScannerError("Format hasil pembacaan struk dari AI tidak valid.") from exc

    if not isinstance(parsed, dict):
        raise ReceiptScannerError("Hasil pembacaan struk dari AI harus berupa objek JSON.")
    return parsed


def _call_gemini_vision_api(
    *,
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    api_key: str,
    model: str,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Memanggil Gemini Vision REST API via `httpx` dan mengembalikan payload JSON mentah."""
    url = _GEMINI_ENDPOINT_TEMPLATE.format(model=model)
    encoded = base64.b64encode(image_bytes).decode("ascii")
    body = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": encoded,
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    try:
        response = httpx.post(
            url,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
            json=body,
            timeout=timeout,
        )
    except httpx.TimeoutException as exc:
        raise ReceiptScannerError(
            "Waktu pembacaan struk habis. Coba unggah ulang gambar yang lebih ringan."
        ) from exc
    except httpx.HTTPError as exc:
        raise ReceiptScannerError(
            f"Gagal terhubung ke layanan Gemini AI: {exc}"
        ) from exc

    if response.status_code >= 400:
        detail = ""
        try:
            err_json = response.json()
            if isinstance(err_json, dict) and isinstance(err_json.get("error"), dict):
                detail = _sanitize_text(err_json["error"].get("message", ""), max_len=140)
        except Exception:
            detail = ""
        if response.status_code in (401, 403):
            raise ReceiptScannerError(
                "GEMINI_API_KEY ditolak oleh server Gemini. Cek kembali kunci API di pengaturan server."
            )
        if response.status_code == 429:
            raise ReceiptScannerError(
                "Kuota permintaan Gemini AI sedang penuh. Tunggu sebentar lalu coba scan lagi."
            )
        suffix = f" ({detail})" if detail else ""
        raise ReceiptScannerError(
            f"Layanan Gemini AI mengembalikan status {response.status_code}{suffix}."
        )

    try:
        return response.json()
    except ValueError as exc:
        raise ReceiptScannerError("Respons dari Gemini AI bukan JSON valid.") from exc


def scan_receipt_image(
    image_bytes: bytes,
    mime_type: str,
    *,
    accounts: list[Account],
    categories: list[Category],
    reference_date: date | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Mengekstrak transaksi terstruktur dari foto struk atau screenshot m-Banking."""
    resolved_key = ((api_key if api_key is not None else get_gemini_api_key()) or "").strip()
    if not resolved_key:
        raise ReceiptScannerNotConfiguredError(
            "Fitur Scan Struk / Screenshot membutuhkan GEMINI_API_KEY di pengaturan server."
        )

    normalized_mime = (mime_type or "").split(";")[0].strip().lower()
    if normalized_mime == "image/jpg":
        normalized_mime = "image/jpeg"
    if normalized_mime not in SUPPORTED_IMAGE_MIME_TYPES:
        raise ReceiptScannerError(
            "Format gambar belum didukung. Gunakan JPG, PNG, WEBP, HEIC, atau GIF."
        )
    if not image_bytes:
        raise ReceiptScannerError("File gambar kosong. Pilih foto struk atau screenshot yang valid.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ReceiptScannerError("Ukuran gambar terlalu besar (maksimal 10 MB).")

    ref_date = reference_date or date.today()
    resolved_model = (model or get_gemini_model()).strip() or "gemini-2.5-flash"
    prompt = _build_gemini_prompt(
        accounts=accounts,
        categories=categories,
        reference_date=ref_date,
    )

    raw_response = _call_gemini_vision_api(
        image_bytes=image_bytes,
        mime_type=normalized_mime,
        prompt=prompt,
        api_key=resolved_key,
        model=resolved_model,
    )
    extracted = _extract_json_from_gemini_response(raw_response)

    raw_type = str(extracted.get("type") or "expense").strip().lower()
    if raw_type in ("income", "pemasukan", "masuk", "credit"):
        tx_type = "income"
    elif raw_type in ("transfer", "tf", "topup", "top-up"):
        tx_type = "transfer"
    else:
        tx_type = "expense"

    amount = _parse_money_value(extracted.get("amount"), allow_zero=True)
    admin_fee = _parse_money_value(extracted.get("admin_fee"), allow_zero=True)
    entry_date, date_detected = _parse_optional_date(extracted.get("date"), ref_date)

    raw_desc = _sanitize_text(extracted.get("description"), max_len=120)
    raw_notes = _sanitize_text(extracted.get("notes"), max_len=180)
    raw_acc_name = _sanitize_text(extracted.get("account_name"), max_len=80)
    raw_target_acc_name = _sanitize_text(extracted.get("target_account_name"), max_len=80)
    raw_cat_name = _sanitize_text(extracted.get("category_name"), max_len=80)

    matched_account = _match_user_account(raw_acc_name, accounts)
    matched_target = (
        _match_user_account(
            raw_target_acc_name,
            accounts,
            exclude_id=matched_account.id if matched_account else None,
        )
        if tx_type == "transfer"
        else None
    )

    category_id: int | None = None
    category_name: str | None = None
    income_source: str | None = None

    if tx_type == "expense":
        category_id, category_name = _match_user_category(
            raw_cat_name, raw_desc, raw_notes, categories
        )
        if not raw_desc:
            raw_desc = category_name or "Pengeluaran dari struk"
    elif tx_type == "income":
        income_source = _match_income_source(raw_cat_name, raw_desc, raw_notes)
        if not raw_desc:
            raw_desc = income_source
    else:
        if not raw_desc:
            if matched_account and matched_target:
                raw_desc = f"Transfer {matched_account.name} ke {matched_target.name}"
            else:
                raw_desc = "Transfer antar dompet"

    # Rangkai ringkasan 1 baris untuk dicek cepat sebelum tekan Simpan
    type_label_map = {
        "expense": "Pengeluaran",
        "income": "Pemasukan",
        "transfer": "Transfer",
    }
    summary_parts = [type_label_map[tx_type]]
    if amount > 0:
        summary_parts.append(format_rupiah(amount))
    if tx_type == "transfer":
        src_lbl = matched_account.name if matched_account else (raw_acc_name or "Akun Asal")
        dst_lbl = matched_target.name if matched_target else (raw_target_acc_name or "Akun Tujuan")
        summary_parts.append(f"{src_lbl} ke {dst_lbl}")
        if admin_fee > 0:
            summary_parts.append(f"admin {format_rupiah(admin_fee)}")
    else:
        if raw_desc:
            summary_parts.append(raw_desc)
        if tx_type == "expense" and category_name:
            summary_parts.append(f"kategori {category_name}")
        elif tx_type == "income" and income_source:
            summary_parts.append(f"sumber {income_source}")
        if matched_account:
            summary_parts.append(f"via {matched_account.name}")

    warnings: list[str] = []
    if amount <= 0:
        warnings.append("Nominal belum terbaca jelas. Mohon cek dan isi nominal secara manual.")
    if not date_detected:
        warnings.append("Tanggal tidak terlihat di gambar, diisi otomatis ke tanggal aktif.")
    if tx_type == "transfer" and (matched_account is None or matched_target is None):
        warnings.append("Periksa kembali pilihan akun asal dan akun tujuan transfer.")
    elif tx_type == "income" and matched_account is None:
        warnings.append("Pilih akun tujuan pemasukan sebelum menyimpan.")

    return {
        "ok": True,
        "configured": True,
        "model": resolved_model,
        "type": tx_type,
        "amount": amount,
        "amount_formatted": format_rupiah(amount) if amount > 0 else "",
        "admin_fee": admin_fee,
        "admin_fee_formatted": format_rupiah(admin_fee) if admin_fee > 0 else "",
        "date": entry_date.isoformat(),
        "date_detected": date_detected,
        "account_id": matched_account.id if matched_account else None,
        "account_name": matched_account.name if matched_account else raw_acc_name,
        "target_account_id": matched_target.id if matched_target else None,
        "target_account_name": matched_target.name if matched_target else raw_target_acc_name,
        "from_account_id": matched_account.id if (tx_type == "transfer" and matched_account) else None,
        "to_account_id": matched_target.id if (tx_type == "transfer" and matched_target) else None,
        "category_id": category_id,
        "category_name": category_name or raw_cat_name,
        "income_source": income_source,
        "description": raw_desc,
        "notes": raw_notes,
        "summary_text": " | ".join(summary_parts),
        "warnings": warnings,
    }
