"""Integrasi sinkronisasi dua arah Google Sheets (gspread + google-auth).

Aturan arsitektur:
- Tidak mengubah rumus perhitungan budget, rollover, reward, maupun saldo akun
  di `services/`, `models/`, dan `repositories/`.
- Mode fallback otomatis: jika `GOOGLE_SHEET_ID` atau `GOOGLE_SERVICE_ACCOUNT_JSON`
  belum dipasang, seluruh operasi sinkronisasi dilewati dengan aman tanpa error
  sehingga aplikasi tetap berjalan normal memakai SQLite lokal.
- Mendukung 10 tab otomatis di Google Sheets:
  1. `Ringkasan` (Web -> Sheets, ringkasan KPI bulan aktif & per periode)
  2. `Kalender_Harian` (Web -> Sheets, tabel rollover harian tanggal 1 sampai 31)
  3. `Transaksi` (Dua Arah: Pengeluaran, Pemasukan, Transfer, Penyesuaian Saldo)
  4. `Dompet_Akun` (Dua Arah: Nama Akun, Jenis, Saldo Awal, Saldo Saat Ini, Status)
  5. `Pengaturan` (Dua Arah: Target Budget Bulanan, Daftar Kategori, Mode Sandbox, AI Model, & Override Checkup)
  6. `Alokasi_Budget` (Dua Arah: Alokasi Kategori & Sumber Akun Budget Planner)
  7. `Pos_Terkunci` (Dua Arah: Pos Terkunci Non-Operasional)
  8. `Utang_Piutang` (Dua Arah: Buku Utang & Piutang termasuk cicilan & pelunasan)
  9. `Split_Bill` (Dua Arah: Rincian Split Bill per Item ala GoPay)
  10. `Kekayaan_NetWorth` (Dua Arah: Kategori Custom, Aset, Riwayat Gerak, Utang, Snapshot, Target Finansial)
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from config.settings import (
    ACCOUNT_TYPE_LABELS,
    ALLOWED_ACCOUNT_TYPES,
    DEFAULT_CATEGORIES,
    LOCKED_POCKET_TYPE_LABELS,
    get_database_backend,
    get_database_path,
    get_database_url,
    is_production_env,
)
from database.bootstrap import SANDBOX_MODE_CLEAN, SANDBOX_MODE_DEMO, set_sandbox_mode
from database.connection import SQLITE_WRITE_LOCK, SQLiteConnectionManager
from database.migrations import initialize_database
from models.domain import (
    AccountAutomationLog,
    BalanceReconciliation,
    BudgetAllocation,
    BudgetFundingSource,
    DailyBudgetOverride,
    RecurringOccurrence,
    Transaction,
    WealthAssetMovement,
    WealthLiabilityPayment,
)
from services.budget_service import BudgetControlService
from utils.budget_calendar import classify_calendar_day_status
from utils.date_utils import INDONESIAN_MONTHS, INDONESIAN_WEEKDAYS, get_today_wib
from utils.formatting import format_month_year, parse_nominal_decimal, to_money_decimal, to_money_number
from utils.period_selection import resolve_default_active_period

logger = logging.getLogger(__name__)

PRODUCTION_BLOCKED_SYNC_REASONS: frozenset[str] = frozenset({"reset_zero", "load_demo"})


def _is_production_blocked_sync_reason(reason: str | None) -> bool:
    if not is_production_env() or not reason:
        return False
    tokens = {part.strip().lower() for part in str(reason).split(",") if part.strip()}
    return bool(tokens & PRODUCTION_BLOCKED_SYNC_REASONS)

TAB_SUMMARY = "Ringkasan"
TAB_CALENDAR = "Kalender_Harian"
TAB_TRANSACTIONS = "Transaksi"
TAB_ACCOUNTS = "Dompet_Akun"
TAB_SETTINGS = "Pengaturan"
TAB_BUDGET_ALLOC = "Alokasi_Budget"
TAB_LOCKED_POCKETS = "Pos_Terkunci"
TAB_REIMBURSEMENTS = "Utang_Piutang"
LEGACY_TAB_REIMBURSEMENTS = "Talangan_Split"
TAB_SPLIT_BILLS = "Split_Bill"
TAB_WEALTH = "Kekayaan_NetWorth"

ALL_TABS: tuple[str, ...] = (
    TAB_SUMMARY,
    TAB_CALENDAR,
    TAB_TRANSACTIONS,
    TAB_ACCOUNTS,
    TAB_SETTINGS,
    TAB_BUDGET_ALLOC,
    TAB_LOCKED_POCKETS,
    TAB_REIMBURSEMENTS,
    TAB_SPLIT_BILLS,
    TAB_WEALTH,
)

READ_ONLY_TABS: frozenset[str] = frozenset({TAB_SUMMARY, TAB_CALENDAR})
EDITABLE_TABS: frozenset[str] = frozenset(
    {
        TAB_TRANSACTIONS,
        TAB_ACCOUNTS,
        TAB_SETTINGS,
        TAB_BUDGET_ALLOC,
        TAB_LOCKED_POCKETS,
        TAB_REIMBURSEMENTS,
        TAB_SPLIT_BILLS,
        TAB_WEALTH,
    }
)

SUMMARY_HEADERS: list[str] = [
    "Periode",
    "Status Periode",
    "Target Bulanan",
    "Budget Harian",
    "Terpakai Budget",
    "Pengeluaran Reward",
    "Total Keluar",
    "Total Pemasukan",
    "Arus Kas Bersih",
    "Sisa Budget",
    "Laju Belanja",
    "Konsistensi Harian",
    "Konsistensi Mingguan",
    "Status Reward",
    "Jatah Tabungan",
    "Jatah Reward",
    "Cadangan Bulan Depan",
    "Terakhir Sinkron",
]

CALENDAR_HEADERS: list[str] = [
    "Periode",
    "Tanggal",
    "Hari",
    "Status",
    "Budget Dasar",
    "Sisa Bawaan",
    "Jatah Hari Ini",
    "Terpakai Budget",
    "Pengeluaran Reward",
    "Total Keluar",
    "Sisa ke Besok",
]

TRANSACTION_HEADERS: list[str] = [
    "Tanggal",
    "Tipe",
    "Kategori",
    "Keterangan",
    "Nominal",
    "Akun Utama",
    "Akun Tujuan",
    "Biaya Admin",
    "Pakai Reward",
    "Pos Terkunci",
]

ACCOUNT_HEADERS: list[str] = [
    "Nama Akun",
    "Jenis",
    "Saldo Awal",
    "Saldo Saat Ini",
    "Status",
]

SETTINGS_PERIOD_HEADERS: list[str] = [
    "Bulan",
    "Tahun",
    "Target Bulanan",
    "Budget Harian",
    "Maksimal Reward",
    "Porsi Tabungan",
    "Porsi Reward",
    "Porsi Cadangan",
    "Status Periode",
    "Pelepasan Rollover",
    "Batas Rollover Harian",
    "Tabungan Dikunci",
    "Mode Sumber",
    "Mulai Efektif",
    "Cutoff Akhir",
]

BUDGET_ALLOC_HEADERS: list[str] = [
    "Bulan",
    "Tahun",
    "Kategori",
    "Persentase",
    "Nominal Bulanan",
]

SECTION_FUNDING_MARKER = "SUMBER_DANA_BUDGET"
SECTION_DAILY_OVERRIDES_MARKER = "JATAH_HARIAN_CUSTOM"

LOCKED_POCKET_HEADERS: list[str] = [
    "Nama Pos",
    "Tipe",
    "Target Terkunci",
    "Rekening Acuan",
    "Status",
    "Catatan",
]

REIMBURSEMENT_HEADERS: list[str] = [
    "Tanggal",
    "Arah",
    "Pihak",
    "Keterangan",
    "Kategori",
    "Total Tagihan",
    "Porsi Pribadi",
    "Nominal Talangan",
    "Jumlah Orang",
    "Akun Sumber",
    "Status",
    "Akun Pelunasan",
    "Tanggal Lunas",
    "Sudah Dibayar",
    "Jatuh Tempo",
    "Kategori Utang",
    "ID Split Bill",
    "Riwayat Pembayaran JSON",
]

SPLIT_BILL_HEADERS: list[str] = [
    "Tanggal",
    "Merchant",
    "Kategori",
    "Tipe Pembayar",
    "Nama Pembayar",
    "Akun Sumber",
    "Mode Bagi",
    "Pajak",
    "Layanan",
    "Biaya Tambahan",
    "Diskon",
    "Total Tagihan",
    "Porsi Pribadi",
    "Partisipan JSON",
    "Items JSON",
    "Rekening Tujuan",
    "Catatan",
    "ID Split Bill",
]

WEALTH_ASSET_HEADERS: list[str] = [
    "Grup Aset",
    "Kategori",
    "Nama Aset",
    "Nilai Sekarang",
    "Nilai Perolehan",
    "Tanggal Update",
    "Catatan",
]

SECTION_PERSON_PROFILES_MARKER = "PROFIL_ORANG_KONTAK"
PERSON_PROFILE_HEADERS: list[str] = ["ID", "Nama Utama", "Alias", "Catatan"]
OFFSET_ACCOUNT_LABEL = "Impas/Kompensasi"
SECTION_LIABILITIES_MARKER = "DAFTAR_UTANG"
SECTION_SNAPSHOTS_MARKER = "SNAPSHOT_NET_WORTH"
SECTION_GOALS_MARKER = "TARGET_FINANSIAL"
SECTION_CUSTOM_CATEGORIES_MARKER = "KATEGORI_CUSTOM_KEKAYAAN"
SECTION_ASSET_MOVEMENTS_MARKER = "RIWAYAT_ASET"
SECTION_GOAL_CONTRIBUTIONS_MARKER = "SETORAN_TARGET"
SECTION_LIABILITY_PAYMENTS_MARKER = "PEMBAYARAN_UTANG_KEKAYAAN"

SECTION_CATEGORIES_MARKER = "DAFTAR_KATEGORI"
SECTION_CATEGORY_KEYWORDS_MARKER = "KAMUS_KEYWORD"
SECTION_META_MARKER = "PENGATURAN_SISTEM"
SECTION_ACCOUNT_RULES_MARKER = "ATURAN_OTOMATISASI_AKUN"
SECTION_RECONCILIATIONS_MARKER = "RIWAYAT_COCOKKAN_SALDO"
SECTION_AUTOMATION_LOGS_MARKER = "RIWAYAT_OTOMATISASI_AKUN"
SECTION_RECURRING_TEMPLATES_MARKER = "TRANSAKSI_RUTIN"
SECTION_RECURRING_OCCURRENCES_MARKER = "STATUS_TRANSAKSI_RUTIN"

_SHEET_URL_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")
_SHEETS_SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
)

_MONTH_NAME_TO_NUM: dict[str, int] = {
    name.lower(): idx for idx, name in INDONESIAN_MONTHS.items()
}
_MONTH_NAME_TO_NUM.update(
    {
        "jan": 1,
        "feb": 2,
        "mar": 3,
        "apr": 4,
        "mei": 5,
        "may": 5,
        "jun": 6,
        "jul": 7,
        "agu": 8,
        "agt": 8,
        "aug": 8,
        "sep": 9,
        "okt": 10,
        "oct": 10,
        "nov": 11,
        "des": 12,
        "dec": 12,
    }
)

_ACCOUNT_LABEL_TO_TYPE: dict[str, str] = {
    label.lower(): code for code, label in ACCOUNT_TYPE_LABELS.items()
}
_ACCOUNT_LABEL_TO_TYPE.update(
    {
        "bank": "bank",
        "rekening": "bank",
        "ewallet": "ewallet",
        "e-wallet": "ewallet",
        "dompet digital": "ewallet",
        "cash": "cash",
        "tunai": "cash",
        "kas": "cash",
        "savings": "savings",
        "tabungan": "savings",
        "reward_wallet": "reward_wallet",
        "reward": "reward_wallet",
        "dompet reward": "reward_wallet",
    }
)

DEFAULT_SYNC_DEBOUNCE_SECONDS = 1.5

# Pemetaan aksi tulis web ke tab Google Sheets yang benar-benar berubah (hemat kuota & cepat)
REASON_TABS_MAP: dict[str, tuple[str, ...]] = {
    "create_account": (TAB_ACCOUNTS,),
    "update_account": (TAB_ACCOUNTS,),
    "delete_account": (TAB_ACCOUNTS,),
    "create_reconciliation": (TAB_SUMMARY, TAB_ACCOUNTS, TAB_TRANSACTIONS),
    "delete_reconciliation": (TAB_SUMMARY, TAB_ACCOUNTS, TAB_TRANSACTIONS),
    "account_automation": (TAB_ACCOUNTS, TAB_TRANSACTIONS, TAB_SUMMARY, TAB_CALENDAR),
    "delete_automation_log": (TAB_ACCOUNTS, TAB_TRANSACTIONS, TAB_SUMMARY, TAB_CALENDAR),
    "create_transaction": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "update_transaction": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "delete_transaction": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "restore_transaction": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "quick_expense": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "quick_income": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "quick_transfer": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "csv_import": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "create_income": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "update_income": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "delete_income": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "restore_income": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "create_transfer": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "update_transfer": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "delete_transfer": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "disburse_reward": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "save_budget_period": (TAB_SUMMARY, TAB_CALENDAR, TAB_SETTINGS),
    "delete_budget_period": (TAB_SUMMARY, TAB_CALENDAR, TAB_SETTINGS),
    "close_period": (TAB_SUMMARY, TAB_CALENDAR, TAB_SETTINGS),
    "reopen_period": (TAB_SUMMARY, TAB_CALENDAR, TAB_SETTINGS),
    "save_budget_planner": (TAB_SUMMARY, TAB_CALENDAR, TAB_SETTINGS, TAB_BUDGET_ALLOC),
    "start_new_period": (TAB_SETTINGS, TAB_BUDGET_ALLOC, TAB_SUMMARY, TAB_CALENDAR),
    "save_daily_overrides": (TAB_SUMMARY, TAB_CALENDAR, TAB_BUDGET_ALLOC),
    "save_defaults": (TAB_SETTINGS,),
    "ai_config": (TAB_SETTINGS,),
    "save_checkup_assumptions": (TAB_SETTINGS,),
    "dismiss_data_check_hint": (TAB_SETTINGS,),
    "save_wealth_settings": (TAB_SETTINGS, TAB_WEALTH),
    "recurring_transaction": (TAB_SETTINGS,),
    "recurring_record": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_SETTINGS, TAB_LOCKED_POCKETS),
    "create_category": (TAB_SETTINGS,),
    "update_category": (TAB_SETTINGS, TAB_TRANSACTIONS),
    "delete_category": (TAB_SETTINGS, TAB_BUDGET_ALLOC, TAB_REIMBURSEMENTS, TAB_SPLIT_BILLS),
    "category_keywords": (TAB_SETTINGS,),
    "update_transaction_category": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS),
    "locked_pocket": (TAB_LOCKED_POCKETS, TAB_SUMMARY),
    "create_reimbursement": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "update_reimbursement": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "reimbursement_payment": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "delete_reimbursement_payment": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "settle_reimbursement": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "unsettle_reimbursement": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "delete_reimbursement": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "cleanup_orphan_reimbursements": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS, TAB_SPLIT_BILLS),
    "settle_person": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS),
    "merge_person": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS, TAB_SPLIT_BILLS),
    "person_profile": (TAB_REIMBURSEMENTS, TAB_SPLIT_BILLS),
    "split_bill": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS, TAB_SPLIT_BILLS),
    "update_split_bill": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS, TAB_SPLIT_BILLS),
    "delete_split_bill": (TAB_SUMMARY, TAB_CALENDAR, TAB_TRANSACTIONS, TAB_ACCOUNTS, TAB_REIMBURSEMENTS, TAB_SPLIT_BILLS),
    "save_wealth_asset": (TAB_WEALTH,),
    "asset_movement": (TAB_ACCOUNTS, TAB_WEALTH),
    "delete_asset_movement": (TAB_ACCOUNTS, TAB_WEALTH),
    "delete_wealth_asset": (TAB_WEALTH,),
    "save_wealth_liability": (TAB_WEALTH,),
    "delete_wealth_liability": (TAB_ACCOUNTS, TAB_WEALTH),
    "wealth_liability_payment": (TAB_ACCOUNTS, TAB_WEALTH),
    "delete_wealth_liability_payment": (TAB_ACCOUNTS, TAB_WEALTH),
    "save_wealth_custom_category": (TAB_WEALTH,),
    "delete_wealth_custom_category": (TAB_WEALTH,),
    "save_net_worth_snapshot": (TAB_WEALTH,),
    "delete_net_worth_snapshot": (TAB_WEALTH,),
    "save_financial_goal": (TAB_WEALTH,),
    "contribute_financial_goal": (TAB_ACCOUNTS, TAB_WEALTH),
    "delete_goal_contribution": (TAB_ACCOUNTS, TAB_WEALTH),
    "delete_financial_goal": (TAB_WEALTH,),
    "reset_zero": ALL_TABS,
    "load_demo": ALL_TABS,
    "init_5_tabs": ALL_TABS,
    "init_8_tabs": ALL_TABS,
    "init_10_tabs": ALL_TABS,
    "manual_push": ALL_TABS,
}



def resolve_tabs_for_reason(reason: str | None) -> tuple[str, ...]:
    """Menentukan daftar tab Google Sheets yang relevan untuk diperbarui."""
    if not reason:
        return ALL_TABS
    return REASON_TABS_MAP.get(reason, ALL_TABS)


def _parse_deleted_categories_json(raw: str | None) -> set[str]:
    if not raw or not str(raw).strip():
        return set()
    try:
        parsed = json.loads(str(raw))
    except (ValueError, TypeError):
        return set()
    if not isinstance(parsed, list):
        return set()
    return {str(item).strip().lower() for item in parsed if str(item).strip()}


def _parse_dismissed_hints_json(raw: str | None) -> list[str]:
    if not raw or not str(raw).strip():
        return []
    try:
        parsed = json.loads(str(raw))
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    cleaned = [str(item).strip() for item in parsed if str(item).strip()]
    return list(dict.fromkeys(cleaned))[-200:]


def _get_debounce_seconds(override: float | None = None) -> float:
    if override is not None:
        return max(0.0, float(override))
    raw = os.environ.get("SHEETS_SYNC_DEBOUNCE_SECONDS", "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return DEFAULT_SYNC_DEBOUNCE_SECONDS


SHEETS_SYNC_LOCK = threading.RLock()
_QUEUE_LOCK = threading.Lock()
_KNOWN_TABS_CACHE: dict[str, set[str]] = {}

_QUEUE_STATE: dict[str, Any] = {
    "pending_tabs": set(),
    "pending_reasons": [],
    "pending_as_of_date": None,
    "pending_db_path": None,
    "pending_writes": 0,
    "timer": None,
    "in_progress": False,
    "idle_event": threading.Event(),
}
_QUEUE_STATE["idle_event"].set()

# Status sinkronisasi runtime (terbaca oleh endpoint /api/sync/status dan UI Pengaturan)
_RUNTIME_STATE: dict[str, Any] = {
    "last_sync_at": None,
    "last_sync_direction": None,
    "last_sync_status": "idle",  # idle | ok | error | fallback
    "last_sync_message": "Belum ada sinkronisasi.",
    "last_error": None,
    "counts": {},
    "last_updated_tabs": [],
}


@dataclass(frozen=True)
class GoogleSheetsConfig:
    """Konfigurasi koneksi Google Sheets yang dibaca dari environment variables."""

    sheet_id: str | None
    service_account_info: dict[str, Any] | None
    sync_secret: str | None
    config_error: str | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.sheet_id and self.service_account_info and not self.config_error)

    @property
    def sheet_url(self) -> str | None:
        if not self.sheet_id:
            return None
        return f"https://docs.google.com/spreadsheets/d/{self.sheet_id}/edit"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    text = text.replace("Senin\u2013Minggu", "Senin sampai Minggu")
    text = text.replace(" \u2014 ", ", ")
    text = text.replace(" \u2013 ", " - ")
    text = text.replace("\u2014", ", ")
    text = text.replace("\u2013", "-")
    return text


def extract_google_sheet_id(raw: str | None) -> str | None:
    """Mengekstrak ID spreadsheet dari ID polos maupun URL lengkap Google Sheets."""
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    match = _SHEET_URL_RE.search(cleaned)
    if match:
        return match.group(1)
    # Hapus slash atau query jika pengguna menempel fragmen URL
    candidate = cleaned.split("?")[0].split("#")[0].strip("/")
    if "/" in candidate or " " in candidate:
        return None
    return candidate or None


def parse_service_account_json(raw: str | None) -> tuple[dict[str, Any] | None, str | None]:
    """Mengurai teks JSON service account dari environment variable `GOOGLE_SERVICE_ACCOUNT_JSON`."""
    if not raw or not raw.strip():
        return None, None
    text = raw.strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"Format GOOGLE_SERVICE_ACCOUNT_JSON bukan JSON valid: {exc.msg}."
    if not isinstance(parsed, dict):
        return None, "GOOGLE_SERVICE_ACCOUNT_JSON harus berupa objek JSON service account."
    if "client_email" not in parsed or "private_key" not in parsed:
        return None, "GOOGLE_SERVICE_ACCOUNT_JSON wajib berisi field 'client_email' dan 'private_key'."
    if isinstance(parsed.get("private_key"), str):
        parsed["private_key"] = parsed["private_key"].replace("\\n", "\n")
    return parsed, None


def get_google_sheets_config() -> GoogleSheetsConfig:
    """Membaca konfigurasi Google Sheets dan webhook secret dari environment."""
    raw_id = os.environ.get("GOOGLE_SHEET_ID", "").strip()
    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    raw_secret = os.environ.get("SYNC_SECRET", "").strip()

    sheet_id = extract_google_sheet_id(raw_id) if raw_id else None
    sa_info, sa_err = parse_service_account_json(raw_sa)

    config_error: str | None = None
    if raw_id and not sheet_id:
        config_error = "GOOGLE_SHEET_ID tidak valid. Masukkan ID spreadsheet atau URL lengkap Google Sheets."
    elif sa_err:
        config_error = sa_err
    elif sheet_id and not sa_info:
        config_error = "GOOGLE_SHEET_ID sudah diisi, tetapi GOOGLE_SERVICE_ACCOUNT_JSON belum dipasang."

    return GoogleSheetsConfig(
        sheet_id=sheet_id,
        service_account_info=sa_info,
        sync_secret=raw_secret or None,
        config_error=config_error,
    )


def is_sheets_sync_configured() -> bool:
    """Mengembalikan True hanya jika GOOGLE_SHEET_ID dan GOOGLE_SERVICE_ACCOUNT_JSON valid."""
    return get_google_sheets_config().is_configured


def verify_webhook_secret(provided_secret: str | None) -> tuple[bool, int, str]:
    """Memverifikasi header/token webhook terhadap env `SYNC_SECRET` secara constant-time."""
    expected = os.environ.get("SYNC_SECRET", "").strip()
    if not expected:
        return (
            False,
            403,
            "SYNC_SECRET belum diatur di environment server. Pasang SYNC_SECRET dulu untuk mengaktifkan webhook.",
        )
    if not provided_secret or not hmac.compare_digest(provided_secret.strip(), expected):
        return False, 401, "Token sinkronisasi tidak valid."
    return True, 200, "OK"


def _parse_amount_cell(raw: Any, default: int | float = 0) -> int | float:
    """Mengurai nominal Rupiah dari sel Google Sheets dengan presisi hingga 2 angka sen."""
    if raw is None or isinstance(raw, bool):
        return default
    text = str(raw).strip()
    if not text or text in ("-", "--"):
        return default
    try:
        dec = parse_nominal_decimal(
            raw,
            allow_zero=True,
            allow_negative=True,
            round_extra_decimals=True,
        )
        return to_money_number(dec)
    except ValueError:
        return default


def _parse_int_cell(raw: Any, default: int = 0) -> int:
    """Mengurai nilai angka bulat (tahun, bulan, persentase, jumlah orang) dari sel Google Sheets."""
    if raw is None or isinstance(raw, bool):
        return default
    if isinstance(raw, int):
        return raw
    text = str(raw).strip()
    if not text or text in ("-", "--"):
        return default
    negative = False
    if text.startswith("-"):
        negative = True
        text = text[1:].strip()
    elif text.startswith("+"):
        text = text[1:].strip()
    text = re.sub(r"(?i)^rp\.?\s*", "", text).replace(" ", "")
    if not text:
        return default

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
        return default
    if not dec.is_finite():
        return default
    val = int(dec.to_integral_value())
    return -val if negative else val


def _parse_date_cell(raw: Any) -> date | None:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    text = str(raw or "").strip()
    if not text:
        return None
    date_part = text.split("T")[0].split(" ")[0].strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue
    return None


def _parse_month_cell(raw: Any) -> int | None:
    text = str(raw or "").strip().lower()
    if not text:
        return None
    if text.isdigit():
        num = int(text)
        return num if 1 <= num <= 12 else None
    return _MONTH_NAME_TO_NUM.get(text)


def _parse_bool_cell(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in ("ya", "yes", "true", "1", "aktif", "y", "reward")


def _normalize_account_type(raw: Any) -> str:
    key = str(raw or "").strip().lower()
    mapped = _ACCOUNT_LABEL_TO_TYPE.get(key)
    if mapped in ALLOWED_ACCOUNT_TYPES:
        return mapped
    return "bank"


def _normalize_tx_kind(raw: Any) -> str:
    key = str(raw or "").strip().lower()
    if key in ("pemasukan", "income", "masuk", "kredit", "cr"):
        return "income"
    if key in ("transfer", "tf", "pindah", "pindah saldo"):
        return "transfer"
    if key in ("penyesuaian saldo", "rekonsiliasi", "reconciliation", "cocokkan saldo"):
        return "reconciliation"
    return "expense"


def _open_spreadsheet(config: GoogleSheetsConfig) -> Any:
    """Membuka objek spreadsheet gspread menggunakan kredensial service account."""
    if not config.is_configured or not config.sheet_id or not config.service_account_info:
        raise RuntimeError(config.config_error or "Konfigurasi Google Sheets belum lengkap.")

    import gspread
    from google.oauth2.service_account import Credentials

    creds = Credentials.from_service_account_info(
        config.service_account_info,
        scopes=list(_SHEETS_SCOPES),
    )
    client = gspread.authorize(creds)
    return client.open_by_key(config.sheet_id)


def _get_or_create_worksheet(
    spreadsheet: Any,
    title: str,
    *,
    rows: int = 200,
    cols: int = 20,
) -> Any:
    try:
        return spreadsheet.worksheet(title)
    except Exception:
        return spreadsheet.add_worksheet(title=title, rows=rows, cols=cols)


def _pad_rows_rectangular(rows: list[list[Any]]) -> list[list[Any]]:
    """Menyamakan jumlah kolom tiap baris agar sel sisa di tab multi-bagian ikut tertimpa kosong."""
    if not rows:
        return []
    max_cols = max((len(r) for r in rows), default=0)
    if max_cols == 0:
        return [list(r) for r in rows]
    return [list(r) + [""] * (max_cols - len(r)) for r in rows]


def _write_worksheet_rows(worksheet: Any, rows: list[list[Any]]) -> None:
    """Menulis data baru terlebih dulu dengan mode RAW, lalu membersihkan baris sisa di bawahnya."""
    if not rows:
        worksheet.clear()
        return
    padded = _pad_rows_rectangular(rows)
    try:
        worksheet.update(padded, "A1", value_input_option="RAW")
    except TypeError:
        # Kompatibilitas versi gspread lama maupun mock sederhana
        worksheet.update("A1", padded)
    if hasattr(worksheet, "batch_clear"):
        worksheet.batch_clear([f"A{len(padded) + 1}:Z"])


def _read_worksheet_rows(spreadsheet: Any, title: str) -> list[list[str]]:
    try:
        ws = spreadsheet.worksheet(title)
    except Exception:
        return []
    raw_rows = ws.get_all_values()
    return [[str(c) for c in row] for row in raw_rows]


def _cache_key_for_spreadsheet(spreadsheet: Any) -> str:
    sid = getattr(spreadsheet, "id", None)
    return f"{sid or 'mem'}:{id(spreadsheet)}"


def _ensure_tabs_exist_fast(spreadsheet: Any, required_tabs: tuple[str, ...] | list[str]) -> None:
    """Memastikan tab yang dibutuhkan tersedia tanpa berulang kali membaca seluruh sel."""
    cache_key = _cache_key_for_spreadsheet(spreadsheet)
    known = _KNOWN_TABS_CACHE.setdefault(cache_key, set())
    missing = [t for t in required_tabs if t not in known]
    if not missing:
        return
    for tab in missing:
        _get_or_create_worksheet(spreadsheet, tab)
        known.add(tab)


def _ensure_five_tabs_exist(spreadsheet: Any) -> dict[str, Any]:
    """Memastikan seluruh tab standar tersedia dan memiliki header jika masih kosong."""
    headers_by_tab = {
        TAB_SUMMARY: SUMMARY_HEADERS,
        TAB_CALENDAR: CALENDAR_HEADERS,
        TAB_TRANSACTIONS: TRANSACTION_HEADERS,
        TAB_ACCOUNTS: ACCOUNT_HEADERS,
        TAB_SETTINGS: SETTINGS_PERIOD_HEADERS,
        TAB_BUDGET_ALLOC: BUDGET_ALLOC_HEADERS,
        TAB_LOCKED_POCKETS: LOCKED_POCKET_HEADERS,
        TAB_REIMBURSEMENTS: REIMBURSEMENT_HEADERS,
        TAB_SPLIT_BILLS: SPLIT_BILL_HEADERS,
        TAB_WEALTH: WEALTH_ASSET_HEADERS,
    }

    cache_key = _cache_key_for_spreadsheet(spreadsheet)
    known = _KNOWN_TABS_CACHE.setdefault(cache_key, set())
    worksheets: dict[str, Any] = {}
    empty_tabs: list[str] = []

    for tab in ALL_TABS:
        ws = _get_or_create_worksheet(spreadsheet, tab)
        known.add(tab)
        existing = ws.get_all_values()
        if not existing or not any(cell.strip() for row in existing for cell in row):
            empty_tabs.append(tab)
        worksheets[tab] = ws

    if empty_tabs:
        init_payloads = {tab: [headers_by_tab[tab]] for tab in empty_tabs}
        _write_tabs_batch(spreadsheet, init_payloads, empty_tabs, worksheets=worksheets)
    return worksheets


def _write_tabs_batch(
    spreadsheet: Any,
    payloads: dict[str, list[list[Any]]],
    ordered_tabs: list[str] | tuple[str, ...],
    *,
    worksheets: dict[str, Any] | None = None,
) -> str:
    """Menulis tab relevan ke Google Sheets secara batch (1x batch_update lalu 1x batch_clear sisa baris).

    Urutan tulis-dulu-lalu-bersihkan memastikan kegagalan jaringan atau rate-limit tidak pernah
    mengosongkan data lama di Google Sheets.
    Mengembalikan mode penulisan ('batch_update' atau 'worksheet_fallback').
    """
    target_tabs = [t for t in ordered_tabs if t in payloads]
    if not target_tabs:
        return "noop"

    _ensure_tabs_exist_fast(spreadsheet, target_tabs)

    if hasattr(spreadsheet, "values_batch_clear") and hasattr(spreadsheet, "values_batch_update"):
        padded_by_tab = {tab: _pad_rows_rectangular(payloads[tab]) for tab in target_tabs}
        data_items = [
            {"range": f"'{tab}'!A1", "values": padded_by_tab[tab]}
            for tab in target_tabs
            if padded_by_tab[tab]
        ]
        if data_items:
            spreadsheet.values_batch_update(
                {
                    "valueInputOption": "RAW",
                    "data": data_items,
                }
            )
        clear_ranges = [
            f"'{tab}'!A{len(padded_by_tab[tab]) + 1}:Z" if padded_by_tab[tab] else f"'{tab}'!A1:Z"
            for tab in target_tabs
        ]
        spreadsheet.values_batch_clear({"ranges": clear_ranges})
        return "batch_update"

    # Fallback ramah untuk mock sederhana yang belum mengimplementasikan values_batch_update
    for tab in target_tabs:
        ws = worksheets[tab] if (worksheets and tab in worksheets) else _get_or_create_worksheet(spreadsheet, tab)
        _write_worksheet_rows(ws, payloads[tab])
    return "worksheet_fallback"


def _build_sheet_payloads(
    service: BudgetControlService,
    *,
    as_of_date: date | None = None,
    tabs: tuple[str, ...] | list[str] | set[str] | None = None,
) -> dict[str, list[list[Any]]]:
    """Menyusun isi tab Google Sheets yang diminta saja dari state aplikasi saat ini."""
    requested = set(tabs) if tabs is not None else set(ALL_TABS)
    ref_date = as_of_date or get_today_wib()
    now_str = _utc_now_iso()

    result: dict[str, list[list[Any]]] = {}

    need_periods = bool(requested & {TAB_SUMMARY, TAB_CALENDAR, TAB_SETTINGS})
    periods = (
        sorted(service.list_budget_periods(), key=lambda p: (p.year, p.month))
        if need_periods
        else []
    )

    # ------------------------------------------------------------------
    # 1. Tab Ringkasan & 2. Tab Kalender_Harian (hanya dihitung bila diminta)
    # ------------------------------------------------------------------
    if requested & {TAB_SUMMARY, TAB_CALENDAR}:
        def_y, def_m = resolve_default_active_period(periods, ref_date)
        target_ym_list = [(p.year, p.month, True) for p in periods]
        if not target_ym_list:
            target_ym_list = [(def_y, def_m, False)]

        summary_rows: list[list[Any]] = [SUMMARY_HEADERS]
        calendar_rows: list[list[Any]] = [CALENDAR_HEADERS]

        active_snapshot = None
        active_exists = False

        for y, m, exists in target_ym_list:
            snap = service.get_dashboard_snapshot(y, m, as_of_date=ref_date)
            if (y, m) == (def_y, def_m) or active_snapshot is None:
                active_snapshot = snap
                active_exists = exists

            ms = snap.monthly_summary
            rw = snap.reward_evaluation
            period_label = format_month_year(y, m)
            status_p = (
                "Belum Diatur"
                if not exists
                else ("Tertutup" if snap.budget_period.period_closed else "Terbuka")
            )
            if TAB_SUMMARY in requested:
                summary_rows.append(
                    [
                        period_label,
                        status_p,
                        to_money_number(ms.monthly_budget) if exists else 0,
                        to_money_number(ms.default_daily_budget) if exists else 0,
                        to_money_number(ms.core_budget_expense),
                        to_money_number(ms.reward_expense),
                        to_money_number(ms.total_cash_outflow),
                        to_money_number(ms.total_cash_inflow),
                        to_money_number(ms.net_cash_flow),
                        to_money_number(ms.remaining_budget) if exists else 0,
                        f"{ms.pacing_index:.2f}x" if (exists and ms.pacing_index is not None) else "Belum Tersedia",
                        f"{ms.daily_adherence_pct:.1f}%" if (exists and ms.daily_adherence_pct is not None) else "Belum Tersedia",
                        f"{ms.weekly_adherence_pct:.1f}%" if (exists and ms.weekly_adherence_pct is not None) else "Belum Tersedia",
                        "Belum Diatur" if not exists else _clean_text(rw.status_label),
                        to_money_number(rw.savings_allocation) if exists else 0,
                        to_money_number(rw.reward_allowance) if exists else 0,
                        to_money_number(rw.next_month_buffer) if exists else 0,
                        now_str,
                    ]
                )

            if TAB_CALENDAR in requested:
                for day in snap.daily_summaries:
                    st_lbl, _ = classify_calendar_day_status(day)
                    weekday_name = INDONESIAN_WEEKDAYS[day.target_date.weekday()]
                    calendar_rows.append(
                        [
                            period_label,
                            day.target_date.isoformat(),
                            weekday_name,
                            "Belum Diatur" if not exists else st_lbl,
                            to_money_number(day.daily_base_budget) if exists else 0,
                            to_money_number(day.usable_opening_rollover) if (exists and day.is_elapsed) else 0,
                            to_money_number(day.effective_available_today) if (exists and day.is_elapsed) else 0,
                            to_money_number(day.actual_today),
                            to_money_number(day.reward_spending_today),
                            to_money_number(day.total_cash_outflow_today),
                            to_money_number(day.closing_rollover) if (exists and day.is_elapsed) else 0,
                        ]
                    )

        if TAB_SUMMARY in requested and active_snapshot is not None:
            summary_rows.append([])
            summary_rows.append(
                [
                    f"Indikator Kesehatan ({format_month_year(active_snapshot.budget_period.year, active_snapshot.budget_period.month)})",
                    "Nilai",
                    "Status",
                    "Catatan",
                ]
            )
            for metric in active_snapshot.kpi_report.as_list():
                summary_rows.append(
                    [
                        _clean_text(metric.label),
                        "Rp0" if not active_exists else _clean_text(metric.formatted_value),
                        "Belum Diatur" if not active_exists else _clean_text(metric.status_label),
                        _clean_text(metric.explanation),
                    ]
                )

        if TAB_SUMMARY in requested:
            result[TAB_SUMMARY] = summary_rows
        if TAB_CALENDAR in requested:
            result[TAB_CALENDAR] = calendar_rows

    # ------------------------------------------------------------------
    # 3. Tab Transaksi (Pengeluaran, Pemasukan, Transfer, Penyesuaian Saldo)
    # ------------------------------------------------------------------
    if TAB_TRANSACTIONS in requested:
        all_transfers = service.list_transfers()
        fee_tx_ids = {t.fee_transaction_id for t in all_transfers if t.fee_transaction_id is not None}
        all_reimbs_for_skip = service.list_reimbursements()
        reimb_linked_tx_ids = {
            r.linked_transaction_id for r in all_reimbs_for_skip if r.linked_transaction_id is not None
        }
        all_split_bills_for_skip = service.list_split_bills()
        split_bill_linked_tx_ids = {
            sb.linked_transaction_id for sb in all_split_bills_for_skip if sb.linked_transaction_id is not None
        }
        auto_linked_tx_ids = {
            lg.linked_transaction_id
            for lg in service.list_account_automation_logs(include_skipped=True)
            if lg.linked_transaction_id is not None
        }

        all_expenses = service.transaction_repo.list_by_date_range(
            date(2000, 1, 1),
            date(2100, 12, 31),
            include_deleted=False,
        )
        all_incomes = (
            service.income_repo.list_by_date_range(
                date(2000, 1, 1),
                date(2100, 12, 31),
                include_deleted=False,
            )
            if service.income_repo is not None
            else []
        )
        all_recons = service.list_reconciliations()

        combined_entries: list[tuple[date, int, int, list[Any]]] = []

        for tx in all_expenses:
            if tx.id is not None and (
                tx.id in fee_tx_ids
                or tx.id in reimb_linked_tx_ids
                or tx.id in split_bill_linked_tx_ids
                or tx.id in auto_linked_tx_ids
                or tx.split_bill_id is not None
            ):
                # Biaya admin transfer/otomatisasi & porsi split bill tersimpan di tab masing-masing agar tidak dobel saat pull.
                continue
            combined_entries.append(
                (
                    tx.transaction_date,
                    1,
                    tx.id or 0,
                    [
                        tx.transaction_date.isoformat(),
                        "Pengeluaran",
                        _clean_text(tx.category_name or "Lainnya"),
                        _clean_text(tx.description),
                        to_money_number(tx.amount),
                        _clean_text(tx.account_name or ""),
                        "",
                        0,
                        "Ya" if tx.is_reward else "Tidak",
                        _clean_text(tx.locked_pocket_name or ""),
                    ],
                )
            )

        for inc in all_incomes:
            combined_entries.append(
                (
                    inc.entry_date,
                    0,
                    inc.id or 0,
                    [
                        inc.entry_date.isoformat(),
                        "Pemasukan",
                        _clean_text(inc.source or "Lainnya"),
                        _clean_text(inc.notes),
                        to_money_number(inc.amount),
                        _clean_text(inc.account_name or ""),
                        "",
                        0,
                        "Tidak",
                        "",
                    ],
                )
            )

        for tr in all_transfers:
            combined_entries.append(
                (
                    tr.transfer_date,
                    2,
                    tr.id or 0,
                    [
                        tr.transfer_date.isoformat(),
                        "Transfer",
                        "",
                        _clean_text(tr.notes),
                        to_money_number(tr.amount),
                        _clean_text(tr.from_account_name or ""),
                        _clean_text(tr.to_account_name or ""),
                        to_money_number(tr.fee_amount),
                        "Tidak",
                        "",
                    ],
                )
            )

        for rec in all_recons:
            combined_entries.append(
                (
                    rec.reconciliation_date,
                    3,
                    rec.id or 0,
                    [
                        rec.reconciliation_date.isoformat(),
                        "Penyesuaian Saldo",
                        "",
                        _clean_text(rec.notes),
                        to_money_number(rec.actual_balance),
                        _clean_text(rec.account_name or ""),
                        "",
                        0,
                        "Tidak",
                        "",
                    ],
                )
            )

        combined_entries.sort(key=lambda item: (item[0], item[1], item[2]))
        result[TAB_TRANSACTIONS] = [TRANSACTION_HEADERS] + [item[3] for item in combined_entries]

    # ------------------------------------------------------------------
    # 4. Tab Dompet_Akun
    # ------------------------------------------------------------------
    if TAB_ACCOUNTS in requested:
        accounts = service.list_accounts(active_only=False)
        acc_rows: list[list[Any]] = [ACCOUNT_HEADERS]
        for acc in accounts:
            acc_rows.append(
                [
                    _clean_text(acc.name),
                    ACCOUNT_TYPE_LABELS.get(acc.account_type, acc.account_type),
                    to_money_number(acc.initial_balance),
                    to_money_number(acc.current_balance),
                    "Aktif" if acc.is_active else "Nonaktif",
                ]
            )

        configured_rules = [
            acc for acc in accounts if acc.interest_enabled or acc.admin_fee_enabled
        ]
        if configured_rules:
            acc_rows.append([])
            acc_rows.append([SECTION_ACCOUNT_RULES_MARKER])
            acc_rows.append(
                [
                    "Akun",
                    "Bunga Aktif",
                    "Bunga % p.a.",
                    "Frekuensi",
                    "Tgl Bunga",
                    "Basis Hari",
                    "Pembulatan",
                    "Tgl Mulai Bunga",
                    "Mode Pajak",
                    "Pajak Custom %",
                    "Admin Aktif",
                    "Biaya Admin",
                    "Tgl Admin",
                    "Admin Pengaruhi Budget",
                ]
            )
            for acc in configured_rules:
                acc_rows.append(
                    [
                        _clean_text(acc.name),
                        "Ya" if acc.interest_enabled else "Tidak",
                        float(acc.interest_rate_pa or 0),
                        acc.interest_frequency,
                        int(acc.interest_day),
                        int(acc.interest_day_count),
                        acc.interest_rounding,
                        acc.interest_start_date.isoformat() if acc.interest_start_date else "",
                        acc.interest_tax_mode,
                        float(acc.interest_tax_rate or 0),
                        "Ya" if acc.admin_fee_enabled else "Tidak",
                        to_money_number(acc.monthly_admin_fee),
                        int(acc.admin_fee_day),
                        "Ya" if acc.admin_fee_affects_budget else "Tidak",
                    ]
                )

        all_recons_sec = sorted(
            service.list_reconciliations(),
            key=lambda rec: (rec.reconciliation_date, rec.id or 0),
        )
        if all_recons_sec:
            acc_rows.append([])
            acc_rows.append([SECTION_RECONCILIATIONS_MARKER])
            acc_rows.append(
                ["Akun", "Tanggal", "Saldo Catatan", "Saldo Aktual", "Selisih", "Catatan"]
            )
            for rec in all_recons_sec:
                acc_rows.append(
                    [
                        _clean_text(rec.account_name or ""),
                        rec.reconciliation_date.isoformat(),
                        to_money_number(rec.system_balance),
                        to_money_number(rec.actual_balance),
                        to_money_number(rec.discrepancy_amount),
                        _clean_text(rec.notes),
                    ]
                )

        all_auto_logs = service.list_account_automation_logs(include_skipped=True)
        if all_auto_logs:
            acc_rows.append([])
            acc_rows.append([SECTION_AUTOMATION_LOGS_MARKER])
            acc_rows.append(
                [
                    "Akun",
                    "Tipe",
                    "Tanggal",
                    "Status",
                    "Basis Saldo",
                    "Bruto",
                    "Pajak",
                    "Netto",
                    "Pengaruhi Budget",
                    "Catatan",
                ]
            )
            for lg in all_auto_logs:
                acc_rows.append(
                    [
                        _clean_text(lg.account_name or ""),
                        lg.rule_type,
                        lg.effective_date.isoformat(),
                        lg.status,
                        to_money_number(lg.base_balance),
                        to_money_number(lg.gross_amount),
                        to_money_number(lg.tax_amount),
                        to_money_number(lg.net_amount),
                        "Ya" if lg.affects_budget else "Tidak",
                        _clean_text(lg.notes),
                    ]
                )

        result[TAB_ACCOUNTS] = acc_rows

    # ------------------------------------------------------------------
    # 5. Tab Pengaturan (Periode Budget + Daftar Kategori + Metadata & Asumsi Checkup)
    # ------------------------------------------------------------------
    if TAB_SETTINGS in requested:
        categories = service.list_categories(active_only=False)
        sandbox_mode = service.get_sandbox_mode()
        assumptions = service.get_checkup_assumptions()
        ai_override = service.get_ai_model_override()
        wealth_integ = service.get_wealth_integration_settings()
        settings_rows: list[list[Any]] = [SETTINGS_PERIOD_HEADERS]
        for p in periods:
            settings_rows.append(
                [
                    int(p.month),
                    int(p.year),
                    to_money_number(p.monthly_budget),
                    to_money_number(p.default_daily_budget),
                    to_money_number(p.maximum_reward),
                    int(p.savings_percentage),
                    int(p.reward_percentage),
                    int(p.next_month_buffer_percentage),
                    "Tertutup" if p.period_closed else "Terbuka",
                    int(p.rollover_release_percentage),
                    to_money_number(p.max_daily_rollover_cap or 0),
                    to_money_number(p.protected_savings_buffer),
                    p.funding_mode if p.funding_mode in ("manual", "accounts") else "manual",
                    p.effective_start_date.isoformat() if p.effective_start_date else "",
                    p.effective_end_date.isoformat() if p.effective_end_date else "",
                ]
            )

        settings_rows.append([])
        settings_rows.append([SECTION_CATEGORIES_MARKER])
        settings_rows.append(["Nama Kategori", "Status", "Tipe Budget"])
        for cat in categories:
            scope_label = "Khusus" if getattr(cat, "budget_scope", "daily") == "special" else "Harian"
            settings_rows.append([_clean_text(cat.name), "Aktif" if cat.is_active else "Nonaktif", scope_label])

        category_keywords = service.list_category_keywords()
        if category_keywords:
            settings_rows.append([])
            settings_rows.append([SECTION_CATEGORY_KEYWORDS_MARKER])
            settings_rows.append(["Keyword", "Kategori"])
            for kw in category_keywords:
                if kw.keyword and kw.category_name:
                    settings_rows.append([_clean_text(kw.keyword), _clean_text(kw.category_name)])

        settings_rows.append([])
        settings_rows.append([SECTION_META_MARKER])
        settings_rows.append(["Kunci", "Nilai"])
        settings_rows.append(["sandbox_mode", sandbox_mode])
        deleted_cats_sorted = sorted(service.get_deleted_categories())
        settings_rows.append(
            ["deleted_categories", json.dumps(deleted_cats_sorted, ensure_ascii=False)]
        )
        dismissed_hints = service.get_dismissed_data_check_hints()
        settings_rows.append(
            ["dismissed_data_check_hints", json.dumps(dismissed_hints, ensure_ascii=False)]
        )
        if ai_override:
            settings_rows.append(["gemini_model_override", ai_override])
        settings_rows.append(
            ["wealth_include_receivables", "true" if wealth_integ["include_receivables"] else "false"]
        )
        settings_rows.append(
            ["wealth_include_payables", "true" if wealth_integ["include_payables"] else "false"]
        )
        for a_key, a_val in (
            ("checkup_emergency_fund_override", assumptions["emergency_fund_override"]),
            ("checkup_monthly_income_override", assumptions["monthly_income_override"]),
            ("checkup_monthly_saving_override", assumptions["monthly_saving_override"]),
            ("checkup_monthly_expense_override", assumptions["monthly_expense_override"]),
        ):
            if a_val is not None:
                settings_rows.append([a_key, str(a_val)])
        settings_rows.append(["terakhir_sinkron", now_str])

        rec_templates = service.list_recurring_templates(active_only=False)
        if rec_templates:
            settings_rows.append([])
            settings_rows.append([SECTION_RECURRING_TEMPLATES_MARKER])
            settings_rows.append(
                [
                    "Nama",
                    "Tipe",
                    "Nominal",
                    "Kategori",
                    "Dompet",
                    "Pos Terkunci",
                    "Tgl Jatuh Tempo",
                    "Sumber Pemasukan",
                    "Catatan",
                    "Status",
                ]
            )
            for tpl in rec_templates:
                settings_rows.append(
                    [
                        _clean_text(tpl.name),
                        tpl.tx_type,
                        to_money_number(tpl.amount),
                        _clean_text(tpl.category_name or ""),
                        _clean_text(tpl.account_name or ""),
                        _clean_text(tpl.locked_pocket_name or ""),
                        int(tpl.due_day),
                        _clean_text(tpl.income_source or "Lainnya"),
                        _clean_text(tpl.notes),
                        "Aktif" if tpl.is_active else "Nonaktif",
                    ]
                )

            tpl_name_by_id = {int(t.id): t.name for t in rec_templates if t.id is not None}
            rec_occurrences = service.list_recurring_occurrences()
            if rec_occurrences:
                settings_rows.append([])
                settings_rows.append([SECTION_RECURRING_OCCURRENCES_MARKER])
                settings_rows.append(["Nama", "Tahun", "Bulan", "Status", "Tanggal Aksi"])
                for occ in rec_occurrences:
                    tname = tpl_name_by_id.get(int(occ.template_id))
                    if not tname:
                        continue
                    settings_rows.append(
                        [
                            _clean_text(tname),
                            int(occ.year),
                            int(occ.month),
                            occ.status,
                            occ.action_date.isoformat() if occ.action_date else "",
                        ]
                    )

        result[TAB_SETTINGS] = settings_rows

    # ------------------------------------------------------------------
    # 6. Tab Alokasi_Budget (Alokasi Kategori + Sumber Dana Akun)
    # ------------------------------------------------------------------
    if TAB_BUDGET_ALLOC in requested:
        allocs = service.list_all_budget_allocations()
        sources = service.list_all_budget_funding_sources()
        alloc_rows: list[list[Any]] = [BUDGET_ALLOC_HEADERS]
        for al in allocs:
            alloc_rows.append(
                [
                    int(al.month),
                    int(al.year),
                    _clean_text(al.category_name or "Lainnya"),
                    int(al.percentage),
                    to_money_number(al.allocated_amount),
                ]
            )
        alloc_rows.append([])
        alloc_rows.append([SECTION_FUNDING_MARKER])
        alloc_rows.append(["Bulan", "Tahun", "Nama Akun", "Persentase", "Nominal Ditarik"])
        for src in sources:
            alloc_rows.append(
                [
                    int(src.month),
                    int(src.year),
                    _clean_text(src.account_name or ""),
                    int(src.percentage),
                    to_money_number(src.drawn_amount),
                ]
            )
        daily_overrides = service.list_all_daily_overrides()
        alloc_rows.append([])
        alloc_rows.append([SECTION_DAILY_OVERRIDES_MARKER])
        alloc_rows.append(["Bulan", "Tahun", "Tanggal", "Jatah Custom", "Catatan"])
        for ov in daily_overrides:
            alloc_rows.append(
                [
                    int(ov.month),
                    int(ov.year),
                    ov.target_date.isoformat(),
                    to_money_number(ov.custom_amount),
                    _clean_text(ov.notes),
                ]
            )
        result[TAB_BUDGET_ALLOC] = alloc_rows

    # ------------------------------------------------------------------
    # 7. Tab Pos_Terkunci (Amplop Alokasi Non-Operasional)
    # ------------------------------------------------------------------
    if TAB_LOCKED_POCKETS in requested:
        pockets = service.list_locked_pockets(active_only=False)
        pocket_rows: list[list[Any]] = [LOCKED_POCKET_HEADERS]
        for p in pockets:
            pocket_rows.append(
                [
                    _clean_text(p.name),
                    LOCKED_POCKET_TYPE_LABELS.get(p.pocket_type, p.pocket_type),
                    to_money_number(p.allocated_amount),
                    _clean_text(p.account_name or ""),
                    "Aktif" if p.is_active else "Nonaktif",
                    _clean_text(p.notes),
                ]
            )
        result[TAB_LOCKED_POCKETS] = pocket_rows

    # ------------------------------------------------------------------
    # 8. Tab Utang_Piutang (Buku Utang & Piutang termasuk cicilan)
    # ------------------------------------------------------------------
    if TAB_REIMBURSEMENTS in requested:
        reimbs = service.list_reimbursements()
        reimb_rows: list[list[Any]] = [REIMBURSEMENT_HEADERS]
        for r in reimbs:
            status_lbl = (
                "Lunas"
                if r.status == "settled"
                else ("Sebagian" if r.status == "partial" else "Belum Lunas")
            )
            payments_payload = [
                {
                    "date": pay.payment_date.isoformat(),
                    "amount": to_money_number(pay.amount),
                    "account": OFFSET_ACCOUNT_LABEL if pay.account_id is None else _clean_text(pay.account_name or ""),
                    "is_offset": pay.account_id is None,
                    "notes": _clean_text(pay.notes),
                }
                for pay in r.payments
            ]
            reimb_rows.append(
                [
                    r.transaction_date.isoformat(),
                    (
                        "Saya Talangin"
                        if r.direction == "receivable"
                        else ("Pinjaman Masuk Dompet" if r.account_id is not None else "Ditalangin Teman")
                    ),
                    _clean_text(r.counterparty),
                    _clean_text(r.description),
                    _clean_text(r.category_name or "Lainnya"),
                    to_money_number(r.total_amount),
                    to_money_number(r.personal_share),
                    to_money_number(r.reimbursable_amount),
                    int(r.split_count),
                    _clean_text(r.account_name or ""),
                    status_lbl,
                    (
                        OFFSET_ACCOUNT_LABEL
                        if r.status == "settled" and r.settlement_account_id is None
                        else _clean_text(r.settlement_account_name or "")
                    ),
                    r.settlement_date.isoformat() if r.settlement_date else "",
                    to_money_number(r.paid_amount),
                    r.due_date.isoformat() if r.due_date else "",
                    _clean_text(r.debt_category),
                    int(r.split_bill_id) if r.split_bill_id is not None else "",
                    json.dumps(payments_payload, ensure_ascii=False) if payments_payload else "",
                ]
            )
        profiles_export = service.list_person_profiles()
        if profiles_export:
            reimb_rows.append([])
            reimb_rows.append([SECTION_PERSON_PROFILES_MARKER])
            reimb_rows.append(PERSON_PROFILE_HEADERS)
            for prof in profiles_export:
                reimb_rows.append(
                    [
                        int(prof.id) if prof.id is not None else "",
                        _clean_text(prof.canonical_name),
                        ", ".join(_clean_text(a) for a in prof.aliases),
                        _clean_text(prof.notes),
                    ]
                )
        result[TAB_REIMBURSEMENTS] = reimb_rows

    # ------------------------------------------------------------------
    # 9. Tab Split_Bill (Rincian Split Bill per Item Ala GoPay)
    # ------------------------------------------------------------------
    if TAB_SPLIT_BILLS in requested:
        split_bills = service.list_split_bills()
        sb_rows: list[list[Any]] = [SPLIT_BILL_HEADERS]
        for sb in split_bills:
            items_payload = [
                {
                    "item_name": _clean_text(it.item_name),
                    "qty": float(it.qty),
                    "unit_price": to_money_number(it.unit_price),
                    "subtotal": to_money_number(it.subtotal),
                    "assignments": list(it.assignments),
                }
                for it in sb.items
            ]
            sb_rows.append(
                [
                    sb.transaction_date.isoformat(),
                    _clean_text(sb.merchant),
                    _clean_text(sb.category_name or "Lainnya"),
                    sb.payer_type,
                    _clean_text(sb.payer_name),
                    _clean_text(sb.account_name or ""),
                    sb.distribution_mode,
                    to_money_number(sb.tax_amount),
                    to_money_number(sb.service_amount),
                    to_money_number(sb.fee_amount),
                    to_money_number(sb.discount_amount),
                    to_money_number(sb.grand_total),
                    to_money_number(sb.personal_share),
                    json.dumps(list(sb.participants), ensure_ascii=False),
                    json.dumps(items_payload, ensure_ascii=False),
                    _clean_text(sb.destination_account_info),
                    _clean_text(sb.notes),
                    int(sb.id) if sb.id is not None else "",
                ]
            )
        result[TAB_SPLIT_BILLS] = sb_rows

    # ------------------------------------------------------------------
    # 10. Tab Kekayaan_NetWorth (Kategori Custom, Aset, Riwayat, Utang, Snapshot, Target)
    # ------------------------------------------------------------------
    if TAB_WEALTH in requested:
        assets = service.list_wealth_assets()
        liabilities = service.list_wealth_liabilities()
        snapshots = service.list_net_worth_snapshots()
        goals = service.list_financial_goals()
        custom_cats = service.list_wealth_custom_categories()
        asset_movements = service.list_wealth_asset_movements()
        goal_contribs = service.list_goal_contributions()
        liability_payments = service.list_wealth_liability_payments()

        asset_name_by_id = {int(a.id): a.name for a in assets if a.id is not None}
        liability_name_by_id = {int(l.id): l.name for l in liabilities if l.id is not None}
        goal_name_by_id = {int(g.id): g.name for g in goals if g.id is not None}
        account_name_by_id = {
            int(acc.id): acc.name for acc in service.list_accounts(active_only=False) if acc.id is not None
        }
        pocket_name_by_id = {
            int(pk.id): pk.name for pk in service.list_locked_pockets(active_only=False) if pk.id is not None
        }

        wealth_rows: list[list[Any]] = [WEALTH_ASSET_HEADERS]
        for a in assets:
            grp_lbl = (
                "Kas Likuid"
                if a.asset_group == "liquid"
                else ("Investasi" if a.asset_group == "investment" else "Aset Tetap")
            )
            wealth_rows.append(
                [
                    grp_lbl,
                    _clean_text(a.category),
                    _clean_text(a.name),
                    to_money_number(a.current_value),
                    to_money_number(a.acquisition_value),
                    a.updated_date.isoformat() if a.updated_date else ref_date.isoformat(),
                    _clean_text(a.notes),
                ]
            )
        wealth_rows.append([])
        wealth_rows.append([SECTION_LIABILITIES_MARKER])
        wealth_rows.append(["Grup Utang", "Kategori", "Nama Utang", "Sisa Utang", "Cicilan Bulanan", "Jatuh Tempo", "Catatan"])
        for liab in liabilities:
            wealth_rows.append(
                [
                    "Jangka Pendek" if liab.liability_group == "short_term" else "Jangka Panjang",
                    _clean_text(liab.category),
                    _clean_text(liab.name),
                    to_money_number(liab.remaining_amount),
                    to_money_number(liab.monthly_installment),
                    liab.due_date.isoformat() if liab.due_date else "",
                    _clean_text(liab.notes),
                ]
            )
        wealth_rows.append([])
        wealth_rows.append([SECTION_SNAPSHOTS_MARKER])
        wealth_rows.append(
            [
                "Bulan",
                "Tahun",
                "Tanggal Snapshot",
                "Aset Kas",
                "Aset Investasi",
                "Aset Tetap",
                "Total Aset",
                "Utang Pendek",
                "Utang Panjang",
                "Total Utang",
                "Kekayaan Bersih",
                "Catatan",
            ]
        )
        for snap in snapshots:
            wealth_rows.append(
                [
                    int(snap.month),
                    int(snap.year),
                    snap.snapshot_date.isoformat(),
                    to_money_number(snap.cash_assets),
                    to_money_number(snap.investment_assets),
                    to_money_number(snap.fixed_assets),
                    to_money_number(snap.total_assets),
                    to_money_number(snap.short_term_liabilities),
                    to_money_number(snap.long_term_liabilities),
                    to_money_number(snap.total_liabilities),
                    to_money_number(snap.net_worth),
                    _clean_text(snap.notes),
                ]
            )
        wealth_rows.append([])
        wealth_rows.append([SECTION_GOALS_MARKER])
        wealth_rows.append(
            [
                "Nama Target",
                "Kategori",
                "Target Nominal",
                "Nominal Terkumpul",
                "Setoran Bulanan",
                "Tanggal Target",
                "Catatan",
                "Akun Tertaut",
                "Pos Tertaut",
                "Aset Tertaut",
            ]
        )
        for goal in goals:
            wealth_rows.append(
                [
                    _clean_text(goal.name),
                    _clean_text(goal.category),
                    to_money_number(goal.target_amount),
                    to_money_number(goal.current_amount),
                    to_money_number(goal.monthly_contribution),
                    goal.target_date.isoformat() if goal.target_date else "",
                    _clean_text(goal.notes),
                    _clean_text(account_name_by_id.get(goal.linked_account_id, "") if goal.linked_account_id else ""),
                    _clean_text(pocket_name_by_id.get(goal.linked_pocket_id, "") if goal.linked_pocket_id else ""),
                    _clean_text(asset_name_by_id.get(goal.linked_asset_id, "") if goal.linked_asset_id else ""),
                ]
            )
        wealth_rows.append([])
        wealth_rows.append([SECTION_CUSTOM_CATEGORIES_MARKER])
        wealth_rows.append(["Tipe", "Nama Kategori", "Grup Induk"])
        for c in custom_cats:
            type_lbl = "Aset" if c.entity_type == "asset" else ("Utang" if c.entity_type == "liability" else "Target")
            wealth_rows.append([type_lbl, _clean_text(c.name), _clean_text(c.parent_group)])

        wealth_rows.append([])
        wealth_rows.append([SECTION_ASSET_MOVEMENTS_MARKER])
        wealth_rows.append(
            ["Nama Aset", "Tipe Gerak", "Nominal", "Nilai Sebelum", "Nilai Sesudah", "Selisih", "Dompet", "Tanggal", "Catatan"]
        )
        for mv in asset_movements:
            wealth_rows.append(
                [
                    _clean_text(asset_name_by_id.get(mv.asset_id, "")),
                    mv.movement_type,
                    to_money_number(mv.amount),
                    to_money_number(mv.previous_value),
                    to_money_number(mv.new_value),
                    to_money_number(mv.delta_value),
                    _clean_text(mv.account_name or ""),
                    mv.movement_date.isoformat() if mv.movement_date else ref_date.isoformat(),
                    _clean_text(mv.notes),
                ]
            )

        wealth_rows.append([])
        wealth_rows.append([SECTION_GOAL_CONTRIBUTIONS_MARKER])
        wealth_rows.append(["Nama Target", "Nominal", "Dompet", "Tanggal", "Catatan"])
        for gc in goal_contribs:
            wealth_rows.append(
                [
                    _clean_text(goal_name_by_id.get(gc.goal_id, "")),
                    to_money_number(gc.amount),
                    _clean_text(gc.account_name or ""),
                    gc.contribution_date.isoformat() if gc.contribution_date else ref_date.isoformat(),
                    _clean_text(gc.notes),
                ]
            )

        wealth_rows.append([])
        wealth_rows.append([SECTION_LIABILITY_PAYMENTS_MARKER])
        wealth_rows.append(["Nama Utang", "Nominal", "Dompet", "Tanggal", "Catatan"])
        for lp in liability_payments:
            wealth_rows.append(
                [
                    _clean_text(liability_name_by_id.get(lp.liability_id, lp.liability_name or "")),
                    to_money_number(lp.amount),
                    _clean_text(lp.account_name or ""),
                    lp.payment_date.isoformat() if lp.payment_date else ref_date.isoformat(),
                    _clean_text(lp.notes),
                ]
            )
        result[TAB_WEALTH] = wealth_rows

    return result



def _parse_settings_sheet(rows: list[list[str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    """Mengurai tab Pengaturan menjadi (periods, categories, meta_map)."""
    periods: list[dict[str, Any]] = []
    categories: list[dict[str, Any]] = []
    meta_map: dict[str, str] = {}

    section = "periods"
    skip_next_header = False

    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        first = row[0]

        if first == SECTION_CATEGORIES_MARKER:
            section = "categories"
            skip_next_header = True
            continue
        if first == SECTION_CATEGORY_KEYWORDS_MARKER:
            section = "category_keywords"
            skip_next_header = True
            continue
        if first == SECTION_META_MARKER:
            section = "meta"
            skip_next_header = True
            continue
        if first == SECTION_RECURRING_TEMPLATES_MARKER:
            section = "recurring_templates"
            skip_next_header = True
            continue
        if first == SECTION_RECURRING_OCCURRENCES_MARKER:
            section = "recurring_occurrences"
            skip_next_header = True
            continue

        if idx == 0 and first.lower() == "bulan":
            continue
        if skip_next_header:
            skip_next_header = False
            if first.lower() in ("nama kategori", "kunci", "nama"):
                continue

        if section == "periods":
            month = _parse_month_cell(row[0] if len(row) > 0 else "")
            year = _parse_int_cell(row[1] if len(row) > 1 else "", default=0)
            if month is None or not (2000 <= year <= 2100):
                continue
            monthly = _parse_amount_cell(row[2] if len(row) > 2 else "", default=0)
            daily = _parse_amount_cell(row[3] if len(row) > 3 else "", default=0)
            if monthly <= 0 or daily <= 0:
                continue
            max_rew = max(0, _parse_amount_cell(row[4] if len(row) > 4 else "", default=100_000))
            sav_pct = _parse_int_cell(row[5] if len(row) > 5 else "", default=80)
            rew_pct = _parse_int_cell(row[6] if len(row) > 6 else "", default=10)
            buf_pct = _parse_int_cell(row[7] if len(row) > 7 else "", default=10)
            if sav_pct + rew_pct + buf_pct != 100 or min(sav_pct, rew_pct, buf_pct) < 0:
                sav_pct, rew_pct, buf_pct = 80, 10, 10
            status_raw = (row[8] if len(row) > 8 else "Terbuka").lower()
            is_closed = status_raw in ("tertutup", "closed", "tutup", "true", "1")
            roll_pct = _parse_int_cell(row[9] if len(row) > 9 else "", default=100)
            roll_pct = min(100, max(0, roll_pct))
            roll_cap = max(0, _parse_amount_cell(row[10] if len(row) > 10 else "", default=0))
            prot_buf = max(0, _parse_amount_cell(row[11] if len(row) > 11 else "", default=0))
            if prot_buf > monthly:
                prot_buf = 0
            fmode_raw = (row[12] if len(row) > 12 else "manual").strip().lower()
            funding_mode = "accounts" if fmode_raw == "accounts" else "manual"
            eff_start = _parse_date_cell(row[13] if len(row) > 13 else "")
            eff_end = _parse_date_cell(row[14] if len(row) > 14 else "")
            if eff_start is not None and eff_end is not None and eff_end < eff_start:
                eff_end = None
            periods.append(
                {
                    "year": year,
                    "month": month,
                    "monthly_budget": monthly,
                    "default_daily_budget": min(daily, monthly),
                    "maximum_reward": max_rew,
                    "savings_percentage": sav_pct,
                    "reward_percentage": rew_pct,
                    "next_month_buffer_percentage": buf_pct,
                    "period_closed": is_closed,
                    "rollover_release_percentage": roll_pct,
                    "max_daily_rollover_cap": roll_cap if roll_cap > 0 else None,
                    "protected_savings_buffer": prot_buf,
                    "funding_mode": funding_mode,
                    "effective_start_date": eff_start,
                    "effective_end_date": eff_end,
                }
            )
        elif section == "categories":
            name = _clean_text(first)
            if not name:
                continue
            status_raw = (row[1] if len(row) > 1 else "Aktif").lower()
            is_active = status_raw not in ("nonaktif", "tidak aktif", "inactive", "false", "0")
            scope_raw = (row[2] if len(row) > 2 else "").strip().lower()
            budget_scope = "special" if scope_raw in ("khusus", "budget khusus", "special") else "daily"
            categories.append({"name": name, "is_active": is_active, "budget_scope": budget_scope})
        elif section == "meta":
            key = first.lower()
            val = row[1] if len(row) > 1 else ""
            if key:
                meta_map[key] = val

    return periods, categories, meta_map


def _parse_recurring_from_settings(rows: list[list[str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Mengurai blok TRANSAKSI_RUTIN dan STATUS_TRANSAKSI_RUTIN pada tab Pengaturan."""
    templates: list[dict[str, Any]] = []
    occurrences: list[dict[str, Any]] = []
    section = ""
    skip_next_header = False

    for raw_row in rows:
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        first = row[0]
        if first == SECTION_RECURRING_TEMPLATES_MARKER:
            section = "templates"
            skip_next_header = True
            continue
        if first == SECTION_RECURRING_OCCURRENCES_MARKER:
            section = "occurrences"
            skip_next_header = True
            continue
        if first in (SECTION_CATEGORIES_MARKER, SECTION_CATEGORY_KEYWORDS_MARKER, SECTION_META_MARKER):
            section = ""
            continue
        if skip_next_header:
            skip_next_header = False
            if first.lower() == "nama":
                continue

        if section == "templates":
            name = _clean_text(first)
            if not name:
                continue
            tx_type = (row[1] if len(row) > 1 else "pengeluaran").strip().lower()
            if tx_type not in ("pengeluaran", "pemasukan", "pos_terkunci"):
                tx_type = "pengeluaran"
            amount = _parse_amount_cell(row[2] if len(row) > 2 else "0", default=0)
            if amount <= 0:
                continue
            due_day = min(31, max(1, _parse_int_cell(row[6] if len(row) > 6 else "1", default=1)))
            status_raw = (row[9] if len(row) > 9 else "Aktif").lower()
            is_active = status_raw not in ("nonaktif", "tidak aktif", "inactive", "false", "0")
            templates.append(
                {
                    "name": name,
                    "tx_type": tx_type,
                    "amount": amount,
                    "category_name": _clean_text(row[3] if len(row) > 3 else ""),
                    "account_name": _clean_text(row[4] if len(row) > 4 else ""),
                    "locked_pocket_name": _clean_text(row[5] if len(row) > 5 else ""),
                    "due_day": due_day,
                    "income_source": _clean_text(row[7] if len(row) > 7 else "Lainnya") or "Lainnya",
                    "notes": _clean_text(row[8] if len(row) > 8 else ""),
                    "is_active": is_active,
                }
            )
        elif section == "occurrences":
            name = _clean_text(first)
            year = _parse_int_cell(row[1] if len(row) > 1 else "0", default=0)
            month = _parse_int_cell(row[2] if len(row) > 2 else "0", default=0)
            status = (row[3] if len(row) > 3 else "recorded").strip().lower()
            if not name or not (2000 <= year <= 2100) or not (1 <= month <= 12):
                continue
            if status not in ("recorded", "skipped"):
                status = "recorded"
            occurrences.append(
                {
                    "template_name": name,
                    "year": year,
                    "month": month,
                    "status": status,
                    "action_date": _parse_date_cell(row[4] if len(row) > 4 else ""),
                }
            )

    return templates, occurrences


def _parse_category_keywords_from_settings(rows: list[list[str]]) -> list[dict[str, str]]:
    """Mengurai blok KAMUS_KEYWORD pada tab Pengaturan."""
    keywords: list[dict[str, str]] = []
    in_section = False
    skip_next_header = False

    for raw_row in rows:
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        first = row[0]
        if first == SECTION_CATEGORY_KEYWORDS_MARKER:
            in_section = True
            skip_next_header = True
            continue
        if first in (
            SECTION_CATEGORIES_MARKER,
            SECTION_META_MARKER,
            SECTION_RECURRING_TEMPLATES_MARKER,
            SECTION_RECURRING_OCCURRENCES_MARKER,
        ):
            in_section = False
            continue
        if not in_section:
            continue
        if skip_next_header:
            skip_next_header = False
            if first.lower() == "keyword":
                continue
        kw_text = _clean_text(first).lower()
        cat_name = _clean_text(row[1] if len(row) > 1 else "")
        if kw_text and cat_name:
            keywords.append({"keyword": kw_text, "category_name": cat_name})

    return keywords


def _parse_budget_alloc_sheet(
    rows: list[list[str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Mengurai tab Alokasi_Budget menjadi (category_allocations, funding_sources, daily_overrides)."""
    allocs: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    overrides: list[dict[str, Any]] = []
    section = "allocs"
    skip_next = False

    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        first = row[0]
        if first == SECTION_FUNDING_MARKER:
            section = "sources"
            skip_next = True
            continue
        if first == SECTION_DAILY_OVERRIDES_MARKER:
            section = "overrides"
            skip_next = True
            continue
        if idx == 0 and first.lower() == "bulan":
            continue
        if skip_next:
            skip_next = False
            if first.lower() == "bulan":
                continue

        month = _parse_month_cell(row[0] if len(row) > 0 else "")
        year = _parse_int_cell(row[1] if len(row) > 1 else "", default=0)
        if month is None or not (2000 <= year <= 2100):
            continue

        if section == "overrides":
            tdate = _parse_date_cell(row[2] if len(row) > 2 else "")
            if tdate is None:
                continue
            cust_amt = max(0, _parse_amount_cell(row[3] if len(row) > 3 else "0", default=0))
            note = _clean_text(row[4] if len(row) > 4 else "")
            overrides.append(
                {
                    "year": year,
                    "month": month,
                    "target_date": tdate,
                    "custom_amount": cust_amt,
                    "notes": note,
                }
            )
            continue

        label = _clean_text(row[2] if len(row) > 2 else "")
        pct = min(100, max(0, _parse_int_cell(row[3] if len(row) > 3 else "0", default=0)))
        amt = max(0, _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0))
        if not label or (pct == 0 and amt == 0):
            continue
        if section == "allocs":
            allocs.append({"year": year, "month": month, "category": label, "percentage": pct, "allocated_amount": amt})
        else:
            sources.append({"year": year, "month": month, "account": label, "percentage": pct, "drawn_amount": amt})

    return allocs, sources, overrides


def _parse_locked_pockets_sheet(rows: list[list[str]]) -> list[dict[str, Any]]:
    """Mengurai tab Pos_Terkunci menjadi daftar amplop alokasi non-operasional."""
    pockets: list[dict[str, Any]] = []
    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        if idx == 0 and row[0].lower() in ("nama pos", "name", "nama"):
            continue
        name = _clean_text(row[0] if len(row) > 0 else "")
        if not name:
            continue
        type_raw = (row[1] if len(row) > 1 else "").lower()
        if "kewajiban" in type_raw or "routine" in type_raw:
            ptype = "routine_obligation"
        elif "lain" in type_raw or "other" in type_raw:
            ptype = "other"
        else:
            ptype = "savings_buffer"
        alloc_amt = max(0, _parse_amount_cell(row[2] if len(row) > 2 else "0", default=0))
        acc_name = _clean_text(row[3] if len(row) > 3 else "")
        status_raw = (row[4] if len(row) > 4 else "Aktif").lower()
        is_active = status_raw not in ("nonaktif", "tidak aktif", "inactive", "false", "0")
        notes = _clean_text(row[5] if len(row) > 5 else "")
        pockets.append(
            {
                "name": name,
                "pocket_type": ptype,
                "allocated_amount": alloc_amt,
                "account_name": acc_name,
                "is_active": is_active,
                "notes": notes,
            }
        )
    return pockets


def _parse_reimbursements_sheet(rows: list[list[str]]) -> list[dict[str, Any]]:
    """Mengurai tab Utang_Piutang (dan fallback Talangan_Split) menjadi daftar catatan utang/piutang."""
    entries: list[dict[str, Any]] = []
    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        if row[0] == SECTION_PERSON_PROFILES_MARKER:
            break
        if idx == 0 and row[0].lower() in ("tanggal", "date"):
            continue
        dt = _parse_date_cell(row[0] if len(row) > 0 else "")
        if dt is None:
            continue
        dir_raw = (row[1] if len(row) > 1 else "").lower()
        direction = (
            "payable"
            if ("ditalangin" in dir_raw or "utang" in dir_raw or "pinjaman" in dir_raw or dir_raw == "payable")
            else "receivable"
        )
        counterparty = _clean_text(row[2] if len(row) > 2 else "") or "Teman"
        description = _clean_text(row[3] if len(row) > 3 else "")
        category = _clean_text(row[4] if len(row) > 4 else "") or "Lainnya"
        total_amount = max(0, _parse_amount_cell(row[5] if len(row) > 5 else "0", default=0))
        personal_share = max(0, _parse_amount_cell(row[6] if len(row) > 6 else "0", default=0))
        reimb_amt = max(0, _parse_amount_cell(row[7] if len(row) > 7 else "0", default=0))
        split_count = max(1, _parse_int_cell(row[8] if len(row) > 8 else "1", default=1))
        account_name = _clean_text(row[9] if len(row) > 9 else "")
        status_raw = (row[10] if len(row) > 10 else "Belum Lunas").lower()
        if status_raw in ("lunas", "settled", "selesai", "true", "1"):
            status = "settled"
        elif status_raw in ("sebagian", "partial"):
            status = "partial"
        else:
            status = "open"
        settle_acc = _clean_text(row[11] if len(row) > 11 else "")
        settle_dt = _parse_date_cell(row[12] if len(row) > 12 else "")
        paid_amount = max(0, _parse_amount_cell(row[13] if len(row) > 13 else "0", default=0))
        due_date = _parse_date_cell(row[14] if len(row) > 14 else "")
        debt_category = _clean_text(row[15] if len(row) > 15 else "")
        split_bill_id = _parse_int_cell(row[16] if len(row) > 16 else "", default=0) or None
        payments: list[dict[str, Any]] = []
        if len(row) > 17 and row[17]:
            try:
                raw_payments = json.loads(row[17])
                if isinstance(raw_payments, list):
                    payments = [p for p in raw_payments if isinstance(p, dict)]
            except Exception:
                payments = []

        if total_amount <= 0 or reimb_amt <= 0:
            continue
        entries.append(
            {
                "date": dt,
                "direction": direction,
                "counterparty": counterparty,
                "description": description,
                "category": category,
                "total_amount": total_amount,
                "personal_share": personal_share,
                "reimbursable_amount": reimb_amt,
                "split_count": split_count,
                "account_name": account_name,
                "status": status,
                "settlement_account_name": settle_acc,
                "settlement_date": settle_dt,
                "paid_amount": paid_amount,
                "due_date": due_date,
                "debt_category": debt_category,
                "split_bill_id": split_bill_id,
                "payments": payments,
            }
        )
    return entries


def _is_offset_label(value: str | None) -> bool:
    return (value or "").strip().lower() == OFFSET_ACCOUNT_LABEL.lower()


def _parse_person_profiles_section(rows: list[list[str]]) -> list[dict[str, Any]]:
    """Mengurai blok PROFIL_ORANG_KONTAK pada tab Utang_Piutang."""
    profiles: list[dict[str, Any]] = []
    in_section = False
    for raw_row in rows:
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        if row[0] == SECTION_PERSON_PROFILES_MARKER:
            in_section = True
            continue
        if not in_section:
            continue
        if row[0].lower() == "id" and len(row) > 1 and row[1].lower() == "nama utama":
            continue
        name = _clean_text(row[1] if len(row) > 1 else "")
        if not name:
            continue
        aliases = [
            _clean_text(a) for a in (row[2] if len(row) > 2 else "").split(",") if _clean_text(a)
        ]
        profiles.append(
            {"canonical_name": name, "aliases": aliases, "notes": _clean_text(row[3] if len(row) > 3 else "")}
        )
    return profiles


def _parse_split_bills_sheet(rows: list[list[str]]) -> list[dict[str, Any]]:
    """Mengurai tab Split_Bill menjadi daftar payload pembuatan Split Bill."""
    entries: list[dict[str, Any]] = []
    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        if idx == 0 and row[0].lower() in ("tanggal", "date"):
            continue
        dt = _parse_date_cell(row[0] if len(row) > 0 else "")
        if dt is None:
            continue
        merchant = _clean_text(row[1] if len(row) > 1 else "") or "Split Bill"
        category = _clean_text(row[2] if len(row) > 2 else "") or "Lainnya"
        payer_type = "other" if (len(row) > 3 and row[3].lower() == "other") else "self"
        payer_name = _clean_text(row[4] if len(row) > 4 else "") or ("Saya" if payer_type == "self" else "Teman")
        account_name = _clean_text(row[5] if len(row) > 5 else "")
        dist_mode = "equal" if (len(row) > 6 and row[6].lower() == "equal") else "proportional"
        tax_amt = max(0, _parse_amount_cell(row[7] if len(row) > 7 else "0", default=0))
        service_amt = max(0, _parse_amount_cell(row[8] if len(row) > 8 else "0", default=0))
        fee_amt = max(0, _parse_amount_cell(row[9] if len(row) > 9 else "0", default=0))
        disc_amt = max(0, _parse_amount_cell(row[10] if len(row) > 10 else "0", default=0))
        try:
            participants = json.loads(row[13]) if len(row) > 13 and row[13] else ["Saya"]
            if not isinstance(participants, list):
                participants = ["Saya"]
        except Exception:
            participants = ["Saya"]
        try:
            items = json.loads(row[14]) if len(row) > 14 and row[14] else []
            if not isinstance(items, list):
                items = []
        except Exception:
            items = []
        if not items:
            continue
        dest_info = _clean_text(row[15] if len(row) > 15 else "")
        notes = _clean_text(row[16] if len(row) > 16 else "")
        old_id = _parse_int_cell(row[17] if len(row) > 17 else "", default=0) or None
        entries.append(
            {
                "old_id": old_id,
                "transaction_date": dt,
                "merchant": merchant,
                "category": category,
                "payer_type": payer_type,
                "payer_name": payer_name,
                "account_name": account_name,
                "distribution_mode": dist_mode,
                "tax_amount": tax_amt,
                "service_amount": service_amt,
                "fee_amount": fee_amt,
                "discount_amount": disc_amt,
                "participants": participants,
                "items": items,
                "destination_account_info": dest_info,
                "notes": notes,
            }
        )
    return entries


def _parse_wealth_sheet_full(rows: list[list[str]]) -> dict[str, list[dict[str, Any]]]:
    """Mengurai tab Kekayaan_NetWorth lengkap dengan kategori custom, riwayat aset, setoran target, dan pembayaran utang."""
    assets: list[dict[str, Any]] = []
    liabilities: list[dict[str, Any]] = []
    snapshots: list[dict[str, Any]] = []
    goals: list[dict[str, Any]] = []
    custom_categories: list[dict[str, Any]] = []
    asset_movements: list[dict[str, Any]] = []
    goal_contributions: list[dict[str, Any]] = []
    liability_payments: list[dict[str, Any]] = []
    section = "assets"
    skip_next = False

    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        first = row[0]
        if first == SECTION_LIABILITIES_MARKER:
            section = "liabilities"
            skip_next = True
            continue
        if first == SECTION_SNAPSHOTS_MARKER:
            section = "snapshots"
            skip_next = True
            continue
        if first == SECTION_GOALS_MARKER:
            section = "goals"
            skip_next = True
            continue
        if first == SECTION_CUSTOM_CATEGORIES_MARKER:
            section = "custom_categories"
            skip_next = True
            continue
        if first == SECTION_ASSET_MOVEMENTS_MARKER:
            section = "asset_movements"
            skip_next = True
            continue
        if first == SECTION_GOAL_CONTRIBUTIONS_MARKER:
            section = "goal_contributions"
            skip_next = True
            continue
        if first == SECTION_LIABILITY_PAYMENTS_MARKER:
            section = "liability_payments"
            skip_next = True
            continue
        if idx == 0 and first.lower() in ("grup aset", "asset_group"):
            continue
        if skip_next:
            skip_next = False
            if first.lower() in ("grup utang", "bulan", "nama target", "tipe", "nama aset", "nama utang"):
                continue

        if section == "assets":
            grp_raw = first.lower()
            if "likuid" in grp_raw or grp_raw == "liquid":
                group = "liquid"
            elif "tetap" in grp_raw or grp_raw == "fixed":
                group = "fixed"
            else:
                group = "investment"
            cat = _clean_text(row[1] if len(row) > 1 else "") or "Lainnya"
            name = _clean_text(row[2] if len(row) > 2 else "")
            if not name:
                continue
            curr_val = max(0, _parse_amount_cell(row[3] if len(row) > 3 else "0", default=0))
            acq_val = max(0, _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0))
            upd_dt = _parse_date_cell(row[5] if len(row) > 5 else "") or get_today_wib()
            notes = _clean_text(row[6] if len(row) > 6 else "")
            assets.append(
                {
                    "asset_group": group,
                    "category": cat,
                    "name": name,
                    "current_value": curr_val,
                    "acquisition_value": acq_val,
                    "updated_date": upd_dt,
                    "notes": notes,
                }
            )
        elif section == "liabilities":
            grp_raw = first.lower()
            group = "long_term" if ("panjang" in grp_raw or grp_raw == "long_term") else "short_term"
            cat = _clean_text(row[1] if len(row) > 1 else "") or "Pinjaman"
            name = _clean_text(row[2] if len(row) > 2 else "")
            if not name:
                continue
            rem_amt = max(0, _parse_amount_cell(row[3] if len(row) > 3 else "0", default=0))
            inst = max(0, _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0))
            due_dt = _parse_date_cell(row[5] if len(row) > 5 else "")
            notes = _clean_text(row[6] if len(row) > 6 else "")
            liabilities.append(
                {
                    "liability_group": group,
                    "category": cat,
                    "name": name,
                    "remaining_amount": rem_amt,
                    "monthly_installment": inst,
                    "due_date": due_dt,
                    "notes": notes,
                }
            )
        elif section == "snapshots":
            month = _parse_month_cell(row[0] if len(row) > 0 else "")
            year = _parse_int_cell(row[1] if len(row) > 1 else "", default=0)
            if month is None or not (2000 <= year <= 2100):
                continue
            snap_dt = _parse_date_cell(row[2] if len(row) > 2 else "") or date(year, month, 1)
            cash_a = _parse_amount_cell(row[3] if len(row) > 3 else "0", default=0)
            inv_a = max(0, _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0))
            fix_a = max(0, _parse_amount_cell(row[5] if len(row) > 5 else "0", default=0))
            st_l = max(0, _parse_amount_cell(row[7] if len(row) > 7 else "0", default=0))
            lt_l = max(0, _parse_amount_cell(row[8] if len(row) > 8 else "0", default=0))
            notes = _clean_text(row[11] if len(row) > 11 else "")
            snapshots.append(
                {
                    "year": year,
                    "month": month,
                    "snapshot_date": snap_dt,
                    "cash_assets": cash_a,
                    "investment_assets": inv_a,
                    "fixed_assets": fix_a,
                    "short_term_liabilities": st_l,
                    "long_term_liabilities": lt_l,
                    "notes": notes,
                }
            )
        elif section == "goals":
            name = _clean_text(first)
            if not name:
                continue
            cat = _clean_text(row[1] if len(row) > 1 else "") or "Tabungan Khusus"
            target_amt = max(0, _parse_amount_cell(row[2] if len(row) > 2 else "0", default=0))
            if target_amt <= 0:
                continue
            curr_amt = max(0, _parse_amount_cell(row[3] if len(row) > 3 else "0", default=0))
            monthly_contrib = max(0, _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0))
            target_dt = _parse_date_cell(row[5] if len(row) > 5 else "")
            notes = _clean_text(row[6] if len(row) > 6 else "")
            linked_account_name = _clean_text(row[7] if len(row) > 7 else "")
            linked_pocket_name = _clean_text(row[8] if len(row) > 8 else "")
            linked_asset_name = _clean_text(row[9] if len(row) > 9 else "")
            goals.append(
                {
                    "name": name,
                    "category": cat,
                    "target_amount": target_amt,
                    "current_amount": curr_amt,
                    "monthly_contribution": monthly_contrib,
                    "target_date": target_dt,
                    "notes": notes,
                    "linked_account_name": linked_account_name,
                    "linked_pocket_name": linked_pocket_name,
                    "linked_asset_name": linked_asset_name,
                }
            )
        elif section == "custom_categories":
            raw_type = first.lower()
            if "aset" in raw_type or raw_type == "asset":
                etype = "asset"
            elif "utang" in raw_type or raw_type == "liability":
                etype = "liability"
            else:
                etype = "goal"
            cname = _clean_text(row[1] if len(row) > 1 else "")
            parent = _clean_text(row[2] if len(row) > 2 else "")
            if cname:
                custom_categories.append(
                    {"entity_type": etype, "name": cname, "parent_group": parent}
                )
        elif section == "asset_movements":
            aname = _clean_text(first)
            mtype = _clean_text(row[1] if len(row) > 1 else "").lower() or "revalue"
            amt = max(0, _parse_amount_cell(row[2] if len(row) > 2 else "0", default=0))
            prev_v = max(0, _parse_amount_cell(row[3] if len(row) > 3 else "0", default=0))
            new_v = max(0, _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0))
            delta_v = _parse_amount_cell(row[5] if len(row) > 5 else "0", default=0)
            acc_name = _clean_text(row[6] if len(row) > 6 else "")
            mv_dt = _parse_date_cell(row[7] if len(row) > 7 else "") or get_today_wib()
            notes = _clean_text(row[8] if len(row) > 8 else "")
            if aname:
                asset_movements.append(
                    {
                        "asset_name": aname,
                        "movement_type": mtype,
                        "amount": amt,
                        "previous_value": prev_v,
                        "new_value": new_v,
                        "delta_value": delta_v,
                        "account_name": acc_name,
                        "movement_date": mv_dt,
                        "notes": notes,
                    }
                )
        elif section == "goal_contributions":
            gname = _clean_text(first)
            amt = max(0, _parse_amount_cell(row[1] if len(row) > 1 else "0", default=0))
            acc_name = _clean_text(row[2] if len(row) > 2 else "")
            c_dt = _parse_date_cell(row[3] if len(row) > 3 else "") or get_today_wib()
            notes = _clean_text(row[4] if len(row) > 4 else "")
            if gname and amt > 0:
                goal_contributions.append(
                    {
                        "goal_name": gname,
                        "amount": amt,
                        "account_name": acc_name,
                        "contribution_date": c_dt,
                        "notes": notes,
                    }
                )
        elif section == "liability_payments":
            lname = _clean_text(first)
            amt = max(0, _parse_amount_cell(row[1] if len(row) > 1 else "0", default=0))
            acc_name = _clean_text(row[2] if len(row) > 2 else "")
            p_dt = _parse_date_cell(row[3] if len(row) > 3 else "") or get_today_wib()
            notes = _clean_text(row[4] if len(row) > 4 else "")
            if lname and amt > 0:
                liability_payments.append(
                    {
                        "liability_name": lname,
                        "amount": amt,
                        "account_name": acc_name,
                        "payment_date": p_dt,
                        "notes": notes,
                    }
                )

    return {
        "assets": assets,
        "liabilities": liabilities,
        "snapshots": snapshots,
        "goals": goals,
        "custom_categories": custom_categories,
        "asset_movements": asset_movements,
        "goal_contributions": goal_contributions,
        "liability_payments": liability_payments,
    }


def _parse_wealth_sheet(
    rows: list[list[str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Mengurai tab Kekayaan_NetWorth menjadi (assets, liabilities, snapshots, goals)."""
    parsed = _parse_wealth_sheet_full(rows)
    return (
        parsed["assets"],
        parsed["liabilities"],
        parsed["snapshots"],
        parsed["goals"],
    )


def _parse_accounts_sheet(rows: list[list[str]]) -> list[dict[str, Any]]:
    accounts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        first = row[0]
        if first in (
            SECTION_ACCOUNT_RULES_MARKER,
            SECTION_RECONCILIATIONS_MARKER,
            SECTION_AUTOMATION_LOGS_MARKER,
        ):
            break
        if idx == 0 and first.lower() in ("nama akun", "name", "akun"):
            continue
        name = _clean_text(first)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        acc_type = _normalize_account_type(row[1] if len(row) > 1 else "bank")
        init_bal = max(0, _parse_amount_cell(row[2] if len(row) > 2 else "0", default=0))
        status_raw = (row[4] if len(row) > 4 else "Aktif").lower()
        is_active = status_raw not in ("nonaktif", "tidak aktif", "inactive", "false", "0")
        accounts.append(
            {
                "name": name,
                "account_type": acc_type,
                "initial_balance": init_bal,
                "is_active": is_active,
            }
        )
    return accounts


def _parse_account_sections(
    rows: list[list[str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Mengurai sub-tabel aturan, riwayat Cocokkan Saldo, & log otomatisasi pada tab Dompet_Akun."""
    rules: list[dict[str, Any]] = []
    recons: list[dict[str, Any]] = []
    logs: list[dict[str, Any]] = []
    has_recon_section = False

    section = ""
    skip_next_header = False
    for raw_row in rows:
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        first = row[0]
        if first == SECTION_ACCOUNT_RULES_MARKER:
            section = "rules"
            skip_next_header = True
            continue
        if first == SECTION_RECONCILIATIONS_MARKER:
            section = "recons"
            has_recon_section = True
            skip_next_header = True
            continue
        if first == SECTION_AUTOMATION_LOGS_MARKER:
            section = "logs"
            skip_next_header = True
            continue
        if skip_next_header:
            skip_next_header = False
            if first.lower() == "akun":
                continue

        if section == "rules":
            acc_name = _clean_text(first)
            if not acc_name:
                continue
            try:
                rate_pa = float(str(row[2] if len(row) > 2 else "0").replace(",", ".") or 0)
            except ValueError:
                rate_pa = 0.0
            try:
                tax_rate = float(str(row[9] if len(row) > 9 else "0").replace(",", ".") or 0)
            except ValueError:
                tax_rate = 0.0
            rules.append(
                {
                    "account_name": acc_name,
                    "interest_enabled": _parse_bool_cell(row[1] if len(row) > 1 else "Tidak"),
                    "interest_rate_pa": max(0.0, rate_pa),
                    "interest_frequency": (row[3] if len(row) > 3 else "daily").strip().lower() or "daily",
                    "interest_day": min(31, max(1, _parse_int_cell(row[4] if len(row) > 4 else "1", default=1))),
                    "interest_day_count": min(366, max(360, _parse_int_cell(row[5] if len(row) > 5 else "365", default=365))),
                    "interest_rounding": (row[6] if len(row) > 6 else "floor_rupiah").strip().lower() or "floor_rupiah",
                    "interest_start_date": _parse_date_cell(row[7] if len(row) > 7 else ""),
                    "interest_tax_mode": (row[8] if len(row) > 8 else "auto_id_7_5m").strip().lower() or "auto_id_7_5m",
                    "interest_tax_rate": max(0.0, tax_rate),
                    "admin_fee_enabled": _parse_bool_cell(row[10] if len(row) > 10 else "Tidak"),
                    "monthly_admin_fee": max(0, _parse_amount_cell(row[11] if len(row) > 11 else "0", default=0)),
                    "admin_fee_day": min(31, max(1, _parse_int_cell(row[12] if len(row) > 12 else "1", default=1))),
                    "admin_fee_affects_budget": _parse_bool_cell(row[13] if len(row) > 13 else "Tidak"),
                }
            )
        elif section == "recons":
            acc_name = _clean_text(first)
            dt = _parse_date_cell(row[1] if len(row) > 1 else "")
            if not acc_name or dt is None:
                continue
            sys_bal = _parse_amount_cell(row[2] if len(row) > 2 else "0", default=0)
            act_bal = _parse_amount_cell(row[3] if len(row) > 3 else "0", default=0)
            disc = _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0)
            notes = _clean_text(row[5] if len(row) > 5 else "")
            recons.append(
                {
                    "account_name": acc_name,
                    "reconciliation_date": dt,
                    "system_balance": sys_bal,
                    "actual_balance": act_bal,
                    "discrepancy_amount": disc,
                    "notes": notes,
                }
            )
        elif section == "logs":
            acc_name = _clean_text(first)
            rule_type = (row[1] if len(row) > 1 else "interest").strip().lower()
            dt = _parse_date_cell(row[2] if len(row) > 2 else "")
            status = (row[3] if len(row) > 3 else "applied").strip().lower()
            if not acc_name or dt is None or rule_type not in ("interest", "admin_fee"):
                continue
            if status not in ("applied", "skipped"):
                status = "applied"
            logs.append(
                {
                    "account_name": acc_name,
                    "rule_type": rule_type,
                    "effective_date": dt,
                    "status": status,
                    "base_balance": _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0),
                    "gross_amount": _parse_amount_cell(row[5] if len(row) > 5 else "0", default=0),
                    "tax_amount": _parse_amount_cell(row[6] if len(row) > 6 else "0", default=0),
                    "net_amount": _parse_amount_cell(row[7] if len(row) > 7 else "0", default=0),
                    "affects_budget": _parse_bool_cell(row[8] if len(row) > 8 else "Tidak"),
                    "notes": _clean_text(row[9] if len(row) > 9 else ""),
                }
            )

    return rules, recons, logs, has_recon_section


def _parse_transactions_sheet(rows: list[list[str]]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for idx, raw_row in enumerate(rows):
        row = [c.strip() for c in raw_row]
        if not any(row):
            continue
        if idx == 0 and row[0].lower() in ("tanggal", "date"):
            continue
        dt = _parse_date_cell(row[0] if len(row) > 0 else "")
        if dt is None:
            continue
        kind = _normalize_tx_kind(row[1] if len(row) > 1 else "Pengeluaran")
        category = _clean_text(row[2] if len(row) > 2 else "")
        description = _clean_text(row[3] if len(row) > 3 else "")
        amount = _parse_amount_cell(row[4] if len(row) > 4 else "0", default=0)
        primary_acc = _clean_text(row[5] if len(row) > 5 else "")
        target_acc = _clean_text(row[6] if len(row) > 6 else "")
        fee_amount = max(0, _parse_amount_cell(row[7] if len(row) > 7 else "0", default=0))
        is_reward = _parse_bool_cell(row[8] if len(row) > 8 else "Tidak")
        locked_pocket_name = _clean_text(row[9] if len(row) > 9 else "")

        if kind != "reconciliation" and amount <= 0:
            continue

        entries.append(
            {
                "date": dt,
                "kind": kind,
                "category": category,
                "description": description,
                "amount": amount,
                "primary_account": primary_acc,
                "target_account": target_acc,
                "fee_amount": fee_amount,
                "is_reward": is_reward,
                "locked_pocket_name": locked_pocket_name,
            }
        )

    order_map = {"income": 0, "expense": 1, "transfer": 2, "reconciliation": 3}
    entries.sort(key=lambda e: (e["date"], order_map.get(e["kind"], 9)))
    return entries


def _is_spreadsheet_uninitialized(spreadsheet: Any) -> bool:
    """True apabila spreadsheet belum memiliki satu pun dari tab dua arah atau semuanya kosong."""
    for tab in tuple(EDITABLE_TABS) + (LEGACY_TAB_REIMBURSEMENTS,):
        rows = _read_worksheet_rows(spreadsheet, tab)
        if any(cell.strip() for row in rows for cell in row):
            return False
    return True


def _cleanup_sqlite_backup(backup_path: Path | None) -> None:
    """Menghapus file snapshot cadangan sementara beserta file WAL/SHM pendampingnya."""
    if backup_path is None:
        return
    for candidate in (backup_path, Path(f"{backup_path}-wal"), Path(f"{backup_path}-shm")):
        try:
            candidate.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Gagal menghapus file cadangan sementara %s: %s", candidate.name, exc)


def _create_sqlite_backup(src_db_path: Path) -> Path:
    """Membuat snapshot SQLite sementara yang aman terhadap mode WAL menggunakan sqlite3.Connection.backup()."""
    src_db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = tempfile.NamedTemporaryFile(
        prefix=f".{src_db_path.name}.pull_backup_",
        suffix=".sqlite",
        dir=str(src_db_path.parent),
        delete=False,
    )
    backup_path = Path(tmp_file.name)
    tmp_file.close()
    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(src_db_path), timeout=30.0)
        dst_conn = sqlite3.connect(str(backup_path), timeout=30.0)
        src_conn.backup(dst_conn)
        return backup_path
    except Exception:
        if dst_conn is not None:
            dst_conn.close()
            dst_conn = None
        if src_conn is not None:
            src_conn.close()
            src_conn = None
        _cleanup_sqlite_backup(backup_path)
        raise
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()


def _restore_sqlite_backup(backup_path: Path, target_db_path: Path) -> None:
    """Mengembalikan isi database SQLite lokal secara utuh dari snapshot cadangan sementara."""
    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(backup_path), timeout=30.0)
        dst_conn = sqlite3.connect(str(target_db_path), timeout=30.0)
        src_conn.backup(dst_conn)
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()


def _clear_sqlite_operational_tables(db_path: Path) -> None:
    cm = SQLiteConnectionManager(db_path)
    with cm.connection() as conn:
        for tbl in (
            "wealth_liability_payments",
            "financial_goal_contributions",
            "wealth_asset_movements",
            "wealth_custom_categories",
            "financial_goals",
            "net_worth_snapshots",
            "wealth_liabilities",
            "wealth_assets",
            "recurring_occurrences",
            "recurring_transactions",
            "account_automation_logs",
            "person_profiles",
            "reimbursement_payments",
            "reimbursements",
            "split_bill_items",
            "category_keywords",
        ):
            conn.execute(f"DELETE FROM {tbl};")
        conn.execute("UPDATE split_bills SET linked_transaction_id = NULL;")
        conn.execute("UPDATE transactions SET split_bill_id = NULL;")
        conn.execute("DELETE FROM transactions;")
        conn.execute("DELETE FROM split_bills;")
        conn.execute("DELETE FROM budget_funding_sources;")
        conn.execute("DELETE FROM budget_allocations;")
        conn.execute("DELETE FROM daily_budget_overrides;")
        conn.execute("DELETE FROM balance_reconciliations;")
        conn.execute("DELETE FROM account_transfers;")
        conn.execute("DELETE FROM income_entries;")
        conn.execute("DELETE FROM locked_pockets;")
        conn.execute("DELETE FROM accounts;")
        conn.execute("DELETE FROM budget_periods;")
        conn.execute(
            "DELETE FROM application_settings WHERE key LIKE 'checkup_%' OR key LIKE 'wealth_%' OR key = 'gemini_model_override';"
        )


def _clear_postgres_operational_tables() -> None:
    url = get_database_url()
    if not url:
        return
    from repositories.postgres_repositories import PostgresConnectionManager

    cm = PostgresConnectionManager(url)
    with cm.cursor() as cur:
        for tbl in (
            "public.wealth_liability_payments",
            "public.financial_goal_contributions",
            "public.wealth_asset_movements",
            "public.wealth_custom_categories",
            "public.financial_goals",
            "public.net_worth_snapshots",
            "public.wealth_liabilities",
            "public.wealth_assets",
            "public.recurring_occurrences",
            "public.recurring_transactions",
            "public.account_automation_logs",
            "public.person_profiles",
            "public.reimbursement_payments",
            "public.reimbursements",
            "public.split_bill_items",
            "public.category_keywords",
        ):
            cur.execute(f"DELETE FROM {tbl};")
        cur.execute("UPDATE public.split_bills SET linked_transaction_id = NULL;")
        cur.execute("UPDATE public.transactions SET split_bill_id = NULL;")
        cur.execute("DELETE FROM public.transactions;")
        cur.execute("DELETE FROM public.split_bills;")
        cur.execute("DELETE FROM public.budget_funding_sources;")
        cur.execute("DELETE FROM public.budget_allocations;")
        cur.execute("DELETE FROM public.daily_budget_overrides;")
        cur.execute("DELETE FROM public.balance_reconciliations;")
        cur.execute("DELETE FROM public.account_transfers;")
        cur.execute("DELETE FROM public.income_entries;")
        cur.execute("DELETE FROM public.locked_pockets;")
        cur.execute("DELETE FROM public.accounts;")
        cur.execute("DELETE FROM public.budget_periods;")
        cur.execute(
            "DELETE FROM public.application_settings WHERE key LIKE 'checkup_%' OR key LIKE 'wealth_%' OR key = 'gemini_model_override';"
        )



def _update_runtime_state(
    *,
    direction: str,
    status: str,
    message: str,
    error: str | None = None,
    counts: dict[str, int] | None = None,
    updated_tabs: list[str] | None = None,
) -> None:
    _RUNTIME_STATE["last_sync_at"] = _utc_now_iso()
    _RUNTIME_STATE["last_sync_direction"] = direction
    _RUNTIME_STATE["last_sync_status"] = status
    _RUNTIME_STATE["last_sync_message"] = _clean_text(message)
    _RUNTIME_STATE["last_error"] = _clean_text(error) if error else None
    if counts is not None:
        _RUNTIME_STATE["counts"] = counts
    if updated_tabs is not None:
        _RUNTIME_STATE["last_updated_tabs"] = list(updated_tabs)


def push_to_sheets(
    service: BudgetControlService | None = None,
    *,
    as_of_date: date | None = None,
    spreadsheet: Any | None = None,
    reason: str = "web_update",
    tabs: tuple[str, ...] | list[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Menyalin state terbaru dari Web ke Google Sheets secara batch untuk tab yang relevan saja."""
    if _is_production_blocked_sync_reason(reason):
        logger.warning("Push Google Sheets untuk aksi '%s' ditolak pada mode produksi.", reason)
        return {
            "synced": False,
            "blocked": True,
            "direction": "web_to_sheets",
            "message": "Sinkronisasi aksi reset/demo ke Google Sheets dinonaktifkan pada mode produksi.",
        }

    config = get_google_sheets_config()
    if spreadsheet is None and not config.is_configured:
        return {
            "synced": False,
            "mode": "sqlite_fallback",
            "message": "Google Sheets belum dipasang. Data tetap tersimpan di SQLite lokal.",
        }

    if tabs is not None:
        req_set = set(tabs)
        target_tabs = [t for t in ALL_TABS if t in req_set]
        if not target_tabs:
            target_tabs = list(ALL_TABS)
    else:
        target_tabs = list(resolve_tabs_for_reason(reason))

    with SHEETS_SYNC_LOCK:
        try:
            with SQLITE_WRITE_LOCK:
                svc = service or BudgetControlService.from_env()
                payloads = _build_sheet_payloads(svc, as_of_date=as_of_date, tabs=target_tabs)
                counts = dict(_RUNTIME_STATE.get("counts") or {})
                if TAB_SETTINGS in payloads:
                    counts["periods"] = max(0, len(svc.list_budget_periods()))
                if TAB_ACCOUNTS in payloads:
                    counts["accounts"] = max(0, len(payloads[TAB_ACCOUNTS]) - 1)
                if TAB_TRANSACTIONS in payloads:
                    counts["transactions"] = max(0, len(payloads[TAB_TRANSACTIONS]) - 1)

            wb = spreadsheet or _open_spreadsheet(config)
            write_mode = _write_tabs_batch(wb, payloads, target_tabs)

            msg = f"Data berhasil dikirim ke Google Sheets ({reason})."
            _update_runtime_state(
                direction="web_to_sheets",
                status="ok",
                message=msg,
                counts=counts,
                updated_tabs=target_tabs,
            )
            return {
                "synced": True,
                "direction": "web_to_sheets",
                "updated_tabs": target_tabs,
                "write_mode": write_mode,
                "counts": counts,
                "synced_at": _RUNTIME_STATE["last_sync_at"],
                "message": msg,
            }
        except Exception as exc:
            logger.exception("Gagal mengirim data ke Google Sheets (reason=%s, tabs=%s).", reason, target_tabs)
            err_msg = f"Gagal mengirim data ke Google Sheets: {exc}"
            _update_runtime_state(
                direction="web_to_sheets",
                status="error",
                message="Perubahan tersimpan lokal, tetapi sinkronisasi ke Google Sheets tertunda.",
                error=err_msg,
            )
            return {
                "synced": False,
                "direction": "web_to_sheets",
                "error": err_msg,
                "message": _RUNTIME_STATE["last_sync_message"],
            }


def pull_from_sheets(
    service: BudgetControlService | None = None,
    *,
    db_path: str | Path | None = None,
    as_of_date: date | None = None,
    spreadsheet: Any | None = None,
    refresh_derived_tabs: bool = True,
) -> dict[str, Any]:
    """Membaca data terbaru dari seluruh tab Google Sheets dua arah ke Web."""
    config = get_google_sheets_config()
    if spreadsheet is None and not config.is_configured:
        return {
            "synced": False,
            "mode": "sqlite_fallback",
            "message": "Google Sheets belum dipasang. Aplikasi berjalan memakai SQLite lokal.",
        }

    # Batalkan antrean tulis lama yang tertunda agar tidak menimpa data yang baru ditarik dari Sheets.
    cancel_pending_sheets_sync()

    with SHEETS_SYNC_LOCK:
        try:
            wb = spreadsheet or _open_spreadsheet(config)
            resolved_db = (
                get_database_path(db_path)
                if get_database_backend() == "sqlite" or db_path is not None
                else None
            )
            if resolved_db is not None:
                with SQLITE_WRITE_LOCK:
                    initialize_database(resolved_db, seed_defaults=True)

            svc = service or (
                BudgetControlService.from_sqlite(resolved_db)
                if resolved_db is not None
                else BudgetControlService.from_env()
            )

            # Spreadsheet baru masih kosong total -> buat 10 tab & push data lokal
            if _is_spreadsheet_uninitialized(wb):
                _ensure_five_tabs_exist(wb)
                push_res = push_to_sheets(
                    svc,
                    as_of_date=as_of_date,
                    spreadsheet=wb,
                    reason="init_10_tabs",
                    tabs=ALL_TABS,
                )
                return {
                    **push_res,
                    "initialized_blank_sheet": True,
                    "message": "Struktur 10 tab Google Sheets berhasil dibuat otomatis dan disinkronkan.",
                }

            _ensure_five_tabs_exist(wb)
            raw_settings = _read_worksheet_rows(wb, TAB_SETTINGS)
            raw_accounts = _read_worksheet_rows(wb, TAB_ACCOUNTS)
            raw_txs = _read_worksheet_rows(wb, TAB_TRANSACTIONS)
            raw_allocs = _read_worksheet_rows(wb, TAB_BUDGET_ALLOC)
            raw_pockets = _read_worksheet_rows(wb, TAB_LOCKED_POCKETS)
            raw_reimbs = _read_worksheet_rows(wb, TAB_REIMBURSEMENTS)
            if len([r for r in raw_reimbs if any(c.strip() for c in r)]) <= 1:
                legacy_reimbs = _read_worksheet_rows(wb, LEGACY_TAB_REIMBURSEMENTS)
                if len([r for r in legacy_reimbs if any(c.strip() for c in r)]) > 1:
                    raw_reimbs = legacy_reimbs
            raw_splits = _read_worksheet_rows(wb, TAB_SPLIT_BILLS)
            raw_wealth = _read_worksheet_rows(wb, TAB_WEALTH)

            parsed_periods, parsed_categories, meta_map = _parse_settings_sheet(raw_settings)
            parsed_accounts = _parse_accounts_sheet(raw_accounts)
            parsed_txs = _parse_transactions_sheet(raw_txs)
            parsed_allocs, parsed_sources, parsed_overrides = _parse_budget_alloc_sheet(raw_allocs)
            parsed_pockets = _parse_locked_pockets_sheet(raw_pockets)
            parsed_reimbs = _parse_reimbursements_sheet(raw_reimbs)
            parsed_profiles = _parse_person_profiles_section(raw_reimbs)
            parsed_splits = _parse_split_bills_sheet(raw_splits)
            parsed_wealth = _parse_wealth_sheet_full(raw_wealth)
            parsed_acc_rules, parsed_recons_sec, parsed_auto_logs, has_recon_section = (
                _parse_account_sections(raw_accounts)
            )
            parsed_rec_templates, parsed_rec_occurrences = _parse_recurring_from_settings(raw_settings)
            parsed_keywords = _parse_category_keywords_from_settings(raw_settings)

            backup_path: Path | None = None
            tables_cleared = False
            derived_tabs = (TAB_SUMMARY, TAB_CALENDAR, TAB_ACCOUNTS)
            derived_payloads: dict[str, list[list[Any]]] | None = None

            with SQLITE_WRITE_LOCK:
                cancel_pending_sheets_sync()
                try:
                    # Buat snapshot cadangan WAL-safe sebelum membersihkan tabel operasional
                    if resolved_db is not None:
                        backup_path = _create_sqlite_backup(resolved_db)
                        tables_cleared = True
                        _clear_sqlite_operational_tables(resolved_db)
                    elif get_database_backend() == "postgres":
                        _clear_postgres_operational_tables()


                    # 1. Sinkronisasi Kategori & Gabung Daftar Hitam
                    local_deleted_cats = svc.get_deleted_categories()
                    sheets_deleted_cats = _parse_deleted_categories_json(meta_map.get("deleted_categories"))
                    deleted_categories: set[str] = local_deleted_cats | sheets_deleted_cats

                    local_dismissed_hints = svc.get_dismissed_data_check_hints()
                    sheets_dismissed_hints = _parse_dismissed_hints_json(
                        meta_map.get("dismissed_data_check_hints")
                    )
                    merged_dismissed_hints = list(
                        dict.fromkeys([*sheets_dismissed_hints, *local_dismissed_hints])
                    )[-200:]

                    existing_cats = {c.name.lower(): c for c in svc.list_categories(active_only=False)}
                    if parsed_categories:
                        parsed_cat_names_lower = {
                            cat_info["name"].strip().lower()
                            for cat_info in parsed_categories
                            if str(cat_info.get("name") or "").strip()
                            and cat_info["name"].strip().lower() not in deleted_categories
                        }
                        for lower_name, local_cat in list(existing_cats.items()):
                            if (
                                (lower_name not in parsed_cat_names_lower or lower_name in deleted_categories)
                                and local_cat.id is not None
                            ):
                                svc.category_repo.delete(int(local_cat.id))
                                existing_cats.pop(lower_name, None)

                        for cat_info in parsed_categories:
                            lower = cat_info["name"].strip().lower()
                            if not lower or lower in deleted_categories:
                                continue
                            scope_val = "special" if cat_info.get("budget_scope") == "special" else "daily"
                            if lower in existing_cats and existing_cats[lower].id is not None:
                                svc.update_category(
                                    int(existing_cats[lower].id),
                                    name=cat_info["name"],
                                    is_active=cat_info["is_active"],
                                    budget_scope=scope_val,
                                )
                            else:
                                created = svc.create_category(cat_info["name"], budget_scope=scope_val)
                                if not cat_info["is_active"] and created.id is not None:
                                    svc.update_category(
                                        int(created.id),
                                        name=created.name,
                                        is_active=False,
                                        budget_scope=scope_val,
                                    )
                        svc.settings_repo.upsert(
                            "categories_seeded",
                            "1",
                            description="Penanda bahwa kategori bawaan sudah pernah diinisialisasi.",
                        )
                    elif not existing_cats:
                        for default_name, _ in DEFAULT_CATEGORIES:
                            if default_name.strip().lower() in deleted_categories:
                                continue
                            svc.create_category(default_name)

                    synced_cats_by_lower: dict[str, int] = {
                        c.name.lower(): int(c.id)
                        for c in svc.list_categories(active_only=False)
                        if c.id is not None
                    }

                    # 1b. Sinkronisasi Kamus Keyword
                    if svc.keyword_repo is not None and parsed_keywords:
                        kw_cat_map = {
                            c.name.lower(): int(c.id)
                            for c in svc.list_categories(active_only=False)
                            if c.id is not None
                        }
                        for kw_info in parsed_keywords:
                            kw_text = kw_info["keyword"].strip().lower()
                            target_cname = kw_info["category_name"].strip()
                            target_lower = target_cname.lower()
                            if not kw_text or not target_cname:
                                continue
                            if target_lower in deleted_categories:
                                continue
                            cid = kw_cat_map.get(target_lower)
                            if cid is None:
                                if parsed_categories:
                                    continue
                                created_kw_cat = svc.create_category(target_cname)
                                assert created_kw_cat.id is not None
                                cid = int(created_kw_cat.id)
                                kw_cat_map[target_lower] = cid
                            svc.keyword_repo.upsert(kw_text, cid)

                    # 2. Sinkronisasi Target Budget (semua dibuat terbuka dulu agar transaksi bulan tutup bisa masuk)
                    closed_periods: list[tuple[int, int]] = []
                    for p_info in parsed_periods:
                        svc.save_budget_period(
                            year=p_info["year"],
                            month=p_info["month"],
                            monthly_budget=p_info["monthly_budget"],
                            default_daily_budget=p_info["default_daily_budget"],
                            savings_percentage=p_info["savings_percentage"],
                            reward_percentage=p_info["reward_percentage"],
                            next_month_buffer_percentage=p_info["next_month_buffer_percentage"],
                            maximum_reward=p_info["maximum_reward"],
                            rollover_release_percentage=p_info["rollover_release_percentage"],
                            max_daily_rollover_cap=p_info["max_daily_rollover_cap"],
                            protected_savings_buffer=p_info["protected_savings_buffer"],
                            funding_mode=p_info.get("funding_mode", "manual"),
                            effective_start_date=p_info.get("effective_start_date"),
                            effective_end_date=p_info.get("effective_end_date"),
                            skip_overlap_check=True,
                        )
                        if p_info["period_closed"]:
                            closed_periods.append((p_info["year"], p_info["month"]))

                    # 3. Sinkronisasi Dompet & Akun (semua aktif dulu agar transaksi historis bisa ditautkan)
                    inactive_account_ids: list[int] = []
                    account_map: dict[str, int] = {}
                    for acc_info in parsed_accounts:
                        created_acc = svc.create_account(
                            name=acc_info["name"],
                            account_type=acc_info["account_type"],
                            initial_balance=acc_info["initial_balance"],
                        )
                        assert created_acc.id is not None
                        account_map[created_acc.name.lower()] = int(created_acc.id)
                        if not acc_info["is_active"]:
                            inactive_account_ids.append(int(created_acc.id))

                    # Helper auto-resolve kategori & akun saat pengguna mengetik nama baru langsung di Sheets
                    cat_map: dict[str, int] = {
                        c.name.lower(): int(c.id)
                        for c in svc.list_categories(active_only=False)
                        if c.id is not None
                    }

                    def _ensure_category_id(name: str) -> int:
                        clean = _clean_text(name) or "Lainnya"
                        key = clean.lower()
                        if key in cat_map:
                            existing = svc.category_repo.get_by_id(cat_map[key])
                            if existing is not None and not existing.is_active:
                                svc.update_category(cat_map[key], name=existing.name, is_active=True)
                            return cat_map[key]
                        created_cat = svc.create_category(clean)
                        assert created_cat.id is not None
                        cat_map[key] = int(created_cat.id)
                        return cat_map[key]

                    def _resolve_optional_category_id(name: str) -> int | None:
                        clean = _clean_text(name)
                        if not clean:
                            return None
                        key = clean.lower()
                        if key in deleted_categories:
                            return None
                        if parsed_categories:
                            return synced_cats_by_lower.get(key)
                        return _ensure_category_id(clean)

                    def _ensure_account_id(name: str, *, required: bool = False) -> int | None:
                        clean = _clean_text(name)
                        if not clean:
                            if required:
                                fallback_name = "Dompet Utama"
                                if fallback_name.lower() not in account_map:
                                    created_a = svc.create_account(
                                        name=fallback_name, account_type="bank", initial_balance=0
                                    )
                                    assert created_a.id is not None
                                    account_map[fallback_name.lower()] = int(created_a.id)
                                return account_map[fallback_name.lower()]
                            return None
                        key = clean.lower()
                        if key in account_map:
                            return account_map[key]
                        created_a = svc.create_account(name=clean, account_type="bank", initial_balance=0)
                        assert created_a.id is not None
                        account_map[key] = int(created_a.id)
                        return account_map[key]

                    # 3b. Sinkronisasi Pos Terkunci (sebelum Transaksi agar pengeluaran Pos Terkunci bisa ditautkan)
                    skipped_rows: list[str] = []
                    pockets_imported = 0
                    pocket_map: dict[str, int] = {}
                    inactive_pocket_payloads: list[tuple[int, dict[str, Any], int | None]] = []
                    if svc.locked_pocket_repo is not None:
                        for p_info in parsed_pockets:
                            try:
                                ref_acc_id = _ensure_account_id(p_info["account_name"], required=False)
                                created_p = svc.create_locked_pocket(
                                    name=p_info["name"],
                                    pocket_type=p_info["pocket_type"],
                                    allocated_amount=p_info["allocated_amount"],
                                    account_id=ref_acc_id,
                                    notes=p_info["notes"],
                                    is_active=True,
                                )
                                assert created_p.id is not None
                                pocket_map[created_p.name.lower()] = int(created_p.id)
                                pockets_imported += 1
                                if not p_info["is_active"]:
                                    inactive_pocket_payloads.append((int(created_p.id), p_info, ref_acc_id))
                            except Exception as row_exc:
                                skipped_rows.append(f"Pos {p_info['name']}: {row_exc}")

                    def _ensure_pocket_id(name: str) -> int | None:
                        clean = _clean_text(name)
                        if not clean or svc.locked_pocket_repo is None:
                            return None
                        key = clean.lower()
                        if key in pocket_map:
                            return pocket_map[key]
                        created_p = svc.create_locked_pocket(
                            name=clean,
                            pocket_type="savings_buffer",
                            allocated_amount=0,
                            is_active=True,
                        )
                        assert created_p.id is not None
                        pocket_map[key] = int(created_p.id)
                        return pocket_map[key]

                    # 4. Sinkronisasi Transaksi (Pengeluaran, Pemasukan, Transfer; rekonsiliasi ditunda ke akhir)
                    tx_imported = 0
                    deferred_recons: list[dict[str, Any]] = []
                    for entry in parsed_txs:
                        try:
                            kind = entry["kind"]
                            if kind == "income":
                                acc_id = _ensure_account_id(entry["primary_account"], required=True)
                                assert acc_id is not None
                                svc.record_income(
                                    account_id=acc_id,
                                    entry_date=entry["date"],
                                    amount=entry["amount"],
                                    source=entry["category"] or "Lainnya",
                                    notes=entry["description"],
                                )
                                tx_imported += 1
                            elif kind == "transfer":
                                from_id = _ensure_account_id(entry["primary_account"], required=True)
                                to_id = _ensure_account_id(entry["target_account"], required=True)
                                if from_id is None or to_id is None or from_id == to_id:
                                    skipped_rows.append(
                                        f"Transfer {entry['date'].isoformat()} dilewati (akun asal/tujuan sama)."
                                    )
                                    continue
                                svc.record_transfer(
                                    from_account_id=from_id,
                                    to_account_id=to_id,
                                    transfer_date=entry["date"],
                                    amount=entry["amount"],
                                    fee_amount=entry["fee_amount"],
                                    notes=entry["description"],
                                )
                                tx_imported += 1
                            elif kind == "reconciliation":
                                acc_id = _ensure_account_id(entry["primary_account"], required=False)
                                if acc_id is None:
                                    continue
                                deferred_recons.append(
                                    {
                                        "account_id": acc_id,
                                        "actual_balance": entry["amount"],
                                        "reconciliation_date": entry["date"],
                                        "notes": entry["description"],
                                    }
                                )
                            else:
                                raw_cat_name = _clean_text(entry["category"])
                                raw_cat_lower = raw_cat_name.lower()
                                if (
                                    (raw_cat_lower and raw_cat_lower in deleted_categories and raw_cat_lower not in synced_cats_by_lower)
                                    or (not raw_cat_lower and "lainnya" in deleted_categories and "lainnya" not in synced_cats_by_lower)
                                ):
                                    cat_id = synced_cats_by_lower.get("lainnya") or cat_map.get("lainnya")
                                else:
                                    cat_id = _ensure_category_id(entry["category"])
                                acc_id = _ensure_account_id(entry["primary_account"], required=False)
                                pocket_id = _ensure_pocket_id(entry.get("locked_pocket_name", ""))
                                svc.record_expense(
                                    transaction_date=entry["date"],
                                    amount=entry["amount"],
                                    category_id=cat_id,
                                    description=entry["description"],
                                    is_reward=bool(entry["is_reward"]),
                                    is_complete=True,
                                    require_category=cat_id is not None,
                                    account_id=acc_id,
                                    locked_pocket_id=pocket_id,
                                )
                                tx_imported += 1
                        except Exception as row_exc:
                            skipped_rows.append(f"{entry['date'].isoformat()}: {row_exc}")

                    for pid, p_info, ref_acc_id in inactive_pocket_payloads:
                        svc.update_locked_pocket(
                            pid,
                            name=p_info["name"],
                            pocket_type=p_info["pocket_type"],
                            allocated_amount=p_info["allocated_amount"],
                            account_id=ref_acc_id,
                            notes=p_info["notes"],
                            is_active=False,
                        )

                    # 4b. Sinkronisasi Alokasi Kategori & Sumber Dana Budget Planner
                    if svc.planner_repo is not None:
                        allocs_by_ym: dict[tuple[int, int], list[BudgetAllocation]] = {}
                        for al in parsed_allocs:
                            al_key = _clean_text(al["category"]).lower()
                            if not al_key or al_key in deleted_categories:
                                continue
                            if parsed_categories:
                                cat_id_opt = synced_cats_by_lower.get(al_key)
                                if cat_id_opt is None:
                                    continue
                                cat_id = cat_id_opt
                            else:
                                cat_id = _ensure_category_id(al["category"])
                            allocs_by_ym.setdefault((al["year"], al["month"]), []).append(
                                BudgetAllocation(
                                    id=None,
                                    year=al["year"],
                                    month=al["month"],
                                    category_id=cat_id,
                                    percentage=al["percentage"],
                                    allocated_amount=al["allocated_amount"],
                                )
                            )
                        for (ay, am), items in allocs_by_ym.items():
                            svc.planner_repo.replace_allocations(ay, am, items)

                        sources_by_ym: dict[tuple[int, int], list[BudgetFundingSource]] = {}
                        for src in parsed_sources:
                            acc_id = _ensure_account_id(src["account"], required=False)
                            if acc_id is None:
                                continue
                            sources_by_ym.setdefault((src["year"], src["month"]), []).append(
                                BudgetFundingSource(
                                    id=None,
                                    year=src["year"],
                                    month=src["month"],
                                    account_id=acc_id,
                                    percentage=src["percentage"],
                                    drawn_amount=src["drawn_amount"],
                                )
                            )
                        for (sy, sm), items in sources_by_ym.items():
                            svc.planner_repo.replace_funding_sources(sy, sm, items)

                        overrides_by_ym: dict[tuple[int, int], list[DailyBudgetOverride]] = {}
                        for ov in parsed_overrides:
                            overrides_by_ym.setdefault((ov["year"], ov["month"]), []).append(
                                DailyBudgetOverride(
                                    id=None,
                                    year=ov["year"],
                                    month=ov["month"],
                                    target_date=ov["target_date"],
                                    custom_amount=ov["custom_amount"],
                                    notes=ov["notes"],
                                )
                            )
                        for (oy, om), ov_items in overrides_by_ym.items():
                            svc.planner_repo.upsert_daily_overrides(oy, om, ov_items)

                    # 4c0. Pulihkan profil orang beserta alias sebelum Split Bill dan Utang/Piutang
                    if svc.person_profile_repo is not None:
                        for prof_entry in parsed_profiles:
                            try:
                                svc.create_person_profile(
                                    canonical_name=prof_entry["canonical_name"],
                                    aliases=prof_entry["aliases"],
                                    notes=prof_entry["notes"],
                                )
                            except Exception as row_exc:
                                skipped_rows.append(f"Profil orang {prof_entry['canonical_name']}: {row_exc}")

                    # 4c1. Sinkronisasi Split Bill Ala GoPay (sebelum Utang/Piutang agar ID tertaut)
                    splits_imported = 0
                    split_bill_debts_by_old_id: dict[int, list[Any]] = {}
                    if svc.split_bill_repo is not None:
                        for sb_entry in parsed_splits:
                            try:
                                cat_id = _resolve_optional_category_id(sb_entry["category"])
                                acc_id = (
                                    _ensure_account_id(sb_entry["account_name"], required=True)
                                    if sb_entry["payer_type"] == "self"
                                    else _ensure_account_id(sb_entry["account_name"], required=False)
                                )
                                sb_res = svc.create_split_bill(
                                    transaction_date=sb_entry["transaction_date"],
                                    merchant=sb_entry["merchant"],
                                    items=sb_entry["items"],
                                    participants=sb_entry["participants"],
                                    category_id=cat_id,
                                    payer_type=sb_entry["payer_type"],
                                    payer_name=sb_entry["payer_name"],
                                    account_id=acc_id,
                                    tax_amount=sb_entry["tax_amount"],
                                    service_amount=sb_entry["service_amount"],
                                    fee_amount=sb_entry["fee_amount"],
                                    discount_amount=sb_entry["discount_amount"],
                                    distribution_mode=sb_entry["distribution_mode"],
                                    destination_account_info=sb_entry["destination_account_info"],
                                    notes=sb_entry["notes"],
                                )
                                splits_imported += 1
                                if sb_entry.get("old_id") is not None:
                                    split_bill_debts_by_old_id[int(sb_entry["old_id"])] = list(
                                        sb_res["reimbursements"]
                                    )
                            except Exception as row_exc:
                                skipped_rows.append(
                                    f"Split Bill {sb_entry['transaction_date'].isoformat()}: {row_exc}"
                                )

                    # 4c2. Sinkronisasi Buku Utang & Piutang termasuk cicilan
                    reimb_imported = 0
                    reimb_tab_has_header = any(any(c.strip() for c in r) for r in raw_reimbs)
                    if svc.reimbursement_repo is not None:
                        for r_entry in parsed_reimbs:
                            try:
                                old_sb_id = r_entry.get("split_bill_id")
                                matched_entry = None
                                if old_sb_id is not None and old_sb_id in split_bill_debts_by_old_id:
                                    candidates = split_bill_debts_by_old_id[old_sb_id]
                                    for idx_c, cand in enumerate(candidates):
                                        if (
                                            cand.direction == r_entry["direction"]
                                            and cand.counterparty.strip().lower()
                                            == r_entry["counterparty"].strip().lower()
                                        ):
                                            matched_entry = candidates.pop(idx_c)
                                            break

                                if matched_entry is not None and matched_entry.id is not None:
                                    # Sinkronkan metadata/nominal/akun yang mungkin diedit manual pada tab Utang_Piutang
                                    sync_acc_id = (
                                        _ensure_account_id(r_entry["account_name"], required=False)
                                        if r_entry["account_name"]
                                        else matched_entry.account_id
                                    )
                                    sync_cat_id = (
                                        _resolve_optional_category_id(r_entry["category"])
                                        if r_entry["category"]
                                        else matched_entry.category_id
                                    )
                                    if (
                                        matched_entry.due_date != r_entry.get("due_date")
                                        or matched_entry.description != r_entry["description"]
                                        or matched_entry.debt_category != r_entry.get("debt_category", "")
                                        or to_money_decimal(matched_entry.reimbursable_amount)
                                        != to_money_decimal(r_entry["reimbursable_amount"])
                                        or to_money_decimal(matched_entry.total_amount)
                                        != to_money_decimal(r_entry["total_amount"])
                                        or matched_entry.account_id != sync_acc_id
                                        or matched_entry.category_id != sync_cat_id
                                    ):
                                        matched_entry = svc.update_reimbursement(
                                            int(matched_entry.id),
                                            direction=matched_entry.direction,
                                            transaction_date=r_entry["date"],
                                            counterparty=r_entry["counterparty"],
                                            description=r_entry["description"],
                                            category_id=sync_cat_id,
                                            total_amount=r_entry["total_amount"],
                                            personal_share=r_entry["personal_share"],
                                            reimbursable_amount=r_entry["reimbursable_amount"],
                                            split_count=r_entry["split_count"],
                                            account_id=sync_acc_id,
                                            due_date=r_entry.get("due_date"),
                                            debt_category=r_entry.get("debt_category", ""),
                                            split_bill_id=matched_entry.split_bill_id,
                                        )

                                if matched_entry is None:
                                    cat_id = _resolve_optional_category_id(r_entry["category"])
                                    # Jangan pernah mengarang rekening fiktif "Dompet Utama" jika account_name kosong
                                    acc_id = _ensure_account_id(r_entry["account_name"], required=False)
                                    has_payments = bool(r_entry.get("payments"))
                                    if has_payments:
                                        matched_entry = svc.create_reimbursement(
                                            direction=r_entry["direction"],
                                            transaction_date=r_entry["date"],
                                            counterparty=r_entry["counterparty"],
                                            description=r_entry["description"],
                                            category_id=cat_id,
                                            total_amount=r_entry["total_amount"],
                                            personal_share=r_entry["personal_share"],
                                            reimbursable_amount=r_entry["reimbursable_amount"],
                                            split_count=r_entry["split_count"],
                                            account_id=acc_id,
                                            status="open",
                                            due_date=r_entry.get("due_date"),
                                            debt_category=r_entry.get("debt_category", ""),
                                        )
                                    else:
                                        is_offset_settlement = r_entry["status"] == "settled" and _is_offset_label(
                                            r_entry["settlement_account_name"]
                                        )
                                        settle_acc_id = (
                                            _ensure_account_id(r_entry["settlement_account_name"], required=True)
                                            if r_entry["status"] == "settled" and not is_offset_settlement
                                            else None
                                        )
                                        matched_entry = svc.create_reimbursement(
                                            direction=r_entry["direction"],
                                            transaction_date=r_entry["date"],
                                            counterparty=r_entry["counterparty"],
                                            description=r_entry["description"],
                                            category_id=cat_id,
                                            total_amount=r_entry["total_amount"],
                                            personal_share=r_entry["personal_share"],
                                            reimbursable_amount=r_entry["reimbursable_amount"],
                                            split_count=r_entry["split_count"],
                                            account_id=acc_id,
                                            status="open" if is_offset_settlement else r_entry["status"],
                                            settlement_account_id=settle_acc_id,
                                            settlement_date=r_entry["settlement_date"],
                                            due_date=r_entry.get("due_date"),
                                            debt_category=r_entry.get("debt_category", ""),
                                        )
                                    reimb_imported += 1

                                # Terapkan riwayat cicilan / pelunasan yang tersimpan di JSON
                                if matched_entry is not None and matched_entry.id is not None:
                                    payments_list = r_entry.get("payments") or []
                                    if payments_list:
                                        for pay in payments_list:
                                            pay_amt = max(0, _parse_amount_cell(pay.get("amount"), default=0))
                                            if pay_amt <= 0:
                                                continue
                                            if pay.get("is_offset") or _is_offset_label(str(pay.get("account") or "")):
                                                svc.add_reimbursement_offset_payment(
                                                    int(matched_entry.id),
                                                    amount=pay_amt,
                                                    payment_date=_parse_date_cell(pay.get("date")) or r_entry["date"],
                                                    notes=str(pay.get("notes") or OFFSET_ACCOUNT_LABEL),
                                                )
                                                continue
                                            pay_acc_id = _ensure_account_id(
                                                str(pay.get("account") or r_entry.get("settlement_account_name") or ""),
                                                required=True,
                                            )
                                            assert pay_acc_id is not None
                                            pay_dt = _parse_date_cell(pay.get("date")) or r_entry["date"]
                                            svc.add_reimbursement_payment(
                                                int(matched_entry.id),
                                                account_id=pay_acc_id,
                                                amount=pay_amt,
                                                payment_date=pay_dt,
                                                notes=str(pay.get("notes") or ""),
                                            )
                                    elif (
                                        r_entry["status"] == "settled"
                                        and matched_entry.status != "settled"
                                        and _is_offset_label(r_entry["settlement_account_name"])
                                    ):
                                        svc.reimbursement_repo.mark_settled(
                                            int(matched_entry.id),
                                            settlement_account_id=None,
                                            settlement_date=r_entry["settlement_date"] or r_entry["date"],
                                            settled_at=datetime.now(timezone.utc),
                                            notes=OFFSET_ACCOUNT_LABEL,
                                        )
                                    elif r_entry["status"] == "settled" and matched_entry.status != "settled":
                                        settle_acc_id = _ensure_account_id(
                                            r_entry["settlement_account_name"], required=True
                                        )
                                        assert settle_acc_id is not None
                                        svc.settle_reimbursement(
                                            int(matched_entry.id),
                                            settlement_account_id=settle_acc_id,
                                            settlement_date=r_entry["settlement_date"] or r_entry["date"],
                                        )
                            except Exception as row_exc:
                                skipped_rows.append(f"Utang/Piutang {r_entry['date'].isoformat()}: {row_exc}")

                        # Jangan menghidupkan kembali utang/piutang anak Split Bill yang sengaja dihapus di tab Utang_Piutang
                        if reimb_tab_has_header:
                            for leftover_list in split_bill_debts_by_old_id.values():
                                for leftover in leftover_list:
                                    if leftover.id is not None:
                                        svc.reimbursement_repo.soft_delete(int(leftover.id))

                    # 4d. Sinkronisasi Kategori Custom, Aset, Riwayat Aset, Utang, Snapshot, dan Target Finansial
                    assets_imported = 0
                    liabilities_imported = 0
                    snapshots_imported = 0
                    goals_imported = 0
                    if svc.wealth_repo is not None:
                        for cc_entry in parsed_wealth["custom_categories"]:
                            try:
                                svc.create_wealth_custom_category(**cc_entry)
                            except Exception:
                                pass

                        asset_map: dict[str, int] = {}
                        for a_entry in parsed_wealth["assets"]:
                            try:
                                created_a = svc.create_wealth_asset(**a_entry)
                                if created_a.id is not None:
                                    asset_map[created_a.name.lower()] = int(created_a.id)
                                assets_imported += 1
                            except Exception as row_exc:
                                skipped_rows.append(f"Aset {a_entry['name']}: {row_exc}")

                        moved_acc_ids: list[int | None] = []
                        for mv_entry in parsed_wealth["asset_movements"]:
                            aid = asset_map.get(mv_entry["asset_name"].lower())
                            if aid is None:
                                continue
                            try:
                                acc_id = _ensure_account_id(mv_entry.get("account_name", ""), required=False)
                                svc.wealth_repo.record_asset_movement(
                                    WealthAssetMovement(
                                        id=None,
                                        asset_id=aid,
                                        movement_type=mv_entry["movement_type"],
                                        amount=mv_entry["amount"],
                                        previous_value=mv_entry["previous_value"],
                                        new_value=mv_entry["new_value"],
                                        delta_value=mv_entry["delta_value"],
                                        account_id=acc_id,
                                        movement_date=mv_entry["movement_date"],
                                        notes=mv_entry["notes"],
                                    )
                                )
                                if acc_id is not None:
                                    moved_acc_ids.append(acc_id)
                            except Exception:
                                pass
                        if moved_acc_ids:
                            svc._recalculate_accounts(*moved_acc_ids)

                        liab_map: dict[str, int] = {}
                        for l_entry in parsed_wealth["liabilities"]:
                            try:
                                created_l = svc.create_wealth_liability(**l_entry)
                                if created_l.id is not None:
                                    liab_map[created_l.name.lower()] = int(created_l.id)
                                liabilities_imported += 1
                            except Exception as row_exc:
                                skipped_rows.append(f"Utang {l_entry['name']}: {row_exc}")

                        paid_liab_acc_ids: list[int | None] = []
                        for lp_entry in parsed_wealth.get("liability_payments", []):
                            lid = liab_map.get(lp_entry["liability_name"].lower())
                            if lid is None:
                                continue
                            try:
                                acc_id = _ensure_account_id(lp_entry.get("account_name", ""), required=False)
                                svc.wealth_repo.add_liability_payment(
                                    WealthLiabilityPayment(
                                        id=None,
                                        liability_id=lid,
                                        amount=lp_entry["amount"],
                                        account_id=acc_id,
                                        payment_date=lp_entry["payment_date"],
                                        notes=lp_entry["notes"],
                                    )
                                )
                                if acc_id is not None:
                                    paid_liab_acc_ids.append(acc_id)
                            except Exception as row_exc:
                                skipped_rows.append(f"Pembayaran Utang {lp_entry['liability_name']}: {row_exc}")
                        if paid_liab_acc_ids:
                            svc._recalculate_accounts(*paid_liab_acc_ids)
                        for s_entry in parsed_wealth["snapshots"]:
                            try:
                                svc.save_net_worth_snapshot(**s_entry)
                                snapshots_imported += 1
                            except Exception as row_exc:
                                skipped_rows.append(f"Snapshot {s_entry['year']}-{s_entry['month']:02d}: {row_exc}")

                        contribs_by_goal: dict[str, list[dict[str, Any]]] = {}
                        for gc in parsed_wealth["goal_contributions"]:
                            contribs_by_goal.setdefault(gc["goal_name"].lower(), []).append(gc)

                        for g_entry in parsed_wealth["goals"]:
                            try:
                                g_key = g_entry["name"].lower()
                                g_contribs = contribs_by_goal.get(g_key, [])
                                contrib_sum_d = sum(
                                    (parse_nominal_decimal(gc["amount"], allow_zero=True) for gc in g_contribs),
                                    Decimal("0.00"),
                                )
                                target_curr_d = parse_nominal_decimal(g_entry["current_amount"], allow_zero=True)
                                base_curr = to_money_number(max(Decimal("0.00"), target_curr_d - contrib_sum_d))
                                linked_acc_id = _ensure_account_id(g_entry.get("linked_account_name", ""), required=False)
                                linked_pocket_id = _ensure_pocket_id(g_entry.get("linked_pocket_name", ""))
                                linked_asset_name = g_entry.get("linked_asset_name", "").lower()
                                linked_asset_id = asset_map.get(linked_asset_name) if linked_asset_name else None

                                created_g = svc.create_financial_goal(
                                    name=g_entry["name"],
                                    category=g_entry["category"],
                                    target_amount=g_entry["target_amount"],
                                    current_amount=base_curr,
                                    monthly_contribution=g_entry["monthly_contribution"],
                                    target_date=g_entry["target_date"],
                                    notes=g_entry["notes"],
                                    linked_account_id=linked_acc_id,
                                    linked_pocket_id=linked_pocket_id,
                                    linked_asset_id=linked_asset_id,
                                )
                                if created_g.id is not None and g_contribs:
                                    for gc in g_contribs:
                                        gc_acc_id = _ensure_account_id(gc.get("account_name", ""), required=False)
                                        svc.contribute_financial_goal(
                                            int(created_g.id),
                                            amount=gc["amount"],
                                            contribution_date=gc["contribution_date"],
                                            account_id=gc_acc_id,
                                            notes=gc["notes"],
                                        )
                                    refreshed_g = svc.get_financial_goal(int(created_g.id))
                                    if refreshed_g is not None and to_money_number(refreshed_g.current_amount) != to_money_number(target_curr_d):
                                        svc.update_financial_goal(
                                            int(created_g.id),
                                            name=g_entry["name"],
                                            category=g_entry["category"],
                                            target_amount=g_entry["target_amount"],
                                            current_amount=g_entry["current_amount"],
                                            monthly_contribution=g_entry["monthly_contribution"],
                                            target_date=g_entry["target_date"],
                                            notes=g_entry["notes"],
                                            linked_account_id=linked_acc_id,
                                            linked_pocket_id=linked_pocket_id,
                                            linked_asset_id=linked_asset_id,
                                        )
                                goals_imported += 1
                            except Exception as row_exc:
                                skipped_rows.append(f"Target {g_entry['name']}: {row_exc}")

                    # 4e. Sinkronisasi Meta Pengaturan (Checkup Override, Model AI, & Integrasi Kekayaan)
                    def _opt_meta_amount(key: str) -> int | float | None:
                        raw = meta_map.get(key, "").strip()
                        if not raw:
                            return None
                        val = _parse_amount_cell(raw, default=-1)
                        return val if val >= 0 else None

                    if any(k.startswith("checkup_") for k in meta_map):
                        svc.save_checkup_assumptions(
                            emergency_fund_override=_opt_meta_amount("checkup_emergency_fund_override"),
                            monthly_income_override=_opt_meta_amount("checkup_monthly_income_override"),
                            monthly_saving_override=_opt_meta_amount("checkup_monthly_saving_override"),
                            monthly_expense_override=_opt_meta_amount("checkup_monthly_expense_override"),
                        )

                    if meta_map.get("gemini_model_override", "").strip():
                        svc.set_ai_model_override(meta_map["gemini_model_override"].strip())

                    if "wealth_include_receivables" in meta_map or "wealth_include_payables" in meta_map:
                        svc.save_wealth_integration_settings(
                            include_receivables=_parse_bool_cell(
                                meta_map.get("wealth_include_receivables", "true")
                            ),
                            include_payables=_parse_bool_cell(
                                meta_map.get("wealth_include_payables", "true")
                            ),
                        )

                    # 4f. Sinkronisasi Aturan Akun, Log Otomatisasi, Cocokkan Saldo (Lossless), & Transaksi Rutin
                    for rule_info in parsed_acc_rules:
                        aid = _ensure_account_id(rule_info["account_name"], required=False)
                        if aid is None:
                            continue
                        try:
                            svc.update_account_automation_rules(
                                aid,
                                interest_enabled=rule_info["interest_enabled"],
                                interest_rate_pa=rule_info["interest_rate_pa"],
                                interest_frequency=rule_info["interest_frequency"],
                                interest_day=rule_info["interest_day"],
                                interest_day_count=rule_info["interest_day_count"],
                                interest_rounding=rule_info["interest_rounding"],
                                interest_start_date=rule_info["interest_start_date"],
                                interest_tax_mode=rule_info["interest_tax_mode"],
                                interest_tax_rate=rule_info["interest_tax_rate"],
                                admin_fee_enabled=rule_info["admin_fee_enabled"],
                                monthly_admin_fee=rule_info["monthly_admin_fee"],
                                admin_fee_day=rule_info["admin_fee_day"],
                                admin_fee_affects_budget=rule_info["admin_fee_affects_budget"],
                            )
                        except Exception as row_exc:
                            skipped_rows.append(f"Aturan {rule_info['account_name']}: {row_exc}")

                    if svc.automation_repo is not None:
                        all_existing_txs = svc.transaction_repo.list_by_date_range(
                            date(2000, 1, 1), date(2100, 12, 31), include_deleted=False
                        )
                        for lg in parsed_auto_logs:
                            aid = _ensure_account_id(lg["account_name"], required=False)
                            if aid is None:
                                continue
                            try:
                                linked_tx_id: int | None = None
                                if (
                                    lg["rule_type"] == "admin_fee"
                                    and lg["status"] == "applied"
                                    and lg["affects_budget"]
                                ):
                                    fee_abs_d = abs(to_money_decimal(lg["net_amount"] or lg["gross_amount"]))
                                    if fee_abs_d > Decimal("0.00"):
                                        matched_tx = next(
                                            (
                                                t
                                                for t in all_existing_txs
                                                if t.id is not None
                                                and t.account_id == aid
                                                and t.transaction_date == lg["effective_date"]
                                                and to_money_decimal(t.amount) == fee_abs_d
                                                and "biaya admin" in (t.description or "").lower()
                                            ),
                                            None,
                                        )
                                        if matched_tx is not None and matched_tx.id is not None:
                                            linked_tx_id = int(matched_tx.id)
                                        else:
                                            fee_cat_id = (
                                                _resolve_optional_category_id("Tagihan")
                                                or synced_cats_by_lower.get("tagihan & utilitas")
                                                or synced_cats_by_lower.get("lainnya")
                                            )
                                            created_fee_tx = svc.transaction_repo.create(
                                                Transaction(
                                                    id=None,
                                                    transaction_date=lg["effective_date"],
                                                    transaction_type="expense",
                                                    amount=to_money_number(fee_abs_d),
                                                    category_id=fee_cat_id,
                                                    description=lg["notes"] or f"Biaya Admin Bulanan ({lg['account_name']})",
                                                    is_reward=False,
                                                    is_complete=True,
                                                    account_id=aid,
                                                )
                                            )
                                            linked_tx_id = created_fee_tx.id
                                            all_existing_txs.append(created_fee_tx)
                                svc.automation_repo.upsert_log(
                                    AccountAutomationLog(
                                        id=None,
                                        account_id=aid,
                                        rule_type=lg["rule_type"],
                                        effective_date=lg["effective_date"],
                                        status=lg["status"],
                                        base_balance=lg["base_balance"],
                                        gross_amount=lg["gross_amount"],
                                        tax_amount=lg["tax_amount"],
                                        net_amount=lg["net_amount"],
                                        affects_budget=lg["affects_budget"],
                                        linked_transaction_id=linked_tx_id,
                                        notes=lg["notes"],
                                    )
                                )
                            except Exception as row_exc:
                                skipped_rows.append(f"Log otomatis {lg['account_name']}: {row_exc}")

                    if has_recon_section and svc.reconciliation_repo is not None:
                        for rec_info in parsed_recons_sec:
                            aid = _ensure_account_id(rec_info["account_name"], required=False)
                            if aid is None:
                                continue
                            try:
                                svc.reconciliation_repo.create(
                                    BalanceReconciliation(
                                        id=None,
                                        account_id=aid,
                                        reconciliation_date=rec_info["reconciliation_date"],
                                        system_balance=rec_info["system_balance"],
                                        actual_balance=rec_info["actual_balance"],
                                        discrepancy_amount=rec_info["discrepancy_amount"],
                                        notes=rec_info["notes"],
                                    )
                                )
                                tx_imported += 1
                            except Exception as row_exc:
                                skipped_rows.append(f"Rekonsiliasi {rec_info['account_name']}: {row_exc}")
                    else:
                        deferred_recons.sort(key=lambda item: item["reconciliation_date"])
                        for rec_item in deferred_recons:
                            try:
                                svc.reconcile_account_balance(
                                    account_id=rec_item["account_id"],
                                    actual_balance=rec_item["actual_balance"],
                                    reconciliation_date=rec_item["reconciliation_date"],
                                    notes=rec_item["notes"],
                                )
                                tx_imported += 1
                            except Exception as row_exc:
                                skipped_rows.append(f"Rekonsiliasi: {row_exc}")

                    if svc.recurring_repo is not None and parsed_rec_templates:
                        tpl_id_by_name: dict[str, int] = {}
                        for t_info in parsed_rec_templates:
                            try:
                                cat_id = _resolve_optional_category_id(t_info["category_name"])
                                acc_id = (
                                    _ensure_account_id(t_info["account_name"], required=False)
                                    if t_info["account_name"]
                                    else None
                                )
                                pocket_id = (
                                    _ensure_pocket_id(t_info["locked_pocket_name"])
                                    if t_info["locked_pocket_name"]
                                    else None
                                )
                                created_t = svc.create_recurring_template(
                                    name=t_info["name"],
                                    tx_type=t_info["tx_type"],
                                    amount=t_info["amount"],
                                    category_id=cat_id,
                                    account_id=acc_id,
                                    locked_pocket_id=pocket_id,
                                    due_day=t_info["due_day"],
                                    income_source=t_info["income_source"],
                                    notes=t_info["notes"],
                                    is_active=t_info["is_active"],
                                )
                                if created_t.id is not None:
                                    tpl_id_by_name[created_t.name.lower()] = int(created_t.id)
                            except Exception as row_exc:
                                skipped_rows.append(f"Rutin {t_info['name']}: {row_exc}")

                        for occ_info in parsed_rec_occurrences:
                            tid = tpl_id_by_name.get(occ_info["template_name"].lower())
                            if tid is None:
                                continue
                            try:
                                svc.upsert_recurring_occurrence_raw(
                                    RecurringOccurrence(
                                        id=None,
                                        template_id=tid,
                                        year=occ_info["year"],
                                        month=occ_info["month"],
                                        status=occ_info["status"],
                                        action_date=occ_info["action_date"],
                                    )
                                )
                            except Exception:
                                pass

                    if svc.account_repo is not None:
                        svc.account_repo.recalculate_all_balances()

                    # 5. Kembalikan status nonaktif akun & status periode tertutup
                    for acc_id in inactive_account_ids:
                        svc.toggle_account_active(acc_id, is_active=False)

                    for y, m in closed_periods:
                        svc.period_repo.set_period_closed(
                            y,
                            m,
                            period_closed=True,
                            closed_at=datetime.now(timezone.utc),
                        )

                    # 6. Terapkan mode sandbox ('clean' jika kosong atau bertanda clean)
                    target_mode = meta_map.get("sandbox_mode", "").strip().lower()
                    if target_mode not in (SANDBOX_MODE_CLEAN, SANDBOX_MODE_DEMO):
                        target_mode = (
                            SANDBOX_MODE_CLEAN
                            if (
                                not parsed_periods
                                and not parsed_accounts
                                and pockets_imported == 0
                                and tx_imported == 0
                                and splits_imported == 0
                                and reimb_imported == 0
                                and assets_imported == 0
                                and liabilities_imported == 0
                                and goals_imported == 0
                            )
                            else SANDBOX_MODE_DEMO
                        )
                    if resolved_db is not None:
                        set_sandbox_mode(resolved_db, target_mode)
                    else:
                        svc.set_sandbox_mode(target_mode)

                    # 7. Sapu bersih kategori terhapus yang tidak terpakai & simpan daftar hitam
                    for local_cat in svc.list_categories(active_only=False):
                        if (
                            local_cat.id is not None
                            and local_cat.name.strip().lower() in deleted_categories
                            and svc.category_repo.count_usage(int(local_cat.id)) == 0
                        ):
                            svc.category_repo.delete(int(local_cat.id))
                    svc.save_deleted_categories(deleted_categories)
                    svc.save_dismissed_data_check_hints(merged_dismissed_hints)
                    svc.settings_repo.upsert(
                        "categories_seeded",
                        "1",
                        description="Penanda bahwa kategori bawaan sudah pernah diinisialisasi.",
                    )

                    if refresh_derived_tabs:
                        derived_payloads = _build_sheet_payloads(svc, as_of_date=as_of_date, tabs=derived_tabs)
                except Exception as exc:
                    rolled_back = False
                    rollback_error: Exception | None = None
                    if tables_cleared and resolved_db is not None and backup_path is not None and backup_path.exists():
                        try:
                            _restore_sqlite_backup(backup_path, resolved_db)
                            rolled_back = True
                            logger.exception(
                                "Gagal menarik data dari Google Sheets; database lokal berhasil dikembalikan utuh dari snapshot cadangan."
                            )
                        except Exception as rb_exc:
                            rollback_error = rb_exc
                            logger.exception(
                                "Gagal menarik data dari Google Sheets DAN gagal mengembalikan snapshot cadangan."
                            )
                    else:
                        logger.exception("Gagal menerapkan data dari Google Sheets ke database lokal.")
                    if rolled_back:
                        user_msg = (
                            "Gagal menarik data dari Google Sheets. "
                            "Data lokal berhasil dikembalikan utuh seperti sebelum sinkronisasi."
                        )
                    elif rollback_error is not None:
                        user_msg = (
                            "Gagal menarik data dari Google Sheets dan gagal mengembalikan cadangan lokal. "
                            "Periksa log server segera."
                        )
                    else:
                        user_msg = "Gagal menarik data dari Google Sheets. Aplikasi tetap memakai data lokal."
                    err_msg = f"Gagal membaca data dari Google Sheets: {exc}"
                    if rollback_error is not None:
                        err_msg = f"{err_msg} (rollback gagal: {rollback_error})"
                    _update_runtime_state(
                        direction="sheets_to_web",
                        status="error",
                        message=user_msg,
                        error=err_msg,
                    )
                    return {
                        "synced": False,
                        "direction": "sheets_to_web",
                        "rolled_back": rolled_back,
                        "error": err_msg,
                        "message": _RUNTIME_STATE["last_sync_message"],
                    }
                finally:
                    _cleanup_sqlite_backup(backup_path)

            # 7. Perbarui tab turunan secara batch (Ringkasan, Kalender_Harian, & Saldo Saat Ini di Dompet_Akun)
            if refresh_derived_tabs and derived_payloads is not None:
                _write_tabs_batch(wb, derived_payloads, derived_tabs)

            counts = {
                "periods": len(parsed_periods),
                "accounts": len(account_map),
                "locked_pockets": pockets_imported,
                "transactions": tx_imported,
                "split_bills": splits_imported,
                "reimbursements": reimb_imported,
                "wealth_assets": assets_imported,
                "wealth_liabilities": liabilities_imported,
                "net_worth_snapshots": snapshots_imported,
                "financial_goals": goals_imported,
                "skipped": len(skipped_rows),
            }
            msg = (
                f"Sinkronisasi dari Google Sheets selesai: {counts['periods']} periode, "
                f"{counts['accounts']} akun, dan {counts['transactions']} transaksi."
            )
            _update_runtime_state(
                direction="sheets_to_web",
                status="ok",
                message=msg,
                counts=counts,
                updated_tabs=list(derived_tabs) if refresh_derived_tabs else [],
            )
            return {
                "synced": True,
                "direction": "sheets_to_web",
                "counts": counts,
                "skipped_details": skipped_rows,
                "synced_at": _RUNTIME_STATE["last_sync_at"],
                "message": msg,
            }
        except Exception as exc:
            logger.exception("Gagal menyinkronkan data dari Google Sheets.")
            err_msg = f"Gagal membaca data dari Google Sheets: {exc}"
            _update_runtime_state(
                direction="sheets_to_web",
                status="error",
                message="Gagal menarik data dari Google Sheets. Aplikasi tetap memakai data lokal.",
                error=err_msg,
            )
            return {
                "synced": False,
                "direction": "sheets_to_web",
                "rolled_back": False,
                "error": err_msg,
                "message": _RUNTIME_STATE["last_sync_message"],
            }


def _is_sync_queue_active() -> bool:
    """Mengembalikan True apabila ada jadwal debounce atau proses kirim ke Sheets yang aktif."""
    with _QUEUE_LOCK:
        return bool(
            _QUEUE_STATE["in_progress"]
            or _QUEUE_STATE["pending_tabs"]
            or _QUEUE_STATE["timer"] is not None
        )


def _execute_queued_sync(*, force: bool = False) -> dict[str, Any] | None:
    """Worker latar belakang yang menggabungkan dan mengirim tab kotor ke Google Sheets via batch_update."""
    caller = threading.current_thread()
    last_result: dict[str, Any] | None = None

    while True:
        with _QUEUE_LOCK:
            current_timer = _QUEUE_STATE["timer"]
            if not force and current_timer is not None and caller is not current_timer:
                # Timer lama ini sudah digantikan oleh jadwal debounce yang lebih baru.
                return last_result

            if _QUEUE_STATE["in_progress"]:
                # Worker lain sedang mengirim batch; kosongkan slot timer agar worker aktif lanjut menyapu tab baru.
                if current_timer is caller:
                    _QUEUE_STATE["timer"] = None
                return last_result

            if not _QUEUE_STATE["pending_tabs"]:
                if current_timer is caller or force:
                    _QUEUE_STATE["timer"] = None
                _QUEUE_STATE["idle_event"].set()
                return last_result

            snap_tabs = [t for t in ALL_TABS if t in _QUEUE_STATE["pending_tabs"]]
            snap_reasons = list(_QUEUE_STATE["pending_reasons"])
            snap_as_of_date = _QUEUE_STATE["pending_as_of_date"]
            snap_db_path = _QUEUE_STATE["pending_db_path"]

            _QUEUE_STATE["pending_tabs"].clear()
            _QUEUE_STATE["pending_reasons"].clear()
            _QUEUE_STATE["pending_as_of_date"] = None
            _QUEUE_STATE["pending_writes"] = 0
            _QUEUE_STATE["timer"] = None
            _QUEUE_STATE["in_progress"] = True
            _QUEUE_STATE["idle_event"].clear()

        try:
            if not is_sheets_sync_configured():
                last_result = None
            else:
                if get_database_backend() == "sqlite" and snap_db_path is not None:
                    svc = BudgetControlService.from_sqlite(snap_db_path)
                else:
                    svc = BudgetControlService.from_env()
                merged_reason = ",".join(snap_reasons) if snap_reasons else "web_update"
                last_result = push_to_sheets(
                    svc,
                    as_of_date=snap_as_of_date,
                    reason=merged_reason,
                    tabs=snap_tabs,
                )
        except Exception as exc:
            logger.exception("Gagal menjalankan sinkronisasi latar belakang Google Sheets (tabs=%s).", snap_tabs)
            err_msg = f"Gagal menjalankan antrean sinkronisasi Google Sheets: {exc}"
            _update_runtime_state(
                direction="web_to_sheets",
                status="error",
                message="Perubahan tersimpan lokal, tetapi sinkronisasi ke Google Sheets tertunda.",
                error=err_msg,
            )
            last_result = {"synced": False, "error": err_msg}
        finally:
            with _QUEUE_LOCK:
                _QUEUE_STATE["in_progress"] = False
                should_loop = bool(_QUEUE_STATE["pending_tabs"] and _QUEUE_STATE["timer"] is None)
                if not _QUEUE_STATE["pending_tabs"] and _QUEUE_STATE["timer"] is None:
                    _QUEUE_STATE["idle_event"].set()

        if should_loop:
            force = True
            continue
        return last_result


def trigger_sheets_sync_after_write(
    service: BudgetControlService | None = None,
    *,
    as_of_date: date | None = None,
    reason: str = "web_update",
    tabs: tuple[str, ...] | list[str] | set[str] | None = None,
    debounce_seconds: float | None = None,
) -> dict[str, Any] | None:
    """Menjadwalkan sinkronisasi non-blocking ke Google Sheets memakai antrean debounce (default 1,5 detik).

    Respons endpoint FastAPI langsung kembali ke browser segera setelah SQLite tersimpan.
    Beberapa aksi tulis beruntun otomatis digabung menjadi 1 kali `batch_update` untuk tab relevan saja.
    """
    _ = service  # Worker membuka koneksi SQLite thread-safe baru saat flush
    if _is_production_blocked_sync_reason(reason):
        logger.warning("Sinkronisasi Google Sheets untuk aksi '%s' diblokir pada mode produksi.", reason)
        return None
    if not is_sheets_sync_configured():
        return None

    target_tabs = tuple(tabs) if tabs is not None else resolve_tabs_for_reason(reason)
    delay = _get_debounce_seconds(debounce_seconds)
    db_path = get_database_path() if get_database_backend() == "sqlite" else None

    with _QUEUE_LOCK:
        _QUEUE_STATE["pending_tabs"].update(target_tabs)
        if reason not in _QUEUE_STATE["pending_reasons"]:
            _QUEUE_STATE["pending_reasons"].append(reason)
        if as_of_date is not None:
            _QUEUE_STATE["pending_as_of_date"] = as_of_date
        if db_path is not None:
            _QUEUE_STATE["pending_db_path"] = db_path
        _QUEUE_STATE["pending_writes"] += 1
        _QUEUE_STATE["idle_event"].clear()

        existing_timer: threading.Timer | None = _QUEUE_STATE["timer"]
        if existing_timer is not None:
            existing_timer.cancel()

        timer = threading.Timer(delay, _execute_queued_sync)
        timer.daemon = True
        timer.name = "sheets-sync-worker"
        _QUEUE_STATE["timer"] = timer
        timer.start()

        queued_tabs = [t for t in ALL_TABS if t in _QUEUE_STATE["pending_tabs"]]
        queued_writes = int(_QUEUE_STATE["pending_writes"])

    return {
        "queued": True,
        "syncing": True,
        "debounce_seconds": delay,
        "pending_tabs": queued_tabs,
        "pending_writes": queued_writes,
        "message": "Menyimpan ke Sheets...",
    }


def flush_pending_sheets_sync(timeout: float = 10.0) -> dict[str, Any] | None:
    """Menjalankan antrean sinkronisasi Google Sheets segera tanpa menunggu timer debounce."""
    last_result: dict[str, Any] | None = None
    deadline = time.monotonic() + max(0.1, float(timeout))

    while True:
        with _QUEUE_LOCK:
            timer: threading.Timer | None = _QUEUE_STATE["timer"]
            if timer is not None:
                timer.cancel()
                _QUEUE_STATE["timer"] = None
            has_pending = bool(_QUEUE_STATE["pending_tabs"])
            in_prog = bool(_QUEUE_STATE["in_progress"])
            idle_ev: threading.Event = _QUEUE_STATE["idle_event"]

        if has_pending and not in_prog:
            last_result = _execute_queued_sync(force=True)
            continue

        if in_prog or has_pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return last_result
            idle_ev.wait(timeout=min(0.05, remaining))
            continue

        return last_result


def cancel_pending_sheets_sync() -> None:
    """Membatalkan jadwal debounce yang tertunda (misalnya sebelum pull atau reset state pengujian)."""
    with _QUEUE_LOCK:
        timer: threading.Timer | None = _QUEUE_STATE["timer"]
        if timer is not None:
            timer.cancel()
            _QUEUE_STATE["timer"] = None
        _QUEUE_STATE["pending_tabs"].clear()
        _QUEUE_STATE["pending_reasons"].clear()
        _QUEUE_STATE["pending_as_of_date"] = None
        _QUEUE_STATE["pending_db_path"] = None
        _QUEUE_STATE["pending_writes"] = 0
        if not _QUEUE_STATE["in_progress"]:
            _QUEUE_STATE["idle_event"].set()


def generate_apps_script_snippet(webhook_url: str = "https://<NAMA-APP-KAMU>.onrender.com/api/sync/sheets-webhook") -> str:
    """Menghasilkan potongan kode Google Apps Script (onEditSync) bebas tanda strip panjang."""
    clean_url = webhook_url.strip() or "https://<NAMA-APP-KAMU>.onrender.com/api/sync/sheets-webhook"
    return (
        "// Tempel kode ini di Google Sheets -> Extensions -> Apps Script\n"
        "// Lalu pasang Trigger (ikon jam): Fungsi 'onEditSync', Sumber 'Dari spreadsheet', Jenis 'Saat mengedit'\n"
        f'const WEBHOOK_URL = "{clean_url}";\n'
        'const SYNC_SECRET = "GANTI_DENGAN_SYNC_SECRET_KAMU";\n'
        'const WATCHED_TABS = ["Transaksi", "Dompet_Akun", "Pengaturan", "Alokasi_Budget", "Pos_Terkunci", "Utang_Piutang", "Split_Bill", "Kekayaan_NetWorth"];\n\n'
        "function onEditSync(e) {\n"
        "  try {\n"
        "    if (!e || !e.range) return;\n"
        "    const sheetName = e.range.getSheet().getName();\n"
        "    if (WATCHED_TABS.indexOf(sheetName) === -1) return;\n"
        "    if (e.range.getRow() === 1) return;\n\n"
        "    const payload = {\n"
        "      sheet_name: sheetName,\n"
        "      range: e.range.getA1Notation(),\n"
        '      source: "google_sheets_apps_script"\n'
        "    };\n\n"
        "    UrlFetchApp.fetch(WEBHOOK_URL, {\n"
        '      method: "post",\n'
        '      contentType: "application/json",\n'
        '      headers: { "X-Sync-Secret": SYNC_SECRET },\n'
        "      payload: JSON.stringify(payload),\n"
        "      muteHttpExceptions: true\n"
        "    });\n"
        "  } catch (err) {\n"
        '    Logger.log("Gagal kirim webhook sinkronisasi: " + err);\n'
        "  }\n"
        "}\n"
    )


def get_sync_status_payload(base_url: str | None = None) -> dict[str, Any]:
    """Menyusun status koneksi Google Sheets lengkap untuk API & halaman Pengaturan."""
    config = get_google_sheets_config()
    webhook_url = (
        f"{base_url.rstrip('/')}/api/sync/sheets-webhook"
        if base_url
        else "https://<NAMA-APP-KAMU>.onrender.com/api/sync/sheets-webhook"
    )
    masked_id = None
    if config.sheet_id:
        sid = config.sheet_id
        masked_id = f"{sid[:6]}...{sid[-4:]}" if len(sid) > 12 else sid

    with _QUEUE_LOCK:
        syncing = bool(
            config.is_configured
            and (
                _QUEUE_STATE["in_progress"]
                or _QUEUE_STATE["pending_tabs"]
                or _QUEUE_STATE["timer"] is not None
            )
        )
        pending_tabs = [t for t in ALL_TABS if t in _QUEUE_STATE["pending_tabs"]]
        pending_writes = int(_QUEUE_STATE["pending_writes"])

    if config.is_configured:
        if syncing:
            status_label = "Menyimpan ke Sheets..."
            badge_label = "Menyimpan ke Sheets..."
        else:
            status_label = "Google Sheets Terhubung"
            badge_label = "Google Sheets Terhubung"
        description = (
            "Penyimpanan utama tersinkron dua arah dengan Google Sheets (10 tab otomatis). "
            "Perubahan dikirim di latar belakang secara batch agar aplikasi selalu responsif."
        )
    elif config.config_error:
        status_label = "Konfigurasi Google Sheets Belum Lengkap"
        badge_label = "SQLite Lokal"
        description = config.config_error
    else:
        status_label = "SQLite Lokal"
        badge_label = "SQLite Lokal"
        description = (
            "Google Sheets belum dihubungkan (mode fallback otomatis). "
            "Pasang GOOGLE_SHEET_ID dan GOOGLE_SERVICE_ACCOUNT_JSON untuk penyimpanan cloud permanen di Google Sheets."
        )

    return {
        "configured": config.is_configured,
        "connected": config.is_configured and _RUNTIME_STATE["last_sync_status"] != "error",
        "syncing": syncing,
        "pending_tabs": pending_tabs,
        "pending_writes": pending_writes,
        "last_updated_tabs": list(_RUNTIME_STATE.get("last_updated_tabs") or []),
        "debounce_seconds": _get_debounce_seconds(),
        "status_label": status_label,
        "badge_label": badge_label,
        "description": description,
        "config_error": config.config_error,
        "sheet_id_masked": masked_id,
        "sheet_url": config.sheet_url,
        "tabs": list(ALL_TABS),
        "webhook_secret_configured": bool(config.sync_secret),
        "webhook_url": webhook_url,
        "last_sync_at": _RUNTIME_STATE["last_sync_at"],
        "last_sync_direction": _RUNTIME_STATE["last_sync_direction"],
        "last_sync_status": _RUNTIME_STATE["last_sync_status"],
        "last_sync_message": _RUNTIME_STATE["last_sync_message"],
        "last_error": _RUNTIME_STATE["last_error"],
        "counts": _RUNTIME_STATE["counts"],
        "apps_script_code": generate_apps_script_snippet(webhook_url),
    }


def reset_runtime_sync_state() -> None:
    """Mengatur ulang status runtime in-memory dan antrean background (khusus untuk pengujian unit)."""
    cancel_pending_sheets_sync()
    with _QUEUE_LOCK:
        idle_ev: threading.Event = _QUEUE_STATE["idle_event"]
    idle_ev.wait(timeout=2.0)
    _KNOWN_TABS_CACHE.clear()
    _RUNTIME_STATE.update(
        {
            "last_sync_at": None,
            "last_sync_direction": None,
            "last_sync_status": "idle",
            "last_sync_message": "Belum ada sinkronisasi.",
            "last_error": None,
            "counts": {},
            "last_updated_tabs": [],
        }
    )
