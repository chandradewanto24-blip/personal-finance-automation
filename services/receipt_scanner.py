"""Layanan Scan Struk, Screenshot, dan Split Bill pintar berbasis Gemini Vision REST API.

Menggunakan `httpx` langsung ke Gemini Vision REST API dengan temperature=0,
retry eksponensial untuk error 503/timeout, fallback model berurutan untuk 404/429,
dan aritmetika `Decimal` 2 angka desimal untuk perhitungan Split Bill.
"""

from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

import httpx

from config.settings import (
    ACCOUNT_TYPE_LABELS,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_INCOME_SOURCES,
    GEMINI_FALLBACK_MODELS,
    get_gemini_api_key,
    get_gemini_model,
)
from models.domain import Account, Category, MoneyAmount
from services.smart_parser import (
    _match_account_text,
    auto_categorize_description,
    detect_income_source,
)
from utils.date_utils import get_today_wib
from utils.formatting import (
    format_indonesian_date,
    format_rupiah,
    parse_nominal_decimal,
    to_money_decimal,
    to_money_number,
)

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

_FREE_FEE_MARKERS: tuple[str, ...] = ("gratis", "free", "bebas biaya", "tanpa biaya", "coret")
_MONEY_CENT = Decimal("0.01")


class ReceiptScannerError(RuntimeError):
    """Error umum saat membaca atau memproses gambar struk/screenshot."""

    def __init__(self, message: str, http_status: int | None = None) -> None:
        super().__init__(message)
        self.http_status = http_status


class ReceiptScannerNotConfiguredError(ReceiptScannerError):
    """Dilempar saat `GEMINI_API_KEY` belum dipasang di environment server."""


def _strip_unicode_dashes(text: str) -> str:
    return text.replace("\u2014", ", ").replace("\u2013", "-")


def _sanitize_text(raw: Any, max_len: int = 200) -> str:
    if raw is None:
        return ""
    text = _strip_unicode_dashes(str(raw).strip())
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


def _parse_money_value(
    raw: Any,
    *,
    allow_zero: bool = True,
    allow_negative_abs: bool = False,
) -> MoneyAmount:
    if raw is None or isinstance(raw, bool):
        return 0
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return 0
        lower = stripped.lower()
        if any(marker in lower for marker in _FREE_FEE_MARKERS):
            return 0
    try:
        dec = parse_nominal_decimal(
            raw,
            allow_zero=allow_zero,
            allow_negative=allow_negative_abs,
            round_extra_decimals=True,
        )
        if allow_negative_abs and dec < Decimal("0.00"):
            dec = abs(dec)
        return to_money_number(dec)
    except ValueError:
        return 0


def _parse_qty_decimal(raw: Any) -> Decimal:
    if raw is None or isinstance(raw, bool):
        return Decimal("1")
    try:
        if isinstance(raw, Decimal):
            d = raw
        elif isinstance(raw, int):
            d = Decimal(raw)
        elif isinstance(raw, float):
            d = Decimal(str(raw))
        else:
            text = str(raw).strip().lower().rstrip("x").replace(",", ".")
            if not text:
                return Decimal("1")
            d = Decimal(text)
        if not d.is_finite() or d <= Decimal("0"):
            return Decimal("1")
        return d
    except (InvalidOperation, ValueError):
        return Decimal("1")


def _normalize_accounts(accounts: Sequence[Account | str]) -> list[Account]:
    normalized: list[Account] = []
    for item in accounts:
        if isinstance(item, Account):
            normalized.append(item)
        elif isinstance(item, str) and item.strip():
            normalized.append(
                Account(id=None, name=item.strip(), account_type="bank", is_active=True)
            )
    return normalized


def _normalize_categories(categories: Sequence[Category | str]) -> list[Category]:
    normalized: list[Category] = []
    for item in categories:
        if isinstance(item, Category):
            normalized.append(item)
        elif isinstance(item, str) and item.strip():
            normalized.append(
                Category(id=None, name=item.strip(), transaction_type="expense", is_active=True)
            )
    return normalized


def _format_recent_transaction_patterns(
    recent_transactions: Sequence[Any],
    limit: int = 20,
) -> list[str]:
    """Merangkum maksimal 20 pola transaksi terbaru ke format `deskripsi -> kategori | akun`."""
    patterns: list[str] = []
    seen: set[str] = set()
    for tx in recent_transactions:
        if len(patterns) >= limit:
            break
        if isinstance(tx, str):
            line = _sanitize_text(tx, max_len=140)
            if line and line not in seen:
                seen.add(line)
                patterns.append(line)
            continue

        if isinstance(tx, dict):
            desc = _sanitize_text(
                tx.get("description") or tx.get("desc") or tx.get("notes"),
                max_len=70,
            )
            cat = _sanitize_text(
                tx.get("category_name") or tx.get("category") or tx.get("income_source"),
                max_len=50,
            )
            acc = _sanitize_text(
                tx.get("account_name") or tx.get("account"),
                max_len=50,
            )
        else:
            desc = _sanitize_text(getattr(tx, "description", ""), max_len=70)
            cat = _sanitize_text(
                getattr(tx, "category_name", "") or getattr(tx, "category", ""),
                max_len=50,
            )
            acc = _sanitize_text(
                getattr(tx, "account_name", "") or getattr(tx, "account", ""),
                max_len=50,
            )

        if not desc and not cat:
            continue
        formatted = f"{desc or 'Transaksi'} -> {cat or 'Lainnya'} | {acc or 'Umum'}"
        if formatted not in seen:
            seen.add(formatted)
            patterns.append(formatted)
    return patterns


def _match_user_account(
    candidate_name: str | None,
    accounts: Sequence[Account],
    *,
    exclude_id: int | None = None,
    exclude_name: str | None = None,
) -> Account | None:
    """Mencocokkan nama dompet/bank hasil pembacaan AI dengan daftar akun aktif pengguna."""
    active_accounts = [
        a
        for a in accounts
        if a.is_active
        and (exclude_id is None or a.id is None or a.id != exclude_id)
        and (exclude_name is None or a.name.lower() != exclude_name.lower())
    ]
    if not active_accounts or not candidate_name:
        return None

    clean = _sanitize_text(candidate_name, max_len=120)
    if not clean:
        return None
    lower = clean.lower()

    for acc in active_accounts:
        if acc.name.lower() == lower:
            return acc

    matched = _match_account_text(clean, active_accounts)
    if matched is not None:
        return matched

    for acc in active_accounts:
        acc_low = acc.name.lower()
        if acc_low in lower or lower in acc_low:
            return acc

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
    categories: Sequence[Category],
) -> tuple[int | None, str | None]:
    """Mencocokkan kategori pengeluaran ke daftar kategori aktif milik pengguna."""
    active_cats = [c for c in categories if c.is_active]
    if not active_cats:
        return None, None

    if candidate_name:
        lower = _sanitize_text(candidate_name, max_len=100).lower()
        for cat in active_cats:
            if cat.name.lower() == lower:
                return (int(cat.id) if cat.id is not None else None), cat.name
        for cat in active_cats:
            if lower in cat.name.lower() or cat.name.lower() in lower:
                return (int(cat.id) if cat.id is not None else None), cat.name

    combined = f"{description} {notes}".strip()
    id_cats = [c for c in active_cats if c.id is not None]
    if id_cats:
        return auto_categorize_description(combined, id_cats, is_reward=False)

    # Gunakan ID sintetis saat pemanggil hanya menyediakan daftar nama kategori string.
    synthetic_cats = [
        Category(id=idx + 1, name=c.name, transaction_type=c.transaction_type, is_active=True)
        for idx, c in enumerate(active_cats)
    ]
    _, matched_name = auto_categorize_description(combined, synthetic_cats, is_reward=False)
    return None, matched_name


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
    accounts: Sequence[Account],
    categories: Sequence[Category],
    reference_date: date,
    recent_transactions: Sequence[Any] = (),
) -> str:
    """Menyusun prompt terstruktur untuk Gemini Vision dengan konteks akun, kategori, dan kebiasaan user."""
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
        categories_list = (
            "- Makanan & Minuman\n"
            "- Transportasi\n"
            "- Kebutuhan Harian\n"
            "- Tagihan & Utilitas\n"
            "- Lainnya"
        )

    income_sources_list = "\n".join(f"- {s}" for s in DEFAULT_INCOME_SOURCES)
    patterns = _format_recent_transaction_patterns(recent_transactions, limit=20)
    if patterns:
        patterns_section = (
            "POLA KEBIASAAN TRANSAKSI TERBARU PENGGUNA "
            "(gunakan untuk menyesuaikan pilihan kategori & akun):\n"
            + "\n".join(f"- {p}" for p in patterns)
            + "\n\n"
        )
    else:
        patterns_section = ""

    return (
        "Kamu adalah asisten pencatat keuangan pribadi Indonesia yang sangat teliti.\n"
        "Analisis gambar struk belanja, bukti QRIS, e-wallet, atau screenshot m-Banking Indonesia ini "
        "(seperti m-BCA, myBCA, SeaBank, Livin' by Mandiri, BRImo, BNI, Jago, GoPay, ShopeePay, OVO, DANA).\n\n"
        "INSTRUKSI PENTING PEMBACAAN GAMBAR:\n"
        "- Abaikan banner atau pop-up notifikasi HP (iOS/Android), status bar (jam, sinyal, baterai), "
        "dan tombol navigasi di bagian atas/bawah screenshot; fokus pada isi transaksi utama.\n"
        "- Ambil total pembayaran final (Total Bayar / Grand Total) setelah diskon, voucher, pajak, dan biaya layanan.\n\n"
        f"Tanggal hari ini (acuan fallback jika tanggal tidak tercantum di gambar): {reference_date.isoformat()}\n\n"
        "DAFTAR AKUN / DOMPET AKTIF PENGGUNA:\n"
        f"{accounts_list}\n\n"
        "DAFTAR KATEGORI PENGELUARAN AKTIF PENGGUNA:\n"
        f"{categories_list}\n\n"
        "DAFTAR SUMBER PEMASUKAN STANDAR:\n"
        f"{income_sources_list}\n\n"
        f"{patterns_section}"
        "ATURAN EKSTRAKSI:\n"
        "1. `type` (`transaction_type`): pilih tepat satu dari `expense`, `income`, atau `transfer`.\n"
        "   - `transfer`: pindah dana/topup antar dua dompet/rekening milik pengguna sendiri. "
        'Deteksi otomatis sebagai `transaction_type = "transfer"` (`type` = `transfer`) lengkap dengan '
        "`account_name` (sumber) dan `target_account_name` (tujuan) bila nama pengirim dan penerima sama "
        "ATAU kedua nama bank/e-wallet pengirim dan penerima sama-sama ada di DAFTAR AKUN AKTIF PENGGUNA.\n"
        "   - `income`: uang masuk, gaji, transfer masuk dari orang lain, cashback, refund, bunga, dividen.\n"
        "   - `expense`: belanja, bayar QRIS, tagihan, makanan/minuman, topup pulsa/token, atau transfer keluar untuk bayar barang/jasa.\n"
        "2. `amount`: angka numerik total pembayaran final (Total Bayar / Grand Total) setelah diskon, voucher, "
        "pajak, dan biaya layanan. Untuk transfer, ambil nominal transfer utama (tanpa biaya admin jika biaya admin terpisah). "
        "Pertahankan hingga 2 digit sen bila ada (contoh 745142.89 atau 35000).\n"
        "3. `admin_fee`: angka numerik biaya admin transfer/topup jika terlihat terpisah. "
        "Jika biaya admin dicoret, bertuliskan GRATIS, Rp0, atau Bebas Biaya, tetapkan `admin_fee = 0`.\n"
        "4. `date`: format `YYYY-MM-DD` sesuai tanggal di struk/bukti. Jika tidak ada tanggal di gambar, kembalikan string kosong \"\".\n"
        "5. `account_name`: pilihkan nama persis dari DAFTAR AKUN AKTIF PENGGUNA yang paling cocok (contoh bukti m-BCA cocokkan ke akun BCA pengguna). Kosongkan jika tidak jelas.\n"
        "6. `target_account_name`: khusus jika `type` = `transfer`, pilihkan nama akun tujuan dari DAFTAR AKUN AKTIF PENGGUNA. Kosongkan jika bukan transfer.\n"
        "7. `category_name`: jika `type` = `expense`, pilih tepat satu nama dari DAFTAR KATEGORI PENGELUARAN AKTIF PENGGUNA "
        "(utamakan konsistensi dengan pola transaksi terbaru pengguna jika relevan). Jika `type` = `income`, pilih dari DAFTAR SUMBER PEMASUKAN STANDAR. Kosongkan jika `transfer`.\n"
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


def _build_split_bill_prompt(
    *,
    accounts: Sequence[Account],
    categories: Sequence[Category],
    reference_date: date,
    recent_transactions: Sequence[Any] = (),
) -> str:
    """Menyusun prompt Gemini Vision khusus ekstraksi item struk untuk fitur Split Bill."""
    active_accounts = [a for a in accounts if a.is_active]
    active_categories = [c for c in categories if c.is_active]

    categories_list = (
        "\n".join(f"- {c.name}" for c in active_categories)
        if active_categories
        else "- Makanan & Minuman\n- Kebutuhan Harian\n- Hiburan & Gaya Hidup\n- Transportasi\n- Lainnya"
    )
    accounts_list = (
        "\n".join(f"- {a.name}" for a in active_accounts)
        if active_accounts
        else "- (belum ada akun terdaftar)"
    )
    patterns = _format_recent_transaction_patterns(recent_transactions, limit=20)
    patterns_section = (
        "POLA KEBIASAAN TRANSAKSI TERBARU PENGGUNA:\n"
        + "\n".join(f"- {p}" for p in patterns)
        + "\n\n"
        if patterns
        else ""
    )

    return (
        "Kamu adalah asisten Split Bill pribadi Indonesia yang sangat akurat membaca struk makanan, "
        "kafe, minimarket, maupun bukti pesanan GoFood/GrabFood/ShopeeFood.\n"
        "Abaikan banner atau pop-up notifikasi HP (iOS/Android) serta status bar di bagian atas screenshot.\n\n"
        f"Tanggal acuan fallback jika tanggal tidak tertulis di struk: {reference_date.isoformat()}\n\n"
        "DAFTAR KATEGORI AKTIF PENGGUNA:\n"
        f"{categories_list}\n\n"
        "DAFTAR AKUN PENGGUNA:\n"
        f"{accounts_list}\n\n"
        f"{patterns_section}"
        "ATURAN EKSTRAKSI SPLIT BILL:\n"
        "1. `merchant`: nama restoran, toko, atau merchant utama (singkat & bersih).\n"
        "2. `transaction_date`: tanggal struk format `YYYY-MM-DD`, kosongkan \"\" jika tidak terbaca.\n"
        "3. `category_guess`: pilih tepat satu nama kategori paling cocok dari DAFTAR KATEGORI AKTIF PENGGUNA.\n"
        "4. `items`: daftar seluruh item/menu yang dibeli. Setiap elemen berisi:\n"
        "   - `item_name`: nama menu/produk tanpa harga.\n"
        "   - `qty`: jumlah unit (angka positif, default 1).\n"
        "   - `unit_price`: harga satuan per unit.\n"
        "   - `subtotal`: total harga baris item tersebut (`qty * unit_price`).\n"
        "   Jangan masukkan pajak, biaya layanan, ongkir, biaya aplikasi, atau diskon ke dalam `items`.\n"
        "5. `tax_amount`: pajak restoran / PB1 / PPN (0 jika tidak ada).\n"
        "6. `service_amount`: service charge / biaya layanan restoran (0 jika tidak ada).\n"
        "7. `fee_amount`: ongkos kirim, biaya platform/aplikasi, biaya kemasan/takeaway, atau biaya admin "
        "(0 jika dicoret, GRATIS, Rp0, atau Bebas Biaya).\n"
        "8. `discount_amount`: total diskon, voucher, atau promo sebagai angka POSITIF (0 jika tidak ada).\n"
        "9. `subtotal`: jumlah subtotal seluruh `items` sebelum pajak, layanan, biaya tambahan, dan diskon.\n"
        "10. `grand_total`: total pembayaran final (Total Bayar / Grand Total) setelah diskon, voucher, pajak, dan biaya layanan.\n"
        "11. `notes`: catatan singkat berguna jika ada (maksimal 120 karakter, tanpa strip panjang).\n\n"
        "Kembalikan HANYA objek JSON valid tanpa teks tambahan dengan skema tepat berikut:\n"
        "{\n"
        '  "merchant": "",\n'
        '  "transaction_date": "",\n'
        '  "category_guess": "",\n'
        '  "items": [\n'
        '    {"item_name": "", "qty": 1, "unit_price": 0, "subtotal": 0}\n'
        "  ],\n"
        '  "tax_amount": 0,\n'
        '  "service_amount": 0,\n'
        '  "fee_amount": 0,\n'
        '  "discount_amount": 0,\n'
        '  "subtotal": 0,\n'
        '  "grand_total": 0,\n'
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
    non_thought_parts = [
        p for p in parts if isinstance(p, dict) and "text" in p and not p.get("thought")
    ]
    selected_parts = non_thought_parts or [
        p for p in parts if isinstance(p, dict) and "text" in p
    ]
    raw_text = "".join(str(p.get("text", "")) for p in selected_parts).strip()
    if not raw_text:
        raise ReceiptScannerError("AI tidak mengembalikan hasil pembacaan struk.")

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
            "temperature": 0,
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
            "Waktu pembacaan struk habis (timeout). Coba unggah ulang gambar yang lebih ringan."
        ) from exc
    except httpx.HTTPError as exc:
        raise ReceiptScannerError(
            f"Gagal terhubung ke layanan Gemini AI (network error): {exc}"
        ) from exc

    if response.status_code >= 400:
        status = response.status_code
        detail = ""
        try:
            err_json = response.json()
            if isinstance(err_json, dict) and isinstance(err_json.get("error"), dict):
                detail = _sanitize_text(err_json["error"].get("message", ""), max_len=140)
        except Exception:
            detail = ""
        suffix = f" ({detail})" if detail else ""
        if status in (401, 403):
            raise ReceiptScannerError(
                "GEMINI_API_KEY ditolak oleh server Gemini. Cek kembali kunci API di pengaturan server.",
                http_status=status,
            )
        if status == 400:
            raise ReceiptScannerError(
                f"Permintaan ke Gemini AI tidak valid (400){suffix}.",
                http_status=400,
            )
        if status == 404:
            raise ReceiptScannerError(
                f"Model Gemini '{model}' tidak ditemukan (404){suffix}.",
                http_status=404,
            )
        if status == 429:
            raise ReceiptScannerError(
                "Kuota permintaan Gemini AI sedang penuh (429). Tunggu sebentar lalu coba scan lagi.",
                http_status=429,
            )
        if status == 503:
            raise ReceiptScannerError(
                "Layanan Gemini AI sedang sibuk sementara (503). Coba lagi beberapa saat lagi.",
                http_status=503,
            )
        raise ReceiptScannerError(
            f"Layanan Gemini AI mengembalikan status {status}{suffix}.",
            http_status=status,
        )

    try:
        return response.json()
    except ValueError as exc:
        raise ReceiptScannerError("Respons dari Gemini AI bukan JSON valid.") from exc


def _classify_gemini_exception(exc: Exception) -> tuple[str, int | None]:
    if isinstance(exc, ReceiptScannerNotConfiguredError):
        return "not_configured", None

    status = getattr(exc, "http_status", None)
    err_text = str(exc).lower()

    if status in (401, 403):
        return "auth", status
    if status == 400:
        return "bad_request", 400
    if status is None and (
        re.search(r"\b(?:401|403)\b", err_text)
        or "gemini_api_key ditolak" in err_text
        or "unauthorized" in err_text
        or "forbidden" in err_text
    ):
        detected_auth = 403 if re.search(r"\b403\b", err_text) else 401
        return "auth", detected_auth
    if status is None and (re.search(r"\b400\b", err_text) or "bad request" in err_text):
        return "bad_request", 400

    if (
        status == 503
        or "503" in err_text
        or "timed out" in err_text
        or "timeout" in err_text
        or "waktu pembacaan struk habis" in err_text
        or isinstance(exc, (httpx.TimeoutException, httpx.HTTPError, TimeoutError, ConnectionError))
        or "network error" in err_text
        or "gagal terhubung" in err_text
    ):
        detected_status = 503 if (status == 503 or "503" in err_text) else status
        return "retryable", detected_status

    if status in (404, 429) or re.search(r"\b(?:404|429)\b", err_text):
        detected = status if status in (404, 429) else (404 if re.search(r"\b404\b", err_text) else 429)
        return "fallback", detected

    return "other", status


def _call_gemini_with_retry_and_fallback(
    *,
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    api_key: str,
    primary_model: str,
    fallback_models: Sequence[str] = GEMINI_FALLBACK_MODELS,
    max_retries_per_model: int = 2,
    base_backoff_seconds: float = 0.35,
    timeout: float = 30.0,
    sleep_fn: Callable[[float], Any] = time.sleep,
) -> tuple[dict[str, Any], str]:
    """Memanggil Gemini Vision dengan retry eksponensial pada 503/timeout dan fallback model berurutan."""
    clean_key = (api_key or "").strip()
    if not clean_key:
        raise ReceiptScannerNotConfiguredError(
            "Fitur Scan Struk / Screenshot membutuhkan GEMINI_API_KEY di pengaturan server."
        )

    clean_primary = (primary_model or get_gemini_model()).strip() or DEFAULT_GEMINI_MODEL
    candidate_models: list[str] = [clean_primary]
    for model_name in fallback_models:
        clean_fallback = str(model_name or "").strip()
        if clean_fallback and clean_fallback not in candidate_models:
            candidate_models.append(clean_fallback)

    last_exc: Exception | None = None
    last_kind = "other"
    last_status: int | None = None

    for model_name in candidate_models:
        for attempt in range(max_retries_per_model + 1):
            try:
                payload = _call_gemini_vision_api(
                    image_bytes=image_bytes,
                    mime_type=mime_type,
                    prompt=prompt,
                    api_key=clean_key,
                    model=model_name,
                    timeout=timeout,
                )
                return payload, model_name
            except Exception as exc:
                kind, status = _classify_gemini_exception(exc)
                last_exc = exc
                last_kind = kind
                last_status = status

                if kind == "not_configured":
                    raise
                if kind == "auth":
                    raise ReceiptScannerError(
                        "GEMINI_API_KEY tidak valid atau ditolak oleh server Gemini. "
                        "Periksa kembali kunci API di pengaturan server.",
                        http_status=status,
                    ) from exc
                if kind == "bad_request":
                    raise ReceiptScannerError(
                        "Permintaan baca gambar ditolak oleh server Gemini (400). "
                        "Pastikan gambar jelas dan formatnya didukung.",
                        http_status=400,
                    ) from exc
                if kind == "retryable":
                    if attempt < max_retries_per_model:
                        if sleep_fn is not None:
                            sleep_fn(base_backoff_seconds * (2 ** attempt))
                        continue
                    break
                if kind == "fallback":
                    break
                if isinstance(exc, ReceiptScannerError):
                    raise
                raise ReceiptScannerError(
                    f"Gagal memanggil layanan Gemini AI: {exc}",
                    http_status=status,
                ) from exc

    if last_status == 429:
        raise ReceiptScannerError(
            "Kuota permintaan seluruh model Gemini AI sedang penuh (429). "
            "Tunggu sebentar lalu coba scan lagi.",
            http_status=429,
        ) from last_exc
    if last_status == 404:
        raise ReceiptScannerError(
            "Model Gemini Vision yang dipilih tidak tersedia (404). "
            "Periksa pengaturan model Gemini di server.",
            http_status=404,
        ) from last_exc
    if last_kind == "retryable" or last_status == 503:
        raise ReceiptScannerError(
            "Layanan Gemini AI sedang sibuk atau waktu tunggu habis setelah beberapa percobaan. "
            "Silakan coba lagi sebentar lagi.",
            http_status=last_status,
        ) from last_exc
    raise ReceiptScannerError(
        f"Gagal memproses gambar dengan Gemini AI: {last_exc}",
        http_status=last_status,
    ) from last_exc


def _validate_image_and_key(
    image_bytes: bytes,
    mime_type: str,
    api_key: str | None = None,
) -> tuple[str, str]:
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
        raise ReceiptScannerError(
            "File gambar kosong. Pilih foto struk atau screenshot yang valid."
        )
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ReceiptScannerError("Ukuran gambar terlalu besar (maksimal 10 MB).")
    return resolved_key, normalized_mime


def scan_receipt_with_gemini(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    *,
    accounts: Sequence[Account | str] = (),
    categories: Sequence[Category | str] = (),
    reference_date: date | None = None,
    api_key: str | None = None,
    model: str | None = None,
    recent_transactions: Sequence[Any] = (),
    model_override: str = "",
    sleep_fn: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """Mengekstrak transaksi terstruktur dari foto struk atau screenshot m-Banking."""
    resolved_key, normalized_mime = _validate_image_and_key(image_bytes, mime_type, api_key)

    normalized_accounts = _normalize_accounts(accounts)
    normalized_categories = _normalize_categories(categories)
    ref_date = reference_date or get_today_wib()

    explicit_override = (model_override or "").strip() or (model or "").strip() or None
    primary_model = get_gemini_model(explicit_override)

    prompt = _build_gemini_prompt(
        accounts=normalized_accounts,
        categories=normalized_categories,
        reference_date=ref_date,
        recent_transactions=recent_transactions,
    )

    raw_response, model_used = _call_gemini_with_retry_and_fallback(
        image_bytes=image_bytes,
        mime_type=normalized_mime,
        prompt=prompt,
        api_key=resolved_key,
        primary_model=primary_model,
        fallback_models=GEMINI_FALLBACK_MODELS,
        sleep_fn=sleep_fn,
    )
    extracted = _extract_json_from_gemini_response(raw_response)

    raw_type = str(
        extracted.get("type") or extracted.get("transaction_type") or "expense"
    ).strip().lower()
    if raw_type in ("income", "pemasukan", "masuk", "credit"):
        tx_type = "income"
    elif raw_type in ("transfer", "tf", "topup", "top-up"):
        tx_type = "transfer"
    else:
        tx_type = "expense"

    amount = _parse_money_value(extracted.get("amount"), allow_zero=True)
    admin_fee = _parse_money_value(extracted.get("admin_fee"), allow_zero=True)
    entry_date, date_detected = _parse_optional_date(
        extracted.get("date") or extracted.get("transaction_date"),
        ref_date,
    )

    raw_desc = _sanitize_text(extracted.get("description"), max_len=120)
    raw_notes = _sanitize_text(extracted.get("notes"), max_len=180)
    raw_acc_name = _sanitize_text(
        extracted.get("account_name") or extracted.get("from_account_name"),
        max_len=80,
    )
    raw_target_acc_name = _sanitize_text(
        extracted.get("target_account_name") or extracted.get("to_account_name"),
        max_len=80,
    )
    raw_cat_name = _sanitize_text(extracted.get("category_name"), max_len=80)

    matched_account = _match_user_account(raw_acc_name, normalized_accounts)
    candidate_target = (
        _match_user_account(
            raw_target_acc_name,
            normalized_accounts,
            exclude_id=matched_account.id if matched_account else None,
            exclude_name=matched_account.name if matched_account else None,
        )
        if raw_target_acc_name
        else None
    )

    # Jika kedua rekening/dompet ada di daftar akun pengguna, otomatis catat sebagai transfer internal.
    if tx_type != "transfer" and matched_account is not None and candidate_target is not None:
        tx_type = "transfer"

    matched_target = candidate_target if tx_type == "transfer" else None

    category_id: int | None = None
    category_name: str | None = None
    income_source: str | None = None

    if tx_type == "expense":
        category_id, category_name = _match_user_category(
            raw_cat_name, raw_desc, raw_notes, normalized_categories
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
        dst_lbl = (
            matched_target.name if matched_target else (raw_target_acc_name or "Akun Tujuan")
        )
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
        "model": model_used,
        "model_used": model_used,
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
        "summary_text": _strip_unicode_dashes(" | ".join(summary_parts)),
        "warnings": [_strip_unicode_dashes(w) for w in warnings],
    }


scan_receipt_image = scan_receipt_with_gemini


def scan_split_bill_receipt(
    image_bytes: bytes,
    *,
    mime_type: str = "image/jpeg",
    categories: Sequence[Category | str] = (),
    account_names: Sequence[Account | str] = (),
    recent_transactions: Sequence[Any] = (),
    model_override: str = "",
    sleep_fn: Callable[[float], Any] = time.sleep,
    reference_date: date | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Mengekstrak rincian item, pajak, biaya tambahan, dan diskon dari struk untuk Split Bill."""
    resolved_key, normalized_mime = _validate_image_and_key(image_bytes, mime_type, api_key)

    normalized_categories = _normalize_categories(categories)
    normalized_accounts = _normalize_accounts(account_names)
    ref_date = reference_date or get_today_wib()

    explicit_override = (model_override or "").strip() or (model or "").strip() or None
    primary_model = get_gemini_model(explicit_override)

    prompt = _build_split_bill_prompt(
        accounts=normalized_accounts,
        categories=normalized_categories,
        reference_date=ref_date,
        recent_transactions=recent_transactions,
    )

    raw_response, model_used = _call_gemini_with_retry_and_fallback(
        image_bytes=image_bytes,
        mime_type=normalized_mime,
        prompt=prompt,
        api_key=resolved_key,
        primary_model=primary_model,
        fallback_models=GEMINI_FALLBACK_MODELS,
        sleep_fn=sleep_fn,
    )
    extracted = _extract_json_from_gemini_response(raw_response)

    merchant = _sanitize_text(
        extracted.get("merchant") or extracted.get("merchant_name"),
        max_len=100,
    )
    entry_date, date_detected = _parse_optional_date(
        extracted.get("transaction_date") or extracted.get("date"),
        ref_date,
    )
    notes = _sanitize_text(extracted.get("notes"), max_len=180)
    raw_cat_guess = _sanitize_text(
        extracted.get("category_guess") or extracted.get("category_name"),
        max_len=80,
    )
    _, matched_cat_name = _match_user_category(
        raw_cat_guess, merchant, notes, normalized_categories
    )
    category_guess = matched_cat_name or raw_cat_guess

    clean_items: list[dict[str, Any]] = []
    raw_items = extracted.get("items")
    if isinstance(raw_items, list):
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            item_name = _sanitize_text(
                raw_item.get("item_name") or raw_item.get("name"),
                max_len=120,
            )
            qty_dec = _parse_qty_decimal(raw_item.get("qty"))
            unit_dec = to_money_decimal(
                _parse_money_value(raw_item.get("unit_price"), allow_zero=True)
            )
            sub_val = _parse_money_value(
                raw_item.get("subtotal") if "subtotal" in raw_item else raw_item.get("amount"),
                allow_zero=True,
            )
            sub_dec = to_money_decimal(sub_val)

            if sub_dec == Decimal("0.00") and unit_dec > Decimal("0.00"):
                sub_dec = (unit_dec * qty_dec).quantize(_MONEY_CENT, rounding=ROUND_HALF_UP)
            elif unit_dec == Decimal("0.00") and sub_dec > Decimal("0.00"):
                unit_dec = (sub_dec / qty_dec).quantize(_MONEY_CENT, rounding=ROUND_HALF_UP)

            if not item_name and sub_dec == Decimal("0.00"):
                continue

            qty_num: int | float = (
                int(qty_dec) if qty_dec == qty_dec.to_integral_value() else float(qty_dec)
            )
            clean_items.append(
                {
                    "item_name": item_name or "Item Struk",
                    "qty": qty_num,
                    "unit_price": to_money_number(unit_dec),
                    "subtotal": to_money_number(sub_dec),
                }
            )

    tax_dec = to_money_decimal(_parse_money_value(extracted.get("tax_amount"), allow_zero=True))
    service_dec = to_money_decimal(
        _parse_money_value(extracted.get("service_amount"), allow_zero=True)
    )
    fee_dec = to_money_decimal(_parse_money_value(extracted.get("fee_amount"), allow_zero=True))
    discount_dec = to_money_decimal(
        _parse_money_value(
            extracted.get("discount_amount"),
            allow_zero=True,
            allow_negative_abs=True,
        )
    )

    items_sum_dec = sum(
        (to_money_decimal(it["subtotal"]) for it in clean_items),
        Decimal("0.00"),
    )
    raw_sub_dec = to_money_decimal(_parse_money_value(extracted.get("subtotal"), allow_zero=True))
    raw_gt_dec = to_money_decimal(
        _parse_money_value(extracted.get("grand_total"), allow_zero=True)
    )

    subtotal_dec = items_sum_dec if items_sum_dec > Decimal("0.00") else raw_sub_dec
    computed_gt_dec = max(
        Decimal("0.00"),
        subtotal_dec + tax_dec + service_dec + fee_dec - discount_dec,
    )
    grand_total_dec = raw_gt_dec if raw_gt_dec > Decimal("0.00") else computed_gt_dec
    if subtotal_dec == Decimal("0.00") and grand_total_dec > Decimal("0.00"):
        subtotal_dec = max(
            Decimal("0.00"),
            grand_total_dec - tax_dec - service_dec - fee_dec + discount_dec,
        )

    warnings: list[str] = []
    if not clean_items:
        warnings.append("Daftar item belum terbaca otomatis. Kamu dapat menambah item secara manual.")
    if grand_total_dec <= Decimal("0.00"):
        warnings.append("Total akhir tagihan belum terbaca jelas. Mohon periksa nominalnya.")
    if not date_detected:
        warnings.append("Tanggal struk tidak terlihat di gambar, diisi otomatis ke tanggal aktif.")

    return {
        "ok": True,
        "configured": True,
        "merchant": merchant,
        "transaction_date": entry_date.isoformat(),
        "date_detected": date_detected,
        "category_guess": category_guess,
        "items": clean_items,
        "tax_amount": to_money_number(tax_dec),
        "service_amount": to_money_number(service_dec),
        "fee_amount": to_money_number(fee_dec),
        "discount_amount": to_money_number(discount_dec),
        "subtotal": to_money_number(subtotal_dec),
        "grand_total": to_money_number(grand_total_dec),
        "notes": notes,
        "model": model_used,
        "model_used": model_used,
        "warnings": [_strip_unicode_dashes(w) for w in warnings],
    }


def _allocate_decimal_exact(
    total_dec: Decimal,
    weights: Sequence[tuple[str, Decimal]],
) -> dict[str, Decimal]:
    """Membagi nominal Decimal dengan pembulatan 2 desimal dan rekonsiliasi tepat 0.01."""
    clean_total = total_dec.quantize(_MONEY_CENT, rounding=ROUND_HALF_UP)
    if not weights:
        return {}

    merged_weights: dict[str, Decimal] = {}
    ordered_names: list[str] = []
    for name, w in weights:
        if name not in merged_weights:
            ordered_names.append(name)
            merged_weights[name] = Decimal("0")
        merged_weights[name] += max(Decimal("0"), w)

    result: dict[str, Decimal] = {name: Decimal("0.00") for name in ordered_names}
    if clean_total == Decimal("0.00"):
        return result

    weight_list = [merged_weights[name] for name in ordered_names]
    weight_sum = sum(weight_list, Decimal("0"))
    if weight_sum <= Decimal("0"):
        weight_list = [Decimal("1") for _ in ordered_names]
        weight_sum = Decimal(len(ordered_names))

    raw_shares: list[Decimal] = []
    allocated: list[Decimal] = []
    for w in weight_list:
        raw = (clean_total * w) / weight_sum
        q = raw.quantize(_MONEY_CENT, rounding=ROUND_HALF_UP)
        raw_shares.append(raw)
        allocated.append(q)

    diff = clean_total - sum(allocated, Decimal("0.00"))
    if diff != Decimal("0.00"):
        active_indices = [idx for idx, w in enumerate(weight_list) if w > Decimal("0")]
        if not active_indices:
            active_indices = list(range(len(allocated)))

        if abs(diff) == _MONEY_CENT:
            best_idx = max(active_indices, key=lambda idx: (allocated[idx], raw_shares[idx], -idx))
            allocated[best_idx] = allocated[best_idx] + diff
        else:
            step = _MONEY_CENT if diff > Decimal("0.00") else -_MONEY_CENT
            steps = int(abs(diff) / _MONEY_CENT)
            for _ in range(steps):
                if step > Decimal("0.00"):
                    best_idx = max(
                        active_indices,
                        key=lambda idx: (
                            raw_shares[idx] - allocated[idx],
                            allocated[idx],
                            -idx,
                        ),
                    )
                else:
                    non_neg = [idx for idx in active_indices if allocated[idx] >= _MONEY_CENT]
                    pool = non_neg if non_neg else active_indices
                    best_idx = max(
                        pool,
                        key=lambda idx: (
                            allocated[idx] - raw_shares[idx],
                            allocated[idx],
                            -idx,
                        ),
                    )
                allocated[best_idx] = allocated[best_idx] + step

    for name, val in zip(ordered_names, allocated):
        result[name] = val
    return result


def _item_attr(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _extract_item_assignment_weights(
    item: Any,
    fallback_participants: Sequence[str],
) -> tuple[list[tuple[str, Decimal]], dict[str, Decimal]]:
    """Menentukan bobot atau nominal eksplisit per peserta untuk satu baris item."""
    explicit_qty_by_person: dict[str, Decimal] = {}
    assignments = _item_attr(item, "assignments")
    assigned_to = _item_attr(item, "assigned_to")
    shares = _item_attr(item, "shares")

    weights: list[tuple[str, Decimal]] = []

    if isinstance(assignments, Sequence) and not isinstance(assignments, (str, bytes)) and assignments:
        for entry in assignments:
            if isinstance(entry, str):
                name = _sanitize_text(entry, max_len=60)
                if name:
                    weights.append((name, Decimal("1")))
            elif isinstance(entry, dict):
                name = _sanitize_text(
                    entry.get("participant") or entry.get("name"),
                    max_len=60,
                )
                if not name:
                    continue
                if entry.get("amount") is not None or entry.get("share_amount") is not None:
                    raw_amt = entry.get("amount") if entry.get("amount") is not None else entry.get("share_amount")
                    amt_dec = max(Decimal("0.00"), to_money_decimal(raw_amt))
                    if amt_dec > Decimal("0.00"):
                        weights.append((name, amt_dec))
                else:
                    raw_q = (
                        entry.get("qty")
                        if entry.get("qty") is not None
                        else (entry.get("quantity") if entry.get("quantity") is not None else entry.get("weight"))
                    )
                    q_dec = _parse_qty_decimal(raw_q) if raw_q is not None else Decimal("1")
                    weights.append((name, q_dec))
                    explicit_qty_by_person[name] = explicit_qty_by_person.get(name, Decimal("0")) + q_dec

    elif isinstance(assigned_to, Sequence) and not isinstance(assigned_to, (str, bytes)) and assigned_to:
        for entry in assigned_to:
            if isinstance(entry, str):
                name = _sanitize_text(entry, max_len=60)
                if name:
                    weights.append((name, Decimal("1")))
            elif isinstance(entry, dict):
                name = _sanitize_text(entry.get("participant") or entry.get("name"), max_len=60)
                if name:
                    q_dec = _parse_qty_decimal(entry.get("qty"))
                    weights.append((name, q_dec))
                    explicit_qty_by_person[name] = explicit_qty_by_person.get(name, Decimal("0")) + q_dec

    elif isinstance(shares, dict) and shares:
        for raw_name, raw_val in shares.items():
            name = _sanitize_text(raw_name, max_len=60)
            if not name:
                continue
            val_dec = max(Decimal("0.00"), to_money_decimal(raw_val or 0))
            if val_dec > Decimal("0.00"):
                weights.append((name, val_dec))

    elif isinstance(shares, Sequence) and not isinstance(shares, (str, bytes)) and shares:
        for entry in shares:
            if isinstance(entry, str):
                name = _sanitize_text(entry, max_len=60)
                if name:
                    weights.append((name, Decimal("1")))
            elif isinstance(entry, dict):
                name = _sanitize_text(entry.get("participant") or entry.get("name"), max_len=60)
                if not name:
                    continue
                if entry.get("amount") is not None:
                    val_dec = max(Decimal("0.00"), to_money_decimal(entry.get("amount")))
                    if val_dec > Decimal("0.00"):
                        weights.append((name, val_dec))
                else:
                    q_dec = _parse_qty_decimal(entry.get("qty"))
                    weights.append((name, q_dec))

    if not weights:
        weights = [(p, Decimal("1")) for p in fallback_participants]

    return weights, explicit_qty_by_person


def calculate_split_bill_shares(
    *,
    items: Sequence[Any],
    participants: Sequence[str],
    tax_amount: MoneyAmount | Decimal | str = 0,
    service_amount: MoneyAmount | Decimal | str = 0,
    fee_amount: MoneyAmount | Decimal | str = 0,
    discount_amount: MoneyAmount | Decimal | str = 0,
    distribution_mode: str = "proportional",
) -> dict[str, Any]:
    """Menghitung pembagian tagihan Split Bill per orang hingga presisi 2 desimal (sen)."""
    mode = (distribution_mode or "proportional").strip().lower()
    if mode not in ("proportional", "equal"):
        raise ValueError("Mode distribusi split bill harus 'proportional' atau 'equal'.")

    tax_dec = max(Decimal("0.00"), to_money_decimal(tax_amount or 0))
    service_dec = max(Decimal("0.00"), to_money_decimal(service_amount or 0))
    fee_dec = max(Decimal("0.00"), to_money_decimal(fee_amount or 0))
    discount_dec = abs(to_money_decimal(discount_amount or 0))

    clean_participants: list[str] = []
    seen_participants: set[str] = set()
    for p in participants:
        name = _sanitize_text(p, max_len=60)
        if name and name not in seen_participants:
            seen_participants.add(name)
            clean_participants.append(name)
    if not clean_participants:
        clean_participants = ["Saya"]
        seen_participants.add("Saya")

    per_person_items_sub: dict[str, Decimal] = {p: Decimal("0.00") for p in clean_participants}
    per_person_items_list: dict[str, list[dict[str, Any]]] = {p: [] for p in clean_participants}

    for raw_item in items:
        item_name = _sanitize_text(
            _item_attr(raw_item, "item_name") or _item_attr(raw_item, "name") or "Item",
            max_len=120,
        )
        qty_dec = _parse_qty_decimal(_item_attr(raw_item, "qty"))
        unit_dec = max(Decimal("0.00"), to_money_decimal(_item_attr(raw_item, "unit_price") or 0))
        raw_sub = _item_attr(raw_item, "subtotal")
        if raw_sub is None:
            raw_sub = _item_attr(raw_item, "amount")
        if raw_sub is not None and str(raw_sub).strip() != "":
            item_sub_dec = max(Decimal("0.00"), to_money_decimal(raw_sub))
            if item_sub_dec == Decimal("0.00") and unit_dec > Decimal("0.00"):
                item_sub_dec = (unit_dec * qty_dec).quantize(_MONEY_CENT, rounding=ROUND_HALF_UP)
        else:
            item_sub_dec = (unit_dec * qty_dec).quantize(_MONEY_CENT, rounding=ROUND_HALF_UP)

        raw_weights, explicit_qty_map = _extract_item_assignment_weights(
            raw_item, clean_participants
        )
        for p_name, _ in raw_weights:
            if p_name not in seen_participants:
                seen_participants.add(p_name)
                clean_participants.append(p_name)
                per_person_items_sub[p_name] = Decimal("0.00")
                per_person_items_list[p_name] = []

        # Gabungkan bobot berulang untuk nama yang sama sebelum membagi nominal item.
        merged_item_weights: dict[str, Decimal] = {}
        ordered_item_people: list[str] = []
        for p_name, w in raw_weights:
            if p_name not in merged_item_weights:
                ordered_item_people.append(p_name)
                merged_item_weights[p_name] = Decimal("0")
            merged_item_weights[p_name] += max(Decimal("0"), w)

        alloc_map = _allocate_decimal_exact(
            item_sub_dec,
            [(p_name, merged_item_weights[p_name]) for p_name in ordered_item_people],
        )
        total_w = sum(merged_item_weights.values(), Decimal("0"))
        for p_name in ordered_item_people:
            share_amt = alloc_map.get(p_name, Decimal("0.00"))
            per_person_items_sub[p_name] += share_amt
            if p_name in explicit_qty_map:
                p_qty_dec = explicit_qty_map[p_name]
            elif total_w > Decimal("0"):
                p_qty_dec = (qty_dec * merged_item_weights[p_name] / total_w).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            else:
                p_qty_dec = qty_dec
            p_qty_val: int | float = (
                int(p_qty_dec)
                if p_qty_dec == p_qty_dec.to_integral_value()
                else float(p_qty_dec)
            )
            per_person_items_list[p_name].append(
                {
                    "item_name": item_name or "Item",
                    "qty": p_qty_val,
                    "amount": to_money_number(share_amt),
                    "subtotal": to_money_number(share_amt),
                }
            )

    subtotal_dec = sum(per_person_items_sub.values(), Decimal("0.00"))
    grand_total_dec = max(
        Decimal("0.00"),
        subtotal_dec + tax_dec + service_dec + fee_dec - discount_dec,
    )

    if mode == "proportional":
        if subtotal_dec > Decimal("0.00"):
            extra_weights = [
                (p, per_person_items_sub[p])
                for p in clean_participants
                if per_person_items_sub[p] > Decimal("0.00")
            ]
        else:
            extra_weights = [(p, Decimal("1")) for p in clean_participants]
    else:
        nonzero_participants = [
            p for p in clean_participants if per_person_items_sub[p] > Decimal("0.00")
        ]
        target_pool = nonzero_participants if nonzero_participants else clean_participants
        extra_weights = [(p, Decimal("1")) for p in target_pool]

    tax_map = _allocate_decimal_exact(tax_dec, extra_weights)
    service_map = _allocate_decimal_exact(service_dec, extra_weights)
    fee_map = _allocate_decimal_exact(fee_dec, extra_weights)
    discount_map = _allocate_decimal_exact(discount_dec, extra_weights)

    row_decimals: list[dict[str, Any]] = []
    for p in clean_participants:
        items_sub_d = per_person_items_sub[p]
        tax_d = tax_map.get(p, Decimal("0.00"))
        srv_d = service_map.get(p, Decimal("0.00"))
        fee_d = fee_map.get(p, Decimal("0.00"))
        disc_d = discount_map.get(p, Decimal("0.00"))
        total_d = items_sub_d + tax_d + srv_d + fee_d - disc_d
        row_decimals.append(
            {
                "participant": p,
                "items_subtotal": items_sub_d,
                "tax_share": tax_d,
                "service_share": srv_d,
                "fee_share": fee_d,
                "discount_share": disc_d,
                "total": total_d,
                "items": per_person_items_list[p],
            }
        )

    # Cegah total negatif bila diskon rata melebihi subtotal seseorang dengan memindahkan selisih diskon.
    if any(r["total"] < Decimal("0.00") for r in row_decimals) and grand_total_dec >= Decimal("0.00"):
        excess_discount = Decimal("0.00")
        for r in row_decimals:
            if r["total"] < Decimal("0.00"):
                excess = -r["total"]
                r["discount_share"] = max(Decimal("0.00"), r["discount_share"] - excess)
                r["total"] = (
                    r["items_subtotal"]
                    + r["tax_share"]
                    + r["service_share"]
                    + r["fee_share"]
                    - r["discount_share"]
                )
                excess_discount += excess
        while excess_discount > Decimal("0.00"):
            positive_rows = [r for r in row_decimals if r["total"] > Decimal("0.00")]
            if not positive_rows:
                break
            top_row = max(positive_rows, key=lambda r: r["total"])
            absorb = min(excess_discount, top_row["total"])
            top_row["discount_share"] += absorb
            top_row["total"] -= absorb
            excess_discount -= absorb

    # Jamin rekonsiliasi 100% persis terhadap grand_total pada peserta dengan porsi terbesar.
    current_sum = sum((r["total"] for r in row_decimals), Decimal("0.00"))
    residual = grand_total_dec - current_sum
    if residual != Decimal("0.00") and row_decimals:
        highest_row = max(row_decimals, key=lambda r: (r["total"], r["items_subtotal"]))
        highest_row["total"] = highest_row["total"] + residual

    shares_output: list[dict[str, Any]] = []
    personal_share_dec = Decimal("0.00")
    for r in row_decimals:
        if r["participant"].strip().lower() == "saya":
            personal_share_dec = r["total"]
        shares_output.append(
            {
                "participant": r["participant"],
                "items_subtotal": to_money_number(r["items_subtotal"]),
                "tax_share": to_money_number(r["tax_share"]),
                "service_share": to_money_number(r["service_share"]),
                "fee_share": to_money_number(r["fee_share"]),
                "discount_share": to_money_number(r["discount_share"]),
                "total": to_money_number(r["total"]),
                "items": r["items"],
            }
        )

    return {
        "subtotal": to_money_number(subtotal_dec),
        "tax_amount": to_money_number(tax_dec),
        "service_amount": to_money_number(service_dec),
        "fee_amount": to_money_number(fee_dec),
        "discount_amount": to_money_number(discount_dec),
        "grand_total": to_money_number(grand_total_dec),
        "personal_share": to_money_number(personal_share_dec),
        "distribution_mode": mode,
        "participants": clean_participants,
        "shares": shares_output,
    }


def _read_data_field(data: Any, key: str, default: Any = None) -> Any:
    if isinstance(data, dict):
        return data.get(key, default)
    return getattr(data, key, default)


def _format_share_date_label(raw_date: Any) -> str:
    if isinstance(raw_date, date) and not isinstance(raw_date, datetime):
        return format_indonesian_date(raw_date)
    text = _sanitize_text(raw_date, max_len=30)
    if not text:
        return "-"
    try:
        parsed = date.fromisoformat(text.split("T")[0].split(" ")[0])
        return format_indonesian_date(parsed)
    except ValueError:
        return text


def format_split_bill_share_text(split_bill_data: dict[str, Any]) -> str:
    """Menyusun teks WhatsApp Bahasa Indonesia yang rapi untuk membagikan rincian Split Bill."""
    merchant = _sanitize_text(
        _read_data_field(split_bill_data, "merchant")
        or _read_data_field(split_bill_data, "title")
        or "Split Bill",
        max_len=100,
    )
    date_label = _format_share_date_label(
        _read_data_field(split_bill_data, "transaction_date")
        or _read_data_field(split_bill_data, "date")
    )

    grand_total_dec = to_money_decimal(
        _read_data_field(split_bill_data, "grand_total")
        or _read_data_field(split_bill_data, "total_amount")
        or 0
    )
    subtotal_dec = to_money_decimal(_read_data_field(split_bill_data, "subtotal") or 0)
    tax_dec = to_money_decimal(_read_data_field(split_bill_data, "tax_amount") or 0)
    service_dec = to_money_decimal(_read_data_field(split_bill_data, "service_amount") or 0)
    fee_dec = to_money_decimal(_read_data_field(split_bill_data, "fee_amount") or 0)
    discount_dec = to_money_decimal(_read_data_field(split_bill_data, "discount_amount") or 0)

    payer_type = _sanitize_text(
        _read_data_field(split_bill_data, "payer_type") or "self",
        max_len=20,
    ).lower()
    payer_name = _sanitize_text(
        _read_data_field(split_bill_data, "payer_name") or "Saya",
        max_len=60,
    )
    dest_info = _sanitize_text(
        _read_data_field(split_bill_data, "destination_account_info")
        or _read_data_field(split_bill_data, "account_info")
        or _read_data_field(split_bill_data, "account_name")
        or "",
        max_len=160,
    )
    notes = _sanitize_text(_read_data_field(split_bill_data, "notes") or "", max_len=180)
    shares = _read_data_field(split_bill_data, "shares") or []

    lines: list[str] = [
        f"*Split Bill: {merchant}*",
        f"Tanggal: {date_label}",
        f"Total Tagihan: {format_rupiah(grand_total_dec)}",
    ]

    if subtotal_dec > Decimal("0.00") and (
        tax_dec > Decimal("0.00")
        or service_dec > Decimal("0.00")
        or fee_dec > Decimal("0.00")
        or discount_dec > Decimal("0.00")
    ):
        lines.append(f"Subtotal Item: {format_rupiah(subtotal_dec)}")
    if tax_dec > Decimal("0.00"):
        lines.append(f"Pajak: {format_rupiah(tax_dec)}")
    if service_dec > Decimal("0.00"):
        lines.append(f"Layanan: {format_rupiah(service_dec)}")
    if fee_dec > Decimal("0.00"):
        lines.append(f"Biaya Tambahan: {format_rupiah(fee_dec)}")
    if discount_dec > Decimal("0.00"):
        lines.append(f"Diskon: -{format_rupiah(discount_dec)}")

    if payer_name:
        lines.append(f"Dibayar oleh: {payer_name}")
    if dest_info:
        lines.append(f"Rekening / Tujuan Transfer: {dest_info}")

    if isinstance(shares, Sequence) and not isinstance(shares, (str, bytes)) and shares:
        lines.append("")
        lines.append("*Rincian per Orang:*")
        for share in shares:
            if not isinstance(share, dict):
                continue
            participant = _sanitize_text(share.get("participant") or "Peserta", max_len=60)
            total_dec = to_money_decimal(share.get("total") or 0)
            is_payer = payer_type == "self" and participant.lower() in (
                "saya",
                payer_name.lower(),
            )
            transfer_hint = "" if is_payer else f" (transfer ke {payer_name})"
            lines.append(f"*{participant}*: {format_rupiah(total_dec)}{transfer_hint}")

            share_items = share.get("items") or []
            if isinstance(share_items, Sequence) and not isinstance(share_items, (str, bytes)):
                for item in share_items:
                    if not isinstance(item, dict):
                        continue
                    it_name = _sanitize_text(
                        item.get("item_name") or item.get("name") or "Item",
                        max_len=100,
                    )
                    it_amt = to_money_decimal(
                        item.get("amount")
                        if item.get("amount") is not None
                        else (item.get("subtotal") or item.get("item_subtotal") or 0)
                    )
                    raw_qty = item.get("qty")
                    qty_label = ""
                    if raw_qty is not None:
                        q_str = str(raw_qty).rstrip("0").rstrip(".") if "." in str(raw_qty) else str(raw_qty)
                        if q_str and q_str != "1":
                            qty_label = f" ({q_str}x)"
                    lines.append(f"  - {it_name}{qty_label}: {format_rupiah(it_amt)}")

            p_tax = to_money_decimal(share.get("tax_share") or 0)
            p_srv = to_money_decimal(share.get("service_share") or 0)
            p_fee = to_money_decimal(share.get("fee_share") or 0)
            p_disc = to_money_decimal(share.get("discount_share") or 0)
            extra_parts: list[str] = []
            if p_tax > Decimal("0.00"):
                extra_parts.append(f"Pajak {format_rupiah(p_tax)}")
            if p_srv > Decimal("0.00"):
                extra_parts.append(f"Layanan {format_rupiah(p_srv)}")
            if p_fee > Decimal("0.00"):
                extra_parts.append(f"Biaya {format_rupiah(p_fee)}")
            if p_disc > Decimal("0.00"):
                extra_parts.append(f"Diskon -{format_rupiah(p_disc)}")
            if extra_parts:
                lines.append(f"  - Penyesuaian: {', '.join(extra_parts)}")

    if notes:
        lines.append("")
        lines.append(f"Catatan: {notes}")

    return _strip_unicode_dashes("\n".join(lines))
