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

STRICT_TRANSFER_TRIGGERS: tuple[str, ...] = (
    "tf",
    "transfer",
    "topup",
    "top-up",
    "isi_saldo",
    "pindah",
    "pindahkan",
    "tarik_tunai",
    "ambil_cash",
    "ambil_tunai",
    "setor_tunai",
)
SOFT_TRANSFER_TRIGGERS: tuple[str, ...] = ("isi", "kirim", "tarik")
TRANSFER_TRIGGER_WORDS: tuple[str, ...] = STRICT_TRANSFER_TRIGGERS + SOFT_TRANSFER_TRIGGERS
TRANSFER_DIRECTION_WORDS: frozenset[str] = frozenset({"ke", "dari", "dr", "->", "=>"})
CASH_WITHDRAW_TRIGGERS: frozenset[str] = frozenset({"tarik_tunai", "ambil_cash", "ambil_tunai"})
CASH_DEPOSIT_TRIGGERS: frozenset[str] = frozenset({"setor_tunai"})

ACCOUNT_PREPOSITIONS: frozenset[str] = frozenset(
    {"pakai", "pake", "via", "dari", "dr", "lewat", "ke", "di"}
)
LEADING_FILLER_WORDS: frozenset[str] = frozenset(
    {"aku", "saya", "tadi", "pakai", "pake", "via", "dari", "dr", "ke", "lewat", "di"}
)
TRAILING_FILLER_WORDS: frozenset[str] = frozenset(
    {"pakai", "pake", "via", "dari", "dr", "ke", "lewat", "di", "beli", "bayar"}
)
LEADING_VERB_FILLERS: frozenset[str] = frozenset({"beli", "bayar"})

_INFORMAL_STEM_MAP: dict[str, tuple[str, ...]] = {
    "ngopi": ("kopi", "nongkrong", "kafe"),
    "nongki": ("nongkrong", "kopi"),
    "ngekos": ("kos",),
    "kost": ("kos",),
    "ngeteh": ("teh",),
    "nyemil": ("camilan", "snack"),
    "ngemil": ("camilan", "snack"),
    "ngegym": ("gym", "olahraga"),
    "ngedate": ("date", "relationship"),
    "ngemall": ("mall",),
    "mkn": ("makan",),
    "ojol": ("ojek", "transport"),
    "kado": ("hadiah", "gift"),
    "pacaran": ("date", "relationship"),
    "kencan": ("date", "relationship"),
    "temen": ("nongkrong", "teman"),
    "teman": ("nongkrong",),
}

_CATEGORY_SYNONYM_CLUSTERS: tuple[tuple[frozenset[str], frozenset[str]], ...] = (
    (
        frozenset({"nongkrong", "kopi", "kafe", "cafe", "hangout", "coffee"}),
        frozenset(
            {
                "nongkrong",
                "nongki",
                "hangout",
                "ngopi",
                "kopi",
                "coffee",
                "cafe",
                "kafe",
                "wfc",
                "matcha",
                "latte",
                "espresso",
                "americano",
                "boba",
                "fore",
                "kenangan",
                "starbucks",
                "tuku",
                "janji jiwa",
                "tomoro",
                "mixue",
                "bareng",
                "temen",
                "teman",
            }
        ),
    ),
    (
        frozenset({"makan", "makanan", "minum", "minuman", "food", "kuliner", "jajan"}),
        frozenset(
            {
                "makan",
                "makanan",
                "mkn",
                "sarapan",
                "lunch",
                "dinner",
                "warteg",
                "ayam",
                "nasi",
                "mie",
                "bakso",
                "soto",
                "sate",
                "padang",
                "gofood",
                "grabfood",
                "shopeefood",
                "kuliner",
                "resto",
                "restoran",
                "kantin",
                "bekal",
                "jajan",
                "snack",
                "camilan",
                "roti",
                "bakery",
                "burger",
                "pizza",
                "sushi",
                "minum",
                "minuman",
                "teh",
            }
        ),
    ),
    (
        frozenset({"date", "relationship", "pacar", "pasangan", "kencan", "couple"}),
        frozenset(
            {
                "date",
                "ngedate",
                "kencan",
                "pacaran",
                "pacar",
                "doi",
                "pasangan",
                "anniversary",
                "valentine",
                "nonton bareng",
                "makan berdua",
                "couple",
                "relationship",
            }
        ),
    ),
    (
        frozenset({"gift", "hadiah", "kado", "sedekah", "donasi", "sosial"}),
        frozenset(
            {
                "gift",
                "hadiah",
                "kado",
                "bingkisan",
                "hampers",
                "parcel",
                "souvenir",
                "sumbangan",
                "donasi",
                "sedekah",
                "amplop",
                "traktir",
            }
        ),
    ),
    (
        frozenset({"kos", "kost", "kontrakan", "sewa", "hunian", "rumah"}),
        frozenset({"kos", "kost", "ngekos", "kontrakan", "sewa", "apartemen", "ipl", "laundry"}),
    ),
    (
        frozenset({"skincare", "kecantikan", "perawatan", "beauty", "grooming"}),
        frozenset(
            {
                "skincare",
                "serum",
                "sunscreen",
                "toner",
                "moisturizer",
                "cleanser",
                "facial",
                "makeup",
                "kosmetik",
                "perawatan",
                "salon",
                "barbershop",
                "potong rambut",
                "creambath",
            }
        ),
    ),
    (
        frozenset({"olahraga", "sport", "gym", "fitness"}),
        frozenset(
            {
                "olahraga",
                "sport",
                "gym",
                "ngegym",
                "fitness",
                "badminton",
                "bulutangkis",
                "futsal",
                "lari",
                "running",
                "renang",
                "sepeda",
                "yoga",
                "padel",
                "tenis",
            }
        ),
    ),
    (
        frozenset({"transport", "transportasi", "bensin", "kendaraan", "ojol", "komuter"}),
        frozenset(
            {
                "transport",
                "transportasi",
                "bensin",
                "bbm",
                "pertamax",
                "pertalite",
                "pertamina",
                "shell",
                "ojol",
                "ojek",
                "grab",
                "gojek",
                "goride",
                "gocar",
                "grabcar",
                "grabbike",
                "parkir",
                "tol",
                "etoll",
                "mrt",
                "krl",
                "lrt",
                "transjakarta",
                "kereta",
                "angkot",
                "taksi",
                "taxi",
                "bluebird",
                "servis",
                "oli",
            }
        ),
    ),
    (
        frozenset({"kesehatan", "medis", "obat", "dokter"}),
        frozenset(
            {
                "apotek",
                "apotik",
                "obat",
                "vitamin",
                "dokter",
                "klinik",
                "rumah sakit",
                "halodoc",
                "alodokter",
                "gigi",
                "suplemen",
                "kesehatan",
                "puskesmas",
            }
        ),
    ),
    (
        frozenset({"tagihan", "utilitas", "listrik", "internet", "pulsa"}),
        frozenset(
            {
                "listrik",
                "pln",
                "token",
                "pdam",
                "internet",
                "wifi",
                "indihome",
                "biznet",
                "pulsa",
                "paket data",
                "telkomsel",
                "xl",
                "indosat",
                "bpjs",
                "pajak",
                "iuran",
                "tagihan",
            }
        ),
    ),
    (
        frozenset({"hiburan", "hobi", "hobby", "game", "entertainment", "gaya", "hidup"}),
        frozenset(
            {
                "bioskop",
                "xxi",
                "cgv",
                "nonton",
                "netflix",
                "spotify",
                "youtube",
                "disney",
                "game",
                "steam",
                "konser",
                "liburan",
                "hotel",
                "mall",
                "baju",
                "sepatu",
                "fashion",
                "uniqlo",
                "hobi",
                "buku",
                "gramedia",
                "hiburan",
            }
        ),
    ),
    (
        frozenset({"pendidikan", "belajar", "kursus", "pengembangan", "edukasi"}),
        frozenset(
            {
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
                "ebook",
                "pendidikan",
            }
        ),
    ),
)

_HISTORY_STOPWORDS: frozenset[str] = frozenset(
    {
        "dan",
        "di",
        "ke",
        "dari",
        "dr",
        "yang",
        "beli",
        "bayar",
        "pembayaran",
        "belanja",
        "transaksi",
        "pengeluaran",
        "transfer",
        "topup",
        "top-up",
        "dana",
        "uang",
        "biaya",
        "harga",
        "untuk",
        "atau",
        "dengan",
        "pada",
        "pakai",
        "pake",
        "via",
        "lewat",
        "oleh",
        "aku",
        "saya",
        "tadi",
        "hari",
        "ini",
        "kemarin",
        "lusa",
        "bulan",
        "minggu",
        "tahun",
        "pagi",
        "siang",
        "sore",
        "malam",
        "rp",
        "idr",
        "lainnya",
        "harian",
        "khusus",
        "reward",
        "non",
        "split",
        "bill",
        "auto",
        "otomatis",
        "admin",
        "bunga",
        "pajak",
    }
)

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
_N_DAYS_AGO_RE = re.compile(r"\b(\d{1,2})\s+hari(?:\s+yang)?\s+lalu\b", re.IGNORECASE)
_DAY_BEFORE_YESTERDAY_RE = re.compile(r"\blusa\s+lalu\b", re.IGNORECASE)
_TGL_DATE_RE = re.compile(r"\b(?:tgl\.?|tanggal)\s+(\d{1,2})\b", re.IGNORECASE)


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
    category_suggestions: list[dict[str, Any]] = field(default_factory=list)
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


def _stem_id_word(word: str) -> set[str]:
    """Menurunkan bentuk akar dan sinonim informal sederhana untuk kata bahasa Indonesia."""
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    if not w:
        return set()
    stems: set[str] = {w}
    if w in _INFORMAL_STEM_MAP:
        stems.update(_INFORMAL_STEM_MAP[w])

    candidates = [w]
    for suf in ("nya", "ku", "mu", "kan", "an"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            trimmed = w[: -len(suf)]
            stems.add(trimmed)
            candidates.append(trimmed)

    for cand in list(candidates):
        if cand.startswith("nge") and len(cand) >= 6:
            stems.add(cand[3:])
        elif cand.startswith("ng") and len(cand) >= 5:
            rem = cand[2:]
            stems.add(rem)
            stems.add(f"k{rem}")
        elif cand.startswith("ny") and len(cand) >= 5:
            rem = cand[2:]
            stems.add(f"s{rem}")
            stems.add(f"c{rem}")
        else:
            for pre in ("meng", "mem", "men", "ber", "ter", "me"):
                if cand.startswith(pre) and len(cand) - len(pre) >= 3:
                    stems.add(cand[len(pre) :])
    return stems


def _is_edit_distance_at_most_one(a: str, b: str) -> bool:
    """Mengembalikan True jika jarak edit antara dua kata maksimal 1."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = 0
        for ca, cb in zip(a, b):
            if ca != cb:
                diffs += 1
                if diffs > 1:
                    return False
        return True
    short, long_ = (a, b) if la < lb else (b, a)
    i = 0
    j = 0
    skipped = False
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


def _extract_desc_tokens_and_bigrams(text: str) -> tuple[list[str], list[str]]:
    """Mengekstrak token dan bigram bersih dari deskripsi untuk pencocokan riwayat."""
    raw_tokens = re.findall(r"[a-z0-9][a-z0-9\-']{1,}", str(text or "").strip().lower())
    tokens: list[str] = []
    for tok in raw_tokens:
        clean = tok.strip("-'")
        if len(clean) < 3 or clean.isdigit() or clean in _HISTORY_STOPWORDS:
            continue
        if re.fullmatch(r"\d+(?:k|rb|ribu|jt|juta|m)", clean):
            continue
        tokens.append(clean)
    bigrams: list[str] = []
    for i in range(min(len(tokens) - 1, 6)):
        bigrams.append(f"{tokens[i]} {tokens[i + 1]}")
    return tokens, bigrams


def _kw_matches_text(kw: str, text_lower: str, desc_stems: set[str] | None = None) -> bool:
    if " " in kw:
        return kw in text_lower
    if re.search(rf"\b{re.escape(kw)}\b", text_lower):
        return True
    if not kw.isalnum() and kw in text_lower:
        return True
    if desc_stems and kw in desc_stems:
        return True
    return False


def rank_categories_for_description(
    description: str,
    categories: list[Category],
    *,
    is_reward: bool = False,
    custom_keywords: list[Any] | tuple[Any, ...] | None = None,
    history_signals: dict[str, dict[int, int]] | None = None,
    max_suggestions: int = 3,
) -> list[dict[str, Any]]:
    """Memberi skor kategori 4 lapis dan mengembalikan kandidat teratas."""
    by_lower_name = {
        c.name.lower(): c for c in categories if c.is_active and c.id is not None
    }
    by_id = {
        int(c.id): c for c in categories if c.is_active and c.id is not None
    }
    if not by_lower_name:
        return []

    raw_desc = str(description or "").strip().lower()
    text_lower = f" {raw_desc} "
    desc_raw_tokens = [t for t in re.findall(r"[a-z0-9]+", raw_desc) if len(t) >= 2]
    desc_stems: set[str] = set()
    for tok in desc_raw_tokens:
        desc_stems.update(_stem_id_word(tok))

    # Best score per category strictly preserves Layer 1 > reward > Layer 2 > Layer 3 > Layer 4
    best_by_cid: dict[int, tuple[int, int, str]] = {}

    def _record_score(cid: int, score: int, layer: int, reason: str) -> None:
        prev = best_by_cid.get(cid)
        if prev is None or (score, -layer) > (prev[0], -prev[1]):
            best_by_cid[cid] = (score, layer, reason)

    # Lapis 1: Kamus Keyword Pribadi pengguna (skor 300-380)
    if custom_keywords:
        pairs: list[tuple[str, int]] = []
        for entry in custom_keywords:
            extracted = _extract_kw_pair(entry)
            if extracted is not None and extracted[1] in by_id:
                pairs.append(extracted)
        pairs.sort(key=lambda item: (-len(item[0]), item[0]))
        for kw, cid in pairs:
            if _kw_matches_text(kw, text_lower):
                is_phrase = " " in kw
                pts = (340 if is_phrase else 300) + min(40 if is_phrase else 30, len(kw) * 2)
                _record_score(cid, pts, 1, "Cocok kamus pribadi")

    # Penanda Non-Harian eksplisit mengarah ke Reward Pribadi (kalah dari override Kamus pribadi)
    if is_reward and "reward pribadi" in by_lower_name:
        rew_cat = by_lower_name["reward pribadi"]
        _record_score(int(rew_cat.id), 260, 1, "Ditandai Non-Harian")  # type: ignore[arg-type]

    # Lapis 2: Sinyal Riwayat Transaksi pengguna (skor 165-255)
    if history_signals:
        hist_tokens, hist_bigrams = _extract_desc_tokens_and_bigrams(raw_desc)
        matched_keys: list[tuple[str, bool]] = [(bg, True) for bg in dict.fromkeys(hist_bigrams)]
        matched_keys.extend((tok, False) for tok in dict.fromkeys(hist_tokens))
        hist_best: dict[int, int] = {}
        hist_hits: dict[int, int] = {}
        for key, is_bigram in matched_keys:
            counts_map = history_signals.get(key)
            if not counts_map:
                continue
            valid_counts = {
                int(cid): int(cnt)
                for cid, cnt in counts_map.items()
                if int(cid) in by_id and int(cnt) > 0
            }
            if not valid_counts:
                continue
            total_cnt = sum(valid_counts.values())
            for cid, cnt in valid_counts.items():
                if by_id[cid].name.strip().lower() == "lainnya":
                    continue
                dominance = cnt / max(1, total_cnt)
                base = 210 if is_bigram else 175
                pts = int((base + min(45, cnt * 15)) * (0.55 + 0.45 * dominance))
                if pts > hist_best.get(cid, 0):
                    hist_best[cid] = pts
                hist_hits[cid] = hist_hits.get(cid, 0) + 1
        for cid, base_pts in hist_best.items():
            extra = min(30, max(0, hist_hits.get(cid, 1) - 1) * 15)
            _record_score(cid, min(255, base_pts + extra), 2, "Dari riwayatmu")

    # Lapis 3: Nama Kategori Aktif pengguna + stem + sinonim gaul + prefix/typo ringan (skor 100-160)
    ignored_cat_tokens = {"dan", "atau", "non"}
    for cid, cat in by_id.items():
        cat_lower = cat.name.strip().lower()
        if cat_lower == "lainnya":
            continue
        cat_tokens = [
            t
            for t in re.findall(r"[a-z0-9]+", cat_lower)
            if len(t) >= 3 and t not in ignored_cat_tokens
        ]
        cat_stems: set[str] = set()
        for c_tok in cat_tokens:
            cat_stems.update(_stem_id_word(c_tok))

        l3_score = 0
        l3_reason = ""
        if " " in cat_lower and cat_lower in text_lower:
            l3_score = 155
            l3_reason = "Cocok nama kategori"

        direct_overlap = len(cat_stems & desc_stems)
        if direct_overlap >= 1:
            pts = min(160, 140 + (direct_overlap - 1) * 15)
            if pts > l3_score:
                l3_score = pts
                l3_reason = "Cocok nama kategori"

        for target_stems, trigger_terms in _CATEGORY_SYNONYM_CLUSTERS:
            if not (cat_stems & target_stems):
                continue
            hits = 0
            for term in trigger_terms:
                if _kw_matches_text(term, text_lower, desc_stems):
                    hits += 1
            if hits >= 1:
                pts = min(145, 115 + (hits - 1) * 15)
                if pts > l3_score:
                    l3_score = pts
                    l3_reason = "Cocok kategori aktif"

        if l3_score == 0:
            for d_tok in desc_raw_tokens:
                if len(d_tok) < 4:
                    continue
                for c_tok in cat_tokens:
                    if len(c_tok) < 4:
                        continue
                    if c_tok.startswith(d_tok) or d_tok.startswith(c_tok):
                        if 105 > l3_score:
                            l3_score = 105
                            l3_reason = "Mirip nama kategori"
                    elif len(d_tok) >= 5 and len(c_tok) >= 5 and _is_edit_distance_at_most_one(d_tok, c_tok):
                        if 100 > l3_score:
                            l3_score = 100
                            l3_reason = "Mirip nama kategori"

        if l3_score > 0:
            _record_score(cid, l3_score, 3, l3_reason)

    # Lapis 4: Heuristik kata kunci bawaan (skor 75-90)
    for category_name, keywords in CATEGORY_KEYWORDS:
        cat_obj = by_lower_name.get(category_name.lower())
        if cat_obj is None or cat_obj.id is None:
            continue
        cid = int(cat_obj.id)
        for kw in keywords:
            if _kw_matches_text(kw, text_lower, desc_stems):
                pts = 85 if " " in kw else 75
                _record_score(cid, pts, 4, "Saran umum")
                break

    if not best_by_cid:
        fallback = by_lower_name.get("lainnya") or next(iter(by_lower_name.values()))
        return [
            {
                "category_id": int(fallback.id),  # type: ignore[arg-type]
                "category_name": fallback.name,
                "budget_scope": "special" if getattr(fallback, "budget_scope", "daily") == "special" else "daily",
                "reason": "Kategori bawaan",
                "score": 10,
            }
        ]

    ranked = sorted(
        best_by_cid.items(),
        key=lambda item: (-item[1][0], item[1][1], by_id[item[0]].name.lower()),
    )
    limit = max(1, int(max_suggestions))
    results: list[dict[str, Any]] = []
    for cid, (score, _layer, reason) in ranked[:limit]:
        cat_obj = by_id[cid]
        results.append(
            {
                "category_id": cid,
                "category_name": cat_obj.name,
                "budget_scope": "special" if getattr(cat_obj, "budget_scope", "daily") == "special" else "daily",
                "reason": reason,
                "score": int(score),
            }
        )
    return results


def auto_categorize_description(
    description: str,
    categories: list[Category],
    *,
    is_reward: bool = False,
    custom_keywords: list[Any] | tuple[Any, ...] | None = None,
    history_signals: dict[str, dict[int, int]] | None = None,
) -> tuple[int | None, str | None]:
    """Memilih kategori pengeluaran teratas berdasarkan mesin skor 4 lapis."""
    ranked = rank_categories_for_description(
        description,
        categories,
        is_reward=is_reward,
        custom_keywords=custom_keywords,
        history_signals=history_signals,
        max_suggestions=1,
    )
    if not ranked:
        return None, None
    top = ranked[0]
    return int(top["category_id"]), str(top["category_name"])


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
        if len(full_tokens) >= 2 and full_tokens[0] in generic_prefixes:
            short = full_tokens[1:]
            if short and short != ("utama",):
                alias_entries.append((short, acc))
        if acc.account_type == "cash":
            alias_entries.append((("cash",), acc))
            alias_entries.append((("tunai",), acc))
        elif acc.account_type == "savings":
            alias_entries.append((("tabungan",), acc))
            alias_entries.append((("savings",), acc))
        elif acc.account_type == "reward_wallet":
            alias_entries.append((("dompet", "reward"), acc))

    alias_entries.sort(key=lambda item: (-len(item[0]), len(item[1].name)))
    return alias_entries


def _find_account_spans(
    tokens: list[str],
    accounts: list[Account],
) -> list[tuple[int, int, Account]]:
    """Mencari seluruh rentang token akun aktif secara tidak tumpang tindih dari kiri ke kanan."""
    if not tokens or not accounts:
        return []
    norm_tokens = [re.sub(r"[^a-z0-9]", "", t.lower()) for t in tokens]
    aliases = _build_account_aliases(accounts)
    used: set[int] = set()
    spans: list[tuple[int, int, Account]] = []
    for alias_tokens, acc in aliases:
        n = len(alias_tokens)
        if n == 0:
            continue
        for i in range(len(norm_tokens) - n + 1):
            indices = set(range(i, i + n))
            if indices & used:
                continue
            if tuple(norm_tokens[i : i + n]) == alias_tokens:
                spans.append((i, i + n, acc))
                used.update(indices)
    spans.sort(key=lambda item: item[0])
    return spans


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
    """Mencari dan menghapus token nama akun beserta preposisi akun tepat di depannya."""
    if not tokens or not accounts:
        return None, tokens

    norm_tokens = [re.sub(r"[^a-z0-9]", "", t.lower()) for t in tokens]
    aliases = _build_account_aliases(accounts)

    for alias_tokens, acc in aliases:
        n = len(alias_tokens)
        for i in range(len(norm_tokens) - n, -1, -1):
            if tuple(norm_tokens[i : i + n]) == alias_tokens:
                start_idx = i
                if start_idx > 0 and norm_tokens[start_idx - 1] in ACCOUNT_PREPOSITIONS:
                    start_idx -= 1
                remaining = tokens[:start_idx] + tokens[i + n :]
                return acc, remaining
    return None, tokens


def _is_strong_amount_token(token: str, parsed_val: MoneyAmount) -> bool:
    low = token.strip().lower().strip(";()[]").rstrip(",")
    if low.startswith("rp"):
        return True
    if re.search(r"(?:rb|ribu|k|jt|juta|m)$", low):
        return True
    if "." in low or "," in low:
        return True
    return Decimal(str(parsed_val)) >= Decimal("100")


def _extract_primary_amount(tokens: list[str]) -> tuple[MoneyAmount | None, list[str]]:
    """Mengekstrak nominal utama dari posisi mana saja dengan prioritas token nominal yang kuat."""
    for idx, tok in enumerate(tokens):
        parsed = parse_indonesian_amount(tok)
        if parsed is not None and _is_strong_amount_token(tok, parsed):
            return parsed, tokens[:idx] + tokens[idx + 1 :]
    for idx, tok in enumerate(tokens):
        parsed = parse_indonesian_amount(tok)
        if parsed is not None:
            return parsed, tokens[:idx] + tokens[idx + 1 :]
    return None, list(tokens)


def _extract_date_from_text(text: str, reference_date: date) -> tuple[date, str]:
    """Mengekstrak tanggal eksplisit atau relatif dari teks."""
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

    n_days_match = _N_DAYS_AGO_RE.search(working)
    if n_days_match:
        days_ago = int(n_days_match.group(1))
        if 1 <= days_ago <= 30:
            working = (working[: n_days_match.start()] + " " + working[n_days_match.end() :]).strip()
            return reference_date - timedelta(days=days_ago), working

    lusa_match = _DAY_BEFORE_YESTERDAY_RE.search(working)
    if lusa_match:
        working = (working[: lusa_match.start()] + " " + working[lusa_match.end() :]).strip()
        return reference_date - timedelta(days=2), working

    tgl_match = _TGL_DATE_RE.search(working)
    if tgl_match:
        day_i = int(tgl_match.group(1))
        try:
            parsed = date(reference_date.year, reference_date.month, day_i)
            working = (working[: tgl_match.start()] + " " + working[tgl_match.end() :]).strip()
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
    history_signals: dict[str, dict[int, int]] | None = None,
) -> ParsedQuickInput:
    """Mengurai teks transaksi natural Bahasa Indonesia dengan urutan kata bebas."""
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
    working = re.sub(r"\brp\.?\s+(\d)", r"Rp\1", working, flags=re.IGNORECASE)
    working = re.sub(r"\s*(->|=>)\s*", r" \1 ", working)
    working = re.sub(r"\btop\s+up\b", "topup", working, flags=re.IGNORECASE)
    working = re.sub(r"\bisi\s+saldo\b", "isi_saldo", working, flags=re.IGNORECASE)
    working = re.sub(r"\btarik\s+tunai\b", "tarik_tunai", working, flags=re.IGNORECASE)
    working = re.sub(r"\bambil\s+cash\b", "ambil_cash", working, flags=re.IGNORECASE)
    working = re.sub(r"\bambil\s+tunai\b", "ambil_tunai", working, flags=re.IGNORECASE)
    working = re.sub(r"\bsetor\s+tunai\b", "setor_tunai", working, flags=re.IGNORECASE)
    working = re.sub(r"\bself\s+reward\b", "self-reward", working, flags=re.IGNORECASE)
    working = re.sub(r"\bnon\s+harian\b", "non-harian", working, flags=re.IGNORECASE)

    tokens = working.split()
    lower_tokens = [t.lower().strip(",.;:()") for t in tokens]
    account_spans = _find_account_spans(tokens, accounts)
    distinct_acc_ids = {acc.id for _, _, acc in account_spans if acc.id is not None}

    has_any_trigger = any(t in TRANSFER_TRIGGER_WORDS for t in lower_tokens)
    has_strict_first = bool(lower_tokens) and lower_tokens[0] in STRICT_TRANSFER_TRIGGERS
    has_dir = any(t in TRANSFER_DIRECTION_WORDS for t in lower_tokens)
    has_cash_withdraw = any(t in CASH_WITHDRAW_TRIGGERS for t in lower_tokens)
    has_cash_deposit = any(t in CASH_DEPOSIT_TRIGGERS for t in lower_tokens)

    is_transfer = (
        has_strict_first
        or (
            has_any_trigger
            and (
                has_dir
                or len(distinct_acc_ids) >= 2
                or ((has_cash_withdraw or has_cash_deposit) and len(account_spans) >= 1)
            )
        )
        or (len(distinct_acc_ids) >= 2 and has_dir)
    )

    if is_transfer:
        warnings: list[str] = []
        fee_amount: MoneyAmount = 0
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

        amount, remaining_tokens = _extract_primary_amount(cleaned_for_transfer.split())
        transfer_noise = {*TRANSFER_TRIGGER_WORDS, "aku", "saya", "tadi", "uang", "saldo"}
        rem = [
            tok for tok in remaining_tokens if tok.lower().strip(",.;:()") not in transfer_noise
        ]
        lower_rem = [tok.lower().strip(",.;:()") for tok in rem]

        ke_idx = next((i for i, t in enumerate(lower_rem) if t in {"ke", "->", "=>"}), None)
        dari_idx = next((i for i, t in enumerate(lower_rem) if t in {"dari", "dr"}), None)

        from_acc: Account | None = None
        to_acc: Account | None = None
        if ke_idx is not None and dari_idx is not None:
            if dari_idx < ke_idx:
                from_acc = _match_account_text(" ".join(rem[dari_idx + 1 : ke_idx]), accounts)
                to_acc = _match_account_text(" ".join(rem[ke_idx + 1 :]), accounts)
            else:
                to_acc = _match_account_text(" ".join(rem[ke_idx + 1 : dari_idx]), accounts)
                from_acc = _match_account_text(" ".join(rem[dari_idx + 1 :]), accounts)
        elif ke_idx is not None:
            from_acc = _match_account_text(" ".join(rem[:ke_idx]), accounts)
            to_acc = _match_account_text(" ".join(rem[ke_idx + 1 :]), accounts)
        elif dari_idx is not None:
            to_acc = _match_account_text(" ".join(rem[:dari_idx]), accounts)
            right_tokens = rem[dari_idx + 1 :]
            from_acc = _match_account_text(" ".join(right_tokens), accounts)
            if to_acc is None:
                right_spans = _find_account_spans(right_tokens, accounts)
                if len(right_spans) >= 2:
                    from_acc = right_spans[0][2]
                    to_acc = right_spans[1][2]
        else:
            spans = _find_account_spans(rem, accounts)
            if len(spans) >= 2:
                from_acc = spans[0][2]
                to_acc = spans[1][2]
            elif len(spans) == 1:
                if has_cash_deposit:
                    to_acc = spans[0][2]
                else:
                    from_acc = spans[0][2]

        cash_acc = next((a for a in accounts if a.is_active and a.account_type == "cash"), None)
        if (
            has_cash_withdraw
            and from_acc is not None
            and to_acc is None
            and cash_acc is not None
            and cash_acc.id != from_acc.id
        ):
            to_acc = cash_acc
        elif (
            has_cash_deposit
            and to_acc is not None
            and from_acc is None
            and cash_acc is not None
            and cash_acc.id != to_acc.id
        ):
            from_acc = cash_acc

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

    warnings = []
    is_reward = False
    tokens_no_reward: list[str] = []
    for tok in tokens:
        if tok.lower().strip(",.;:()") in REWARD_TRIGGER_WORDS:
            is_reward = True
        else:
            tokens_no_reward.append(tok)

    amount, tokens_no_amount = _extract_primary_amount(tokens_no_reward)
    matched_acc, desc_tokens = _extract_account_from_tokens(tokens_no_amount, accounts)

    while desc_tokens and desc_tokens[0].lower().strip(",.;:()") in LEADING_FILLER_WORDS:
        desc_tokens.pop(0)
    while len(desc_tokens) > 1 and desc_tokens[0].lower().strip(",.;:()") in LEADING_VERB_FILLERS:
        desc_tokens.pop(0)
    while desc_tokens and desc_tokens[-1].lower().strip(",.;:()") in TRAILING_FILLER_WORDS:
        desc_tokens.pop()
    if len(desc_tokens) == 1 and desc_tokens[0].lower().strip(",.;:()") in (
        LEADING_FILLER_WORDS | LEADING_VERB_FILLERS
    ):
        desc_tokens.clear()

    clean_desc = " ".join(desc_tokens).strip()
    if clean_desc:
        clean_desc = clean_desc[0].upper() + clean_desc[1:]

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

    suggestions = rank_categories_for_description(
        clean_desc or raw,
        categories,
        is_reward=is_reward,
        custom_keywords=custom_keywords,
        history_signals=history_signals,
        max_suggestions=3,
    )
    cat_id = int(suggestions[0]["category_id"]) if suggestions else None
    cat_name = str(suggestions[0]["category_name"]) if suggestions else None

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
        category_suggestions=suggestions,
        account_id=matched_acc.id if matched_acc else None,
        account_name=matched_acc.name if matched_acc else None,
        is_reward=is_reward,
        confidence=confidence,
        warnings=warnings,
    )
