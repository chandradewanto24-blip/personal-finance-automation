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

APP_NAME = "Kontrol Budget Harian — Personal Finance Automation"
APP_VERSION = "0.1.0-phase1"
APP_ENV_LABEL = "Phase 1 — Mode Dummy Data (SQLite Lokal)"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_FILENAME = "phase1_dummy_finance.db"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / DEFAULT_DB_FILENAME

# Prefix/kata kunci nama file database yang diizinkan untuk operasi reset dummy.
SAFE_DUMMY_DB_MARKERS = ("dummy", "test", "demo", "sandbox", "phase1")


@dataclass(frozen=True)
class DefaultBudgetConfig:
    """Nilai default pengaturan budget bulanan dan harian (integer rupiah)."""

    monthly_budget: int = 3_000_000
    default_daily_budget: int = 100_000
    savings_percentage: int = 80
    reward_percentage: int = 10
    next_month_buffer_percentage: int = 10
    maximum_reward: int = 100_000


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
    allowed_transaction_types: tuple[str, ...] = ("expense",)


DEFAULT_BUDGET_CONFIG = DefaultBudgetConfig()
PACING_THRESHOLDS = PacingThresholds()
ADHERENCE_THRESHOLDS = AdherenceThresholds()
REWARD_POLICY = RewardPolicyConfig()
VALIDATION_LIMITS = ValidationLimits()

# Kategori pengeluaran awal untuk Phase 1 (seluruhnya generik dan aman).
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

# Nilai awal tabel application_settings (satu sumber konfigurasi persisten).
DEFAULT_SETTINGS_RECORDS: tuple[tuple[str, str, str], ...] = (
    (
        "default_monthly_budget",
        str(DEFAULT_BUDGET_CONFIG.monthly_budget),
        "Default budget bulanan (rupiah integer) untuk periode baru.",
    ),
    (
        "default_daily_budget",
        str(DEFAULT_BUDGET_CONFIG.default_daily_budget),
        "Default budget dasar harian (rupiah integer) untuk periode baru.",
    ),
    (
        "default_savings_percentage",
        str(DEFAULT_BUDGET_CONFIG.savings_percentage),
        "Persentase default alokasi tabungan dari verified savings.",
    ),
    (
        "default_reward_percentage",
        str(DEFAULT_BUDGET_CONFIG.reward_percentage),
        "Persentase default alokasi reward dari verified savings.",
    ),
    (
        "default_next_month_buffer_percentage",
        str(DEFAULT_BUDGET_CONFIG.next_month_buffer_percentage),
        "Persentase default buffer bulan berikutnya dari verified savings.",
    ),
    (
        "default_maximum_reward",
        str(DEFAULT_BUDGET_CONFIG.maximum_reward),
        "Batas maksimum reward allowance bulanan (rupiah integer).",
    ),
    (
        "pacing_ahead_max",
        str(PACING_THRESHOLDS.ahead_max),
        "Batas atas Pacing Index untuk status Lebih Hemat dari Rencana.",
    ),
    (
        "pacing_on_track_max",
        str(PACING_THRESHOLDS.on_track_max),
        "Batas atas Pacing Index untuk status Sesuai Rencana.",
    ),
    (
        "pacing_at_risk_max",
        str(PACING_THRESHOLDS.at_risk_max),
        "Batas atas Pacing Index untuk status Berisiko (di atas ini Keluar Jalur).",
    ),
    (
        "adherence_excellent_min",
        str(ADHERENCE_THRESHOLDS.excellent_min),
        "Batas bawah Daily Adherence (%) untuk status Sangat Baik.",
    ),
    (
        "adherence_good_min",
        str(ADHERENCE_THRESHOLDS.good_min),
        "Batas bawah Daily Adherence (%) untuk status Baik.",
    ),
    (
        "adherence_monitor_min",
        str(ADHERENCE_THRESHOLDS.monitor_min),
        "Batas bawah Daily Adherence (%) untuk status Perlu Dipantau.",
    ),
    (
        "reward_min_adherence_pct",
        str(REWARD_POLICY.min_daily_adherence_pct),
        "Minimal Daily Adherence (%) agar reward bulanan dapat dibuka.",
    ),
)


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
