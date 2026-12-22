"""Sumber kebenaran tunggal untuk konfigurasi, threshold KPI, dan default Phase 1.

Seluruh threshold KPI dan default bisnis dipusatkan di modul ini agar tidak
tersebar (hard-coded) di berbagai file. Nilai tertentu juga dapat disinkronkan
dengan tabel `application_settings` di SQLite.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

APP_NAME = "Catatan Keuangan - Budget Harian & Rekening"
APP_VERSION = "0.2.0-phase2"
APP_ENV_LABEL = "Mode Simulasi (Data Contoh Lokal)"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_FILENAME = "phase1_dummy_finance.db"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / DEFAULT_DB_FILENAME

# Prefix/kata kunci nama file database yang diizinkan untuk operasi reset dummy.
SAFE_DUMMY_DB_MARKERS = ("dummy", "test", "demo", "sandbox", "phase1", "phase2")

ALLOWED_ACCOUNT_TYPES: tuple[str, ...] = (
    "bank",
    "ewallet",
    "cash",
    "savings",
    "reward_wallet",
)

ACCOUNT_TYPE_LABELS: dict[str, str] = {
    "bank": "Rekening Bank",
    "ewallet": "E-Wallet",
    "cash": "Kas / Tunai",
    "savings": "Tabungan",
    "reward_wallet": "Dompet Reward",
}

ALLOWED_ASSET_GROUPS: tuple[str, ...] = ("liquid", "investment", "fixed")
ASSET_GROUP_LABELS: dict[str, str] = {
    "liquid": "Kas Likuid",
    "investment": "Aset Investasi",
    "fixed": "Aset Tetap",
}

DEFAULT_LIQUID_ASSET_CATEGORIES: tuple[str, ...] = (
    "Kas Cadangan",
    "Valas / Mata Uang Asing",
    "Rekening Darurat",
    "Kas Likuid Lainnya",
)

DEFAULT_INVESTMENT_CATEGORIES: tuple[str, ...] = (
    "Emas",
    "Saham",
    "Reksa Dana",
    "Obligasi / SBN",
    "Crypto",
    "Deposito",
    "Investasi Lainnya",
)

DEFAULT_FIXED_ASSET_CATEGORIES: tuple[str, ...] = (
    "Kendaraan",
    "Elektronik & Gadget",
    "Properti",
    "Aset Tetap Lainnya",
)

ALLOWED_LOCKED_POCKET_TYPES: tuple[str, ...] = (
    "savings_buffer",
    "routine_obligation",
    "other",
)
LOCKED_POCKET_TYPE_LABELS: dict[str, str] = {
    "savings_buffer": "Tabungan / Buffer",
    "routine_obligation": "Kewajiban Rutin",
    "other": "Lainnya",
}

ALLOWED_LIABILITY_GROUPS: tuple[str, ...] = ("short_term", "long_term")
LIABILITY_GROUP_LABELS: dict[str, str] = {
    "short_term": "Utang Jangka Pendek",
    "long_term": "Utang Jangka Panjang",
}

DEFAULT_LIABILITY_CATEGORIES: tuple[str, ...] = (
    "Kartu Kredit",
    "PayLater",
    "Pinjaman Teman / Keluarga",
    "Cicilan Kendaraan",
    "Cicilan Gadget / Elektronik",
    "KPR / Properti",
    "KTA / Pinjaman Lainnya",
)

ALLOWED_REIMBURSEMENT_DIRECTIONS: tuple[str, ...] = ("receivable", "payable")
REIMBURSEMENT_DIRECTION_LABELS: dict[str, str] = {
    "receivable": "Piutang (Orang Lain Berutang)",
    "payable": "Utang (Saya Berutang)",
}

DEFAULT_GOAL_CATEGORIES: tuple[str, ...] = (
    "Dana Darurat",
    "Target Net Worth",
    "Investasi & Pensiun",
    "DP Rumah / Kendaraan",
    "Liburan & Lifestyle",
    "Pendidikan",
    "Target Lainnya",
)

APP_TIMEZONE = "Asia/Jakarta"

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
)



@dataclass(frozen=True)
class DefaultBudgetConfig:
    """Nilai default pengaturan budget bulanan, harian, dan rollover guardrails (integer rupiah)."""

    monthly_budget: int = 3_000_000
    default_daily_budget: int = 100_000
    savings_percentage: int = 80
    reward_percentage: int = 10
    next_month_buffer_percentage: int = 10
    maximum_reward: int = 100_000
    rollover_release_percentage: int = 100
    max_daily_rollover_cap: int = 0  # 0 atau None = tanpa batas
    protected_savings_buffer: int = 0


@dataclass(frozen=True)
class PacingThresholds:
    """Threshold Pacing Index (budget utilization % / time elapsed %)."""

    ahead_max: Decimal = Decimal("0.90")
    on_track_max: Decimal = Decimal("1.05")
    at_risk_max: Decimal = Decimal("1.20")

    label_ahead: str = "Lebih Hemat dari Rencana"
    label_on_track: str = "Sesuai Rencana"
    label_at_risk: str = "Berisiko"
    label_off_track: str = "Keluar Jalur"
    label_not_started: str = "Belum Dimulai"


@dataclass(frozen=True)
class AdherenceThresholds:
    """Threshold Daily dan Weekly Adherence (%)."""

    excellent_min: Decimal = Decimal("90.0")
    good_min: Decimal = Decimal("80.0")
    monitor_min: Decimal = Decimal("70.0")

    label_excellent: str = "Sangat Baik"
    label_good: str = "Baik"
    label_monitor: str = "Perlu Dipantau"
    label_action_needed: str = "Perlu Tindakan"
    label_not_started: str = "Belum Dimulai"


@dataclass(frozen=True)
class RewardPolicyConfig:
    """Kebijakan default kelayakan reward bulanan."""

    min_daily_adherence_pct: Decimal = Decimal("80.0")
    default_savings_percentage: int = 80
    default_reward_percentage: int = 10
    default_next_month_buffer_percentage: int = 10
    default_maximum_reward: int = 100_000


@dataclass(frozen=True)
class ValidationLimits:
    """Batasan validasi input pengguna."""

    min_year: int = 2000
    max_year: int = 2100
    min_amount_rupiah: int = 1
    max_amount_rupiah: int = 1_000_000_000_000  # Rp1 triliun sebagai batas kewajaran
    max_description_length: int = 200
    max_category_name_length: int = 60
    max_account_name_length: int = 60
    allowed_transaction_types: tuple[str, ...] = ("expense",)


DEFAULT_BUDGET_CONFIG = DefaultBudgetConfig()
PACING_THRESHOLDS = PacingThresholds()
ADHERENCE_THRESHOLDS = AdherenceThresholds()
REWARD_POLICY = RewardPolicyConfig()
VALIDATION_LIMITS = ValidationLimits()

# Kategori pengeluaran awal (seluruhnya generik dan aman).
DEFAULT_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("Makanan & Minuman", "expense"),
    ("Transportasi", "expense"),
    ("Kebutuhan Harian", "expense"),
    ("Tagihan & Utilitas", "expense"),
    ("Kesehatan", "expense"),
    ("Hiburan & Gaya Hidup", "expense"),
    ("Pendidikan & Pengembangan", "expense"),
    ("Reward Pribadi", "expense"),
    ("Lainnya", "expense"),
)

# Sumber pemasukan standar untuk pencatatan income Phase 2.
DEFAULT_INCOME_SOURCES: tuple[str, ...] = (
    "Gaji Bulanan",
    "Bonus & Tunjangan",
    "Freelance & Proyek",
    "Investasi & Dividen",
    "Pengembalian / Cashback",
    "Lainnya",
)

# Nilai awal tabel application_settings (satu sumber konfigurasi persisten).
DEFAULT_SETTINGS_RECORDS: tuple[tuple[str, str, str], ...] = (
    (
        "default_monthly_budget",
        str(DEFAULT_BUDGET_CONFIG.monthly_budget),
        "Target budget bulanan bawaan untuk bulan baru (Rp).",
    ),
    (
        "default_daily_budget",
        str(DEFAULT_BUDGET_CONFIG.default_daily_budget),
        "Budget dasar harian bawaan untuk bulan baru (Rp).",
    ),
    (
        "default_savings_percentage",
        str(DEFAULT_BUDGET_CONFIG.savings_percentage),
        "Porsi tabungan bawaan dari sisa budget akhir bulan (%).",
    ),
    (
        "default_reward_percentage",
        str(DEFAULT_BUDGET_CONFIG.reward_percentage),
        "Porsi reward bawaan dari sisa budget akhir bulan (%).",
    ),
    (
        "default_next_month_buffer_percentage",
        str(DEFAULT_BUDGET_CONFIG.next_month_buffer_percentage),
        "Porsi cadangan bulan depan bawaan dari sisa budget (%).",
    ),
    (
        "default_maximum_reward",
        str(DEFAULT_BUDGET_CONFIG.maximum_reward),
        "Batas maksimal jatah reward per bulan (Rp).",
    ),
    (
        "default_rollover_release_percentage",
        str(DEFAULT_BUDGET_CONFIG.rollover_release_percentage),
        "Persentase sisa hemat kemarin yang dilepas ke jatah harian (0-100%, bawaan 100%).",
    ),
    (
        "default_max_daily_rollover_cap",
        str(DEFAULT_BUDGET_CONFIG.max_daily_rollover_cap),
        "Batas maksimal tambahan harian dari sisa kemarin (Rp, 0 berarti bebas).",
    ),
    (
        "default_protected_savings_buffer",
        str(DEFAULT_BUDGET_CONFIG.protected_savings_buffer),
        "Tabungan yang disisihkan dan tidak ikut masuk jatah belanja harian (Rp).",
    ),
    (
        "pacing_ahead_max",
        str(PACING_THRESHOLDS.ahead_max),
        "Batas atas laju belanja untuk status Lebih Hemat dari Rencana.",
    ),
    (
        "pacing_on_track_max",
        str(PACING_THRESHOLDS.on_track_max),
        "Batas atas laju belanja untuk status Sesuai Rencana.",
    ),
    (
        "pacing_at_risk_max",
        str(PACING_THRESHOLDS.at_risk_max),
        "Batas atas laju belanja untuk status Berisiko (di atas ini Keluar Jalur).",
    ),
    (
        "adherence_excellent_min",
        str(ADHERENCE_THRESHOLDS.excellent_min),
        "Batas bawah konsistensi harian (%) untuk status Sangat Baik.",
    ),
    (
        "adherence_good_min",
        str(ADHERENCE_THRESHOLDS.good_min),
        "Batas bawah konsistensi harian (%) untuk status Baik.",
    ),
    (
        "adherence_monitor_min",
        str(ADHERENCE_THRESHOLDS.monitor_min),
        "Batas bawah konsistensi harian (%) untuk status Perlu Dipantau.",
    ),
    (
        "reward_min_adherence_pct",
        str(REWARD_POLICY.min_daily_adherence_pct),
        "Minimal konsistensi harian (%) supaya reward bulanan bisa dibuka.",
    ),
    (
        "gemini_model_override",
        "",
        "Override opsional nama model Gemini Vision untuk scan struk dan split bill.",
    ),
    (
        "wealth_include_receivables",
        "1",
        "Sertakan Piutang aktif dari Buku Utang & Piutang ke Total Aset Mode Kekayaan (1=Ya, 0=Tidak).",
    ),
    (
        "wealth_include_payables",
        "1",
        "Sertakan Utang aktif dari Buku Utang & Piutang ke Total Kewajiban Mode Kekayaan (1=Ya, 0=Tidak).",
    ),
)


def get_app_timezone_name() -> str:
    """Mengembalikan timezone aplikasi IANA aktif (bawaan: Asia/Jakarta / WIB)."""
    raw = os.environ.get("APP_TIMEZONE", "").strip()
    return raw or APP_TIMEZONE


def get_database_url() -> str | None:
    """Mengembalikan `DATABASE_URL` (PostgreSQL / Supabase) jika diatur di environment."""
    raw = os.environ.get("DATABASE_URL", "").strip()
    return raw or None


def get_database_backend() -> str:
    """Menentukan backend database aktif: 'postgres' jika DATABASE_URL valid, selain itu 'sqlite'."""
    url = get_database_url()
    if url and url.lower().startswith(("postgres://", "postgresql://")):
        return "postgres"
    return "sqlite"


def get_database_path(explicit_path: str | Path | None = None) -> Path:
    """Menentukan path file database SQLite aktif.

    Prioritas:
    1. Argumen `explicit_path` jika diberikan.
    2. Environment variable `PFA_DB_PATH` jika diatur.
    3. `DEFAULT_DB_PATH` (`data/phase1_dummy_finance.db`).
    """
    if explicit_path is not None:
        return Path(explicit_path).expanduser().resolve()

    env_path = os.environ.get("PFA_DB_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser().resolve()

    return DEFAULT_DB_PATH.resolve()


def get_app_env() -> str:
    """Mengembalikan mode lingkungan aplikasi dari environment variable `APP_ENV` (bawaan: 'development')."""
    raw = os.environ.get("APP_ENV", "").strip().lower()
    return raw or "development"


def is_production_env() -> bool:
    """Bernilai True jika aplikasi berjalan pada mode produksi (`APP_ENV=production`)."""
    return get_app_env() == "production"


def get_app_pin() -> str | None:
    """Mengembalikan PIN aplikasi dari environment variable `APP_PIN` jika diatur."""
    raw = os.environ.get("APP_PIN", "").strip()
    return raw or None


def get_app_secret_key() -> str | None:
    """Mengembalikan kunci rahasia penandatangan sesi dari environment variable `APP_SECRET_KEY` jika diatur."""
    raw = os.environ.get("APP_SECRET_KEY", "").strip()
    return raw or None


def get_gemini_api_key() -> str | None:
    """Mengembalikan API key Gemini dari environment variable `GEMINI_API_KEY` jika diatur."""
    raw = os.environ.get("GEMINI_API_KEY", "").strip()
    return raw or None


def get_gemini_model(override: str | None = None) -> str:
    """Mengembalikan nama model Gemini Vision aktif (override UI -> env GEMINI_MODEL -> default)."""
    if override is not None and override.strip():
        return override.strip()
    raw = os.environ.get("GEMINI_MODEL", "").strip()
    return raw or DEFAULT_GEMINI_MODEL


def is_receipt_scanner_configured() -> bool:
    """Bernilai True jika GEMINI_API_KEY tersedia untuk fitur Scan Struk / Screenshot."""
    return bool(get_gemini_api_key())


def is_safe_dummy_db_path(db_path: str | Path) -> bool:
    """Memastikan operasi reset hanya menargetkan database dummy/development/test.

    Guardrail ini mencegah reset tidak sengaja pada file database produksi
    atau database non-dummy.
    """
    resolved = Path(db_path).expanduser().resolve()
    lower_name = resolved.name.lower()
    lower_full = str(resolved).lower()

    if any(marker in lower_name for marker in SAFE_DUMMY_DB_MARKERS):
        return True
    if "/tmp/" in lower_full or "pytest" in lower_full:
        return True
    return False

