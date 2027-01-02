"""Mixin inti: konfigurasi, periode budget, kategori, pos terkunci, dan kamus keyword."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from config.settings import (
    ADHERENCE_THRESHOLDS,
    DEFAULT_BUDGET_CONFIG,
    PACING_THRESHOLDS,
    REWARD_POLICY,
    AdherenceThresholds,
    PacingThresholds,
    RewardPolicyConfig,
    get_gemini_model,
)
from models.domain import (
    ApplicationSetting,
    BudgetAllocation,
    BudgetFundingSource,
    BudgetPeriod,
    Category,
    CategoryKeyword,
    LockedPocket,
    MoneyAmount,
    ReimbursementEntry,
    SplitBill,
    Transaction,
)
from models.validators import (
    ValidationError,
    validate_allocation_percentages,
    validate_budget_period_input,
    validate_category_budget_scope,
    validate_category_name,
    validate_date_value,
    validate_description,
    validate_funding_mode,
    validate_locked_pocket_input,
    validate_rupiah_amount,
)
from repositories.interfaces import CategoryKeywordRepository, LockedPocketRepository
from services.mixins._shared import _KEEP_EXISTING
from utils.date_utils import (
    compute_default_cycle_end_date,
    get_month_date_range,
    get_today_wib,
    resolve_elapsed_days,
    resolve_period_date_range,
    shift_year_month,
)
from utils.formatting import (
    format_month_year,
    format_period_range_full,
    format_period_range_short,
    parse_nominal_decimal,
    to_money_decimal,
    to_money_number,
)


class BudgetCoreMixin:
    """Konfigurasi threshold, periode budget, kategori, pos terkunci, dan kamus keyword."""

    # ------------------------------------------------------------------
    # Konfigurasi & Threshold Terpusat
    # ------------------------------------------------------------------
    def _get_settings_map(self) -> dict[str, str]:
        return {s.key: s.value for s in self.settings_repo.list_all()}

    @staticmethod
    def _parse_decimal(raw: str | None, fallback: Decimal) -> Decimal:
        if raw is None:
            return fallback
        try:
            parsed = Decimal(raw.strip())
            return parsed if parsed.is_finite() else fallback
        except (InvalidOperation, ValueError):
            return fallback

    @staticmethod
    def _parse_int(raw: str | None, fallback: int) -> int:
        if raw is None:
            return fallback
        try:
            return int(raw.strip())
        except ValueError:
            return fallback

    @staticmethod
    def _parse_money(raw: str | None, fallback: MoneyAmount) -> MoneyAmount:
        if raw is None or not raw.strip():
            return to_money_number(fallback)
        try:
            parsed = parse_nominal_decimal(
                raw,
                allow_zero=True,
                allow_negative=True,
                round_extra_decimals=True,
            )
            return to_money_number(parsed)
        except ValueError:
            return to_money_number(fallback)

    def get_pacing_thresholds(self) -> PacingThresholds:
        """Memuat threshold Pacing Index dari `application_settings` dengan fallback config."""
        smap = self._get_settings_map()
        ahead = self._parse_decimal(smap.get("pacing_ahead_max"), PACING_THRESHOLDS.ahead_max)
        on_track = self._parse_decimal(
            smap.get("pacing_on_track_max"), PACING_THRESHOLDS.on_track_max
        )
        at_risk = self._parse_decimal(
            smap.get("pacing_at_risk_max"), PACING_THRESHOLDS.at_risk_max
        )
        if not (Decimal("0") < ahead < on_track < at_risk):
            return PACING_THRESHOLDS
        return PacingThresholds(
            ahead_max=ahead,
            on_track_max=on_track,
            at_risk_max=at_risk,
        )

    def get_adherence_thresholds(self) -> AdherenceThresholds:
        """Memuat threshold Daily/Weekly Adherence dari `application_settings`."""
        smap = self._get_settings_map()
        excellent = self._parse_decimal(
            smap.get("adherence_excellent_min"), ADHERENCE_THRESHOLDS.excellent_min
        )
        good = self._parse_decimal(
            smap.get("adherence_good_min"), ADHERENCE_THRESHOLDS.good_min
        )
        monitor = self._parse_decimal(
            smap.get("adherence_monitor_min"), ADHERENCE_THRESHOLDS.monitor_min
        )
        if not (Decimal("0") <= monitor < good < excellent <= Decimal("100")):
            return ADHERENCE_THRESHOLDS
        return AdherenceThresholds(
            excellent_min=excellent,
            good_min=good,
            monitor_min=monitor,
        )

    def get_reward_policy(self) -> RewardPolicyConfig:
        """Memuat kebijakan default reward dari `application_settings`."""
        smap = self._get_settings_map()
        min_adh = self._parse_decimal(
            smap.get("reward_min_adherence_pct"), REWARD_POLICY.min_daily_adherence_pct
        )
        if min_adh < Decimal("0") or min_adh > Decimal("100"):
            min_adh = REWARD_POLICY.min_daily_adherence_pct

        sav = self._parse_int(
            smap.get("default_savings_percentage"), REWARD_POLICY.default_savings_percentage
        )
        rew = self._parse_int(
            smap.get("default_reward_percentage"), REWARD_POLICY.default_reward_percentage
        )
        buf = self._parse_int(
            smap.get("default_next_month_buffer_percentage"),
            REWARD_POLICY.default_next_month_buffer_percentage,
        )
        if sav + rew + buf != 100 or min(sav, rew, buf) < 0:
            sav = REWARD_POLICY.default_savings_percentage
            rew = REWARD_POLICY.default_reward_percentage
            buf = REWARD_POLICY.default_next_month_buffer_percentage

        max_rew = self._parse_money(
            smap.get("default_maximum_reward"), REWARD_POLICY.default_maximum_reward
        )
        if max_rew < 0:
            max_rew = REWARD_POLICY.default_maximum_reward

        return RewardPolicyConfig(
            min_daily_adherence_pct=min_adh,
            default_savings_percentage=sav,
            default_reward_percentage=rew,
            default_next_month_buffer_percentage=buf,
            default_maximum_reward=max_rew,
        )

    def list_settings(self) -> list[ApplicationSetting]:
        return self.settings_repo.list_all()

    def update_system_defaults(
        self,
        *,
        default_monthly_budget: MoneyAmount,
        default_daily_budget: MoneyAmount,
        default_savings_percentage: int,
        default_reward_percentage: int,
        default_next_month_buffer_percentage: int,
        default_maximum_reward: MoneyAmount,
        reward_min_adherence_pct: float,
        default_rollover_release_percentage: int = 100,
        default_max_daily_rollover_cap: MoneyAmount = 0,
        default_protected_savings_buffer: MoneyAmount = 0,
    ) -> None:
        """Memperbarui pengaturan default sistem di tabel `application_settings`."""
        clean_monthly = validate_rupiah_amount(
            default_monthly_budget, "Default monthly budget", allow_zero=False
        )
        clean_daily = validate_rupiah_amount(
            default_daily_budget, "Default daily budget", allow_zero=False
        )
        if clean_daily > clean_monthly:
            raise ValidationError(
                "Default daily budget tidak boleh melebihi default monthly budget."
            )
        sav, rew, buf = validate_allocation_percentages(
            default_savings_percentage,
            default_reward_percentage,
            default_next_month_buffer_percentage,
        )
        clean_max_reward = validate_rupiah_amount(
            default_maximum_reward, "Default maksimum reward", allow_zero=True
        )
        min_adh_dec = Decimal(str(reward_min_adherence_pct))
        if min_adh_dec < Decimal("0") or min_adh_dec > Decimal("100"):
            raise ValidationError("Minimal Daily Adherence reward harus antara 0% dan 100%.")

        if (
            isinstance(default_rollover_release_percentage, bool)
            or not isinstance(default_rollover_release_percentage, int)
            or default_rollover_release_percentage < 0
            or default_rollover_release_percentage > 100
        ):
            raise ValidationError(
                "Default rollover release percentage wajib bilangan bulat 0 hingga 100."
            )
        clean_rollover_cap = validate_rupiah_amount(
            default_max_daily_rollover_cap,
            "Default maksimum rollover harian",
            allow_zero=True,
        )
        clean_protected_buf = validate_rupiah_amount(
            default_protected_savings_buffer,
            "Default protected savings buffer",
            allow_zero=True,
        )
        if clean_protected_buf > clean_monthly:
            raise ValidationError(
                "Default protected savings buffer tidak boleh melebihi default monthly budget."
            )

        updates = {
            "default_monthly_budget": str(clean_monthly),
            "default_daily_budget": str(clean_daily),
            "default_savings_percentage": str(sav),
            "default_reward_percentage": str(rew),
            "default_next_month_buffer_percentage": str(buf),
            "default_maximum_reward": str(clean_max_reward),
            "reward_min_adherence_pct": str(min_adh_dec),
            "default_rollover_release_percentage": str(default_rollover_release_percentage),
            "default_max_daily_rollover_cap": str(clean_rollover_cap),
            "default_protected_savings_buffer": str(clean_protected_buf),
        }
        for key, value in updates.items():
            self.settings_repo.upsert(key, value)

    def get_ai_model_override(self) -> str:
        """Membaca override model AI Gemini opsional yang disimpan pengguna."""
        smap = self._get_settings_map()
        return str(smap.get("gemini_model_override", "")).strip()

    def get_active_ai_model(self) -> str:
        """Mengembalikan nama model Gemini aktif (override -> env GEMINI_MODEL -> default)."""
        override = self.get_ai_model_override()
        return get_gemini_model(override or None)

    def set_ai_model_override(self, model_override: str | None) -> dict[str, str]:
        """Menyimpan atau mereset override model Gemini AI di pengaturan."""
        clean = str(model_override or "").strip()[:80]
        if any(ch in clean for ch in (" ", "\n", "\r", "\t")):
            raise ValidationError("Nama model AI tidak boleh mengandung spasi.")
        self.settings_repo.upsert(
            "gemini_model_override",
            clean,
            description="Override model Gemini AI opsional untuk Scan Struk & Split Bill.",
        )
        return {
            "model_override": clean,
            "active_model": self.get_active_ai_model(),
        }

    def get_wealth_integration_settings(self) -> dict[str, bool]:
        """Mengembalikan preferensi penggabungan Piutang & Utang aktif ke Mode Kekayaan."""
        smap = self._get_settings_map()

        def _parse_bool(key: str, default: bool = True) -> bool:
            raw = str(smap.get(key, "")).strip().lower()
            if not raw:
                return default
            return raw in ("1", "true", "ya", "yes", "on")

        return {
            "include_receivables": _parse_bool("wealth_include_receivables", True),
            "include_payables": _parse_bool("wealth_include_payables", True),
        }

    def save_wealth_integration_settings(
        self,
        *,
        include_receivables: bool,
        include_payables: bool,
    ) -> dict[str, bool]:
        """Menyimpan preferensi sinkronisasi Piutang & Utang aktif ke Mode Kekayaan."""
        self.settings_repo.upsert(
            "wealth_include_receivables",
            "true" if bool(include_receivables) else "false",
            description="Sertakan Piutang aktif dari Buku Utang & Piutang ke total Aset Mode Kekayaan.",
        )
        self.settings_repo.upsert(
            "wealth_include_payables",
            "true" if bool(include_payables) else "false",
            description="Gabungkan Utang aktif dari Buku Utang & Piutang ke total Kewajiban Mode Kekayaan.",
        )
        return self.get_wealth_integration_settings()

    # ------------------------------------------------------------------
    # Budget Periods
    # ------------------------------------------------------------------
    def list_budget_periods(self) -> list[BudgetPeriod]:
        return self.period_repo.list_all()

    def get_budget_period(self, year: int, month: int) -> BudgetPeriod | None:
        return self.period_repo.get_by_year_month(year, month)

    def get_or_default_budget_period(self, year: int, month: int) -> tuple[BudgetPeriod, bool]:
        """Mengambil periode budget dari database, atau mengembalikan preview default jika belum disimpan."""
        existing = self.period_repo.get_by_year_month(year, month)
        if existing is not None:
            return existing, True

        smap = self._get_settings_map()
        policy = self.get_reward_policy()
        raw_cap = self._parse_money(
            smap.get("default_max_daily_rollover_cap"),
            DEFAULT_BUDGET_CONFIG.max_daily_rollover_cap,
        )
        rollover_pct = self._parse_int(
            smap.get("default_rollover_release_percentage"),
            DEFAULT_BUDGET_CONFIG.rollover_release_percentage,
        )
        if rollover_pct < 0 or rollover_pct > 100:
            rollover_pct = DEFAULT_BUDGET_CONFIG.rollover_release_percentage
        protected_buf = max(
            0,
            self._parse_money(
                smap.get("default_protected_savings_buffer"),
                DEFAULT_BUDGET_CONFIG.protected_savings_buffer,
            ),
        )
        default_period = BudgetPeriod(
            id=None,
            year=year,
            month=month,
            monthly_budget=self._parse_money(
                smap.get("default_monthly_budget"), DEFAULT_BUDGET_CONFIG.monthly_budget
            ),
            default_daily_budget=self._parse_money(
                smap.get("default_daily_budget"), DEFAULT_BUDGET_CONFIG.default_daily_budget
            ),
            savings_percentage=policy.default_savings_percentage,
            reward_percentage=policy.default_reward_percentage,
            next_month_buffer_percentage=policy.default_next_month_buffer_percentage,
            maximum_reward=policy.default_maximum_reward,
            rollover_release_percentage=rollover_pct,
            max_daily_rollover_cap=raw_cap if raw_cap > 0 else None,
            protected_savings_buffer=protected_buf,
        )
        return default_period, False

    def get_period_date_range(self, year: int, month: int) -> tuple[date, date]:
        """Mengembalikan rentang tanggal aktual (start, end) untuk slot periode (year, month)."""
        period = self.period_repo.get_by_year_month(year, month)
        if period is None:
            return get_month_date_range(year, month)
        return resolve_period_date_range(
            year, month, period.effective_start_date, period.effective_end_date
        )

    def find_period_for_date(self, target_date: date) -> BudgetPeriod | None:
        """Mencari periode tersimpan yang rentang tanggal aktualnya memuat target_date."""
        matches: list[BudgetPeriod] = []
        for p in self.period_repo.list_all():
            start, end = resolve_period_date_range(
                p.year, p.month, p.effective_start_date, p.effective_end_date
            )
            if start <= target_date <= end:
                matches.append(p)
        if not matches:
            return None
        matches.sort(key=lambda p: (not p.period_closed, p.year, p.month), reverse=True)
        return matches[0]

    def _assert_period_is_open(self, year: int, month: int, action_label: str) -> None:
        """Menolak mutasi data apabila periode bulan terkait berstatus sudah ditutup."""
        period = self.period_repo.get_by_year_month(year, month)
        if period is not None and period.period_closed:
            p_start, p_end = resolve_period_date_range(
                period.year, period.month, period.effective_start_date, period.effective_end_date
            )
            raise ValidationError(
                f"Periode {format_period_range_short(p_start, p_end)} "
                f"sudah ditutup dan dikonfirmasi. Buka kembali periode terlebih dahulu sebelum {action_label}."
            )

    def _assert_date_period_is_open(self, target_date: date, action_label: str) -> None:
        """Menolak mutasi apabila periode yang memuat target_date berstatus sudah ditutup."""
        period = self.find_period_for_date(target_date)
        if period is not None:
            if period.period_closed:
                p_start, p_end = resolve_period_date_range(
                    period.year, period.month, period.effective_start_date, period.effective_end_date
                )
                raise ValidationError(
                    f"Periode {format_period_range_short(p_start, p_end)} "
                    f"sudah ditutup dan dikonfirmasi. Buka kembali periode terlebih dahulu sebelum {action_label}."
                )
            return
        self._assert_period_is_open(target_date.year, target_date.month, action_label)

    def _assert_no_period_overlap(
        self,
        year: int,
        month: int,
        start_date: date,
        end_date: date,
    ) -> None:
        """Menolak rentang tanggal yang beririsan dengan periode tersimpan lainnya."""
        for other in self.period_repo.list_all():
            if other.year == year and other.month == month:
                continue
            other_start, other_end = resolve_period_date_range(
                other.year,
                other.month,
                other.effective_start_date,
                other.effective_end_date,
            )
            if start_date <= other_end and end_date >= other_start:
                other_label = format_period_range_full(other_start, other_end)
                raise ValidationError(
                    f"Rentang tanggal {start_date.isoformat()} - {end_date.isoformat()} "
                    f"bertumpuk dengan periode {other_label} ({other_start.isoformat()} - {other_end.isoformat()}). "
                    "Geser tanggal mulai atau akhir agar tidak tumpang tindih."
                )

    def save_budget_period(
        self,
        *,
        year: int,
        month: int,
        monthly_budget: int,
        default_daily_budget: int,
        savings_percentage: int = 80,
        reward_percentage: int = 10,
        next_month_buffer_percentage: int = 10,
        maximum_reward: int = 100_000,
        rollover_release_percentage: int = 100,
        max_daily_rollover_cap: int | None = None,
        protected_savings_buffer: int = 0,
        funding_mode: str = "manual",
        effective_start_date: date | str | None = _KEEP_EXISTING,
        effective_end_date: date | str | None = _KEEP_EXISTING,
        skip_overlap_check: bool = False,
    ) -> BudgetPeriod:
        """Memvalidasi dan menyimpan (insert/update) konfigurasi budget periode & rentang tanggal."""
        existing = self.period_repo.get_by_year_month(year, month)
        resolved_effective_start: date | str | None
        if effective_start_date is _KEEP_EXISTING:
            resolved_effective_start = existing.effective_start_date if existing is not None else None
        else:
            resolved_effective_start = effective_start_date

        resolved_effective_end: date | str | None
        if effective_end_date is _KEEP_EXISTING:
            resolved_effective_end = existing.effective_end_date if existing is not None else None
        else:
            resolved_effective_end = effective_end_date

        validated = validate_budget_period_input(
            year=year,
            month=month,
            monthly_budget=monthly_budget,
            default_daily_budget=default_daily_budget,
            savings_percentage=savings_percentage,
            reward_percentage=reward_percentage,
            next_month_buffer_percentage=next_month_buffer_percentage,
            maximum_reward=maximum_reward,
            rollover_release_percentage=rollover_release_percentage,
            max_daily_rollover_cap=max_daily_rollover_cap,
            protected_savings_buffer=protected_savings_buffer,
            effective_start_date=resolved_effective_start,
            effective_end_date=resolved_effective_end,
        )
        clean_mode = validate_funding_mode(funding_mode)
        target_year = int(validated["year"])
        target_month = int(validated["month"])
        self._assert_period_is_open(
            target_year, target_month, "mengubah pengaturan budget periode"
        )
        if not skip_overlap_check:
            p_start, p_end = resolve_period_date_range(
                target_year,
                target_month,
                validated.get("effective_start_date"),
                validated.get("effective_end_date"),
            )
            self._assert_no_period_overlap(target_year, target_month, p_start, p_end)
        period = BudgetPeriod(id=None, funding_mode=clean_mode, **validated)
        return self.period_repo.upsert(period)

    def start_new_period(
        self,
        *,
        start_date: date | str,
        end_date: date | str | None = None,
        monthly_budget: MoneyAmount | None = None,
        copy_previous_plan: bool = True,
    ) -> dict[str, Any]:
        """Membuat periode berantai baru, otomatis memotong akhir periode sebelumnya bila beririsan."""
        clean_start = (
            start_date
            if isinstance(start_date, date)
            else validate_date_value(start_date, "Tanggal mulai periode")
        )
        if end_date is None or (isinstance(end_date, str) and not end_date.strip()):
            clean_end = compute_default_cycle_end_date(clean_start)
        else:
            clean_end = (
                end_date
                if isinstance(end_date, date)
                else validate_date_value(end_date, "Tanggal selesai periode")
            )

        if clean_end < clean_start:
            raise ValidationError(
                "Tanggal selesai periode tidak boleh lebih awal dari tanggal mulai."
            )
        active_days = (clean_end - clean_start).days + 1
        if active_days < 1 or active_days > 62:
            raise ValidationError(
                f"Durasi periode harus antara 1 sampai 62 hari (saat ini {active_days} hari)."
            )

        all_periods = self.period_repo.list_all()
        used_slots = {(p.year, p.month) for p in all_periods}

        prev_candidates: list[tuple[date, int, int, BudgetPeriod, date]] = []
        for p in all_periods:
            p_start, p_end = resolve_period_date_range(
                p.year, p.month, p.effective_start_date, p.effective_end_date
            )
            if p_start < clean_start:
                prev_candidates.append((p_start, p.year, p.month, p, p_end))
        prev_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        prev_entry = prev_candidates[-1] if prev_candidates else None
        prev_period = prev_entry[3] if prev_entry is not None else None
        prev_start = prev_entry[0] if prev_entry is not None else None
        prev_end = prev_entry[4] if prev_entry is not None else None

        trim_prev = False
        prev_new_end: date | None = None
        if prev_period is not None and prev_start is not None and prev_end is not None:
            if prev_end >= clean_start:
                if prev_period.period_closed:
                    prev_label = format_period_range_short(prev_start, prev_end)
                    raise ValidationError(
                        f"Periode sebelumnya ({prev_label}) sudah ditutup sehingga tidak bisa dipotong otomatis. "
                        "Pilih tanggal mulai setelah periode tersebut atau buka kembali periode lama."
                    )
                trim_prev = True
                prev_new_end = clean_start - timedelta(days=1)

        # Pastikan tidak bertumpuk dengan periode tersimpan lain selain periode sebelumnya yang akan dipotong
        for other in all_periods:
            if prev_period is not None and other.year == prev_period.year and other.month == prev_period.month:
                continue
            o_start, o_end = resolve_period_date_range(
                other.year, other.month, other.effective_start_date, other.effective_end_date
            )
            if clean_start <= o_end and clean_end >= o_start:
                o_label = format_period_range_full(o_start, o_end)
                raise ValidationError(
                    f"Rentang tanggal {clean_start.isoformat()} - {clean_end.isoformat()} "
                    f"bertumpuk dengan periode {o_label} ({o_start.isoformat()} - {o_end.isoformat()})."
                )

        slot_candidates: list[tuple[int, int]] = [(clean_end.year, clean_end.month)]
        if prev_period is not None:
            slot_candidates.append(shift_year_month(prev_period.year, prev_period.month, 1))
        slot_candidates.append((clean_start.year, clean_start.month))
        slot_candidates.append(shift_year_month(clean_end.year, clean_end.month, 1))
        slot_candidates.append(shift_year_month(clean_start.year, clean_start.month, -1))

        chosen_slot: tuple[int, int] | None = None
        for cand in slot_candidates:
            if cand not in used_slots:
                chosen_slot = cand
                break
        if chosen_slot is None:
            raise ValidationError(
                "Tidak ada slot bulan tersedia di sekitar rentang tanggal tersebut. "
                "Sesuaikan tanggal mulai atau selesai periode."
            )
        target_year, target_month = chosen_slot

        if monthly_budget is not None and str(monthly_budget).strip() != "":
            resolved_monthly_d = to_money_decimal(
                validate_rupiah_amount(monthly_budget, "Budget harian periode")
            )
        elif prev_period is not None:
            resolved_monthly_d = to_money_decimal(prev_period.monthly_budget)
        else:
            default_p, _ = self.get_or_default_budget_period(target_year, target_month)
            resolved_monthly_d = to_money_decimal(default_p.monthly_budget)

        if resolved_monthly_d <= Decimal("0.00"):
            raise ValidationError("Budget harian periode harus lebih besar dari 0.")

        is_whole_monthly = resolved_monthly_d == resolved_monthly_d.to_integral_value()
        if is_whole_monthly:
            resolved_daily_d = Decimal(max(1, int(resolved_monthly_d) // max(1, active_days)))
        else:
            resolved_daily_d = max(
                Decimal("0.01"),
                to_money_decimal(resolved_monthly_d / Decimal(max(1, active_days))),
            )
        if resolved_daily_d > resolved_monthly_d:
            resolved_daily_d = resolved_monthly_d

        # Potong periode sebelumnya terlebih dahulu bila beririsan
        trimmed_prev_payload: dict[str, Any] | None = None
        if trim_prev and prev_period is not None and prev_start is not None and prev_new_end is not None:
            prev_active_days = max(1, (prev_new_end - prev_start).days + 1)
            prev_monthly_d = to_money_decimal(prev_period.monthly_budget)
            prev_is_whole = prev_monthly_d == prev_monthly_d.to_integral_value()
            if prev_is_whole:
                prev_daily_d = Decimal(max(1, int(prev_monthly_d) // prev_active_days))
            else:
                prev_daily_d = max(
                    Decimal("0.01"),
                    to_money_decimal(prev_monthly_d / Decimal(prev_active_days)),
                )
            if prev_daily_d > prev_monthly_d:
                prev_daily_d = prev_monthly_d

            trimmed_prev = self.save_budget_period(
                year=prev_period.year,
                month=prev_period.month,
                monthly_budget=to_money_number(prev_monthly_d),
                default_daily_budget=to_money_number(prev_daily_d),
                savings_percentage=prev_period.savings_percentage,
                reward_percentage=prev_period.reward_percentage,
                next_month_buffer_percentage=prev_period.next_month_buffer_percentage,
                maximum_reward=to_money_number(prev_period.maximum_reward),
                rollover_release_percentage=prev_period.rollover_release_percentage,
                max_daily_rollover_cap=prev_period.max_daily_rollover_cap,
                protected_savings_buffer=to_money_number(prev_period.protected_savings_buffer),
                funding_mode=prev_period.funding_mode,
                effective_start_date=prev_start,
                effective_end_date=prev_new_end,
                skip_overlap_check=True,
            )
            if self.planner_repo is not None:
                stale_override_dates = [
                    ov.target_date
                    for ov in self.planner_repo.list_daily_overrides(
                        prev_period.year, prev_period.month
                    )
                    if ov.target_date > prev_new_end
                ]
                if stale_override_dates:
                    self.planner_repo.delete_daily_overrides(
                        prev_period.year, prev_period.month, stale_override_dates
                    )
            trimmed_prev_payload = {
                "year": trimmed_prev.year,
                "month": trimmed_prev.month,
                "value": f"{trimmed_prev.year:04d}-{trimmed_prev.month:02d}",
                "start_date": prev_start.isoformat(),
                "end_date": prev_new_end.isoformat(),
                "active_days": prev_active_days,
                "label": format_period_range_short(prev_start, prev_new_end),
            }

        base_cfg = prev_period if (copy_previous_plan and prev_period is not None) else None
        new_period = self.save_budget_period(
            year=target_year,
            month=target_month,
            monthly_budget=to_money_number(resolved_monthly_d),
            default_daily_budget=to_money_number(resolved_daily_d),
            savings_percentage=base_cfg.savings_percentage if base_cfg is not None else 80,
            reward_percentage=base_cfg.reward_percentage if base_cfg is not None else 10,
            next_month_buffer_percentage=(
                base_cfg.next_month_buffer_percentage if base_cfg is not None else 10
            ),
            maximum_reward=(
                to_money_number(base_cfg.maximum_reward) if base_cfg is not None else 100_000
            ),
            rollover_release_percentage=(
                base_cfg.rollover_release_percentage if base_cfg is not None else 100
            ),
            max_daily_rollover_cap=(
                base_cfg.max_daily_rollover_cap if base_cfg is not None else None
            ),
            protected_savings_buffer=(
                to_money_number(base_cfg.protected_savings_buffer) if base_cfg is not None else 0
            ),
            funding_mode=base_cfg.funding_mode if base_cfg is not None else "manual",
            effective_start_date=clean_start,
            effective_end_date=clean_end,
            skip_overlap_check=True,
        )

        if copy_previous_plan and prev_period is not None and self.planner_repo is not None:
            prev_allocs = self.planner_repo.list_allocations(prev_period.year, prev_period.month)
            new_allocs: list[BudgetAllocation] = []
            daily_allocs: list[BudgetAllocation] = []
            total_pct = 0
            for al in prev_allocs:
                cat = self.category_repo.get_by_id(al.category_id)
                if cat is None or not cat.is_active:
                    continue
                cat_scope = "special" if getattr(cat, "budget_scope", "daily") == "special" else "daily"
                if cat_scope == "special":
                    amt_d = to_money_decimal(al.allocated_amount)
                    if amt_d > Decimal("0.00"):
                        new_allocs.append(
                            BudgetAllocation(
                                id=None,
                                year=target_year,
                                month=target_month,
                                category_id=al.category_id,
                                percentage=0,
                                allocated_amount=to_money_number(amt_d),
                            )
                        )
                else:
                    pct = int(al.percentage)
                    if pct <= 0:
                        continue
                    total_pct += pct
                    if is_whole_monthly:
                        alloc_amt: MoneyAmount = (int(resolved_monthly_d) * pct) // 100
                    else:
                        alloc_amt = to_money_number(
                            (resolved_monthly_d * Decimal(pct)) / Decimal(100)
                        )
                    obj = BudgetAllocation(
                        id=None,
                        year=target_year,
                        month=target_month,
                        category_id=al.category_id,
                        percentage=pct,
                        allocated_amount=alloc_amt,
                    )
                    daily_allocs.append(obj)
                    new_allocs.append(obj)

            if total_pct == 100 and daily_allocs:
                alloc_sum_d = sum(
                    (to_money_decimal(a.allocated_amount) for a in daily_allocs),
                    Decimal("0.00"),
                )
                diff_d = resolved_monthly_d - alloc_sum_d
                if diff_d > Decimal("0.00"):
                    largest = max(daily_allocs, key=lambda a: a.percentage)
                    largest.allocated_amount = to_money_number(
                        to_money_decimal(largest.allocated_amount) + diff_d
                    )
            if new_allocs:
                self.planner_repo.replace_allocations(target_year, target_month, new_allocs)

            prev_sources = self.planner_repo.list_funding_sources(
                prev_period.year, prev_period.month
            )
            new_sources: list[BudgetFundingSource] = []
            for src in prev_sources:
                if src.percentage <= 0:
                    continue
                if self.account_repo is not None:
                    acc = self.account_repo.get_by_id(src.account_id)
                    if acc is None or not acc.is_active:
                        continue
                new_sources.append(
                    BudgetFundingSource(
                        id=None,
                        year=target_year,
                        month=target_month,
                        account_id=src.account_id,
                        percentage=src.percentage,
                        drawn_amount=src.drawn_amount,
                    )
                )
            if new_sources:
                self.planner_repo.replace_funding_sources(target_year, target_month, new_sources)

        return {
            "period": new_period,
            "trimmed_previous_period": trimmed_prev_payload,
            "year": target_year,
            "month": target_month,
            "value": f"{target_year:04d}-{target_month:02d}",
            "label": format_period_range_short(clean_start, clean_end),
            "range_label": format_period_range_full(clean_start, clean_end),
            "start_date": clean_start.isoformat(),
            "end_date": clean_end.isoformat(),
            "active_days": active_days,
        }

    def close_budget_period(
        self,
        year: int,
        month: int,
        *,
        confirmed: bool,
        as_of_date: date | None = None,
    ) -> BudgetPeriod:
        """Menutup dan mengonfirmasi periode bulan yang sudah selesai melalui service layer.

        Aturan:
        - Hanya periode yang sudah selesai (`period_status == "past"`) yang boleh ditutup.
        - Periode berjalan dan masa depan ditolak.
        - Pengguna wajib memberikan konfirmasi eksplisit bahwa seluruh transaksi sudah dicatat.
        """
        if not confirmed:
            raise ValidationError(
                'Konfirmasi wajib dicentang: "Saya mengonfirmasi bahwa seluruh transaksi untuk periode ini sudah dicatat."'
            )

        existing = self.period_repo.get_by_year_month(year, month)
        ref_date = as_of_date or get_today_wib()
        _, period_status = resolve_elapsed_days(
            year,
            month,
            ref_date,
            effective_start_date=existing.effective_start_date if existing is not None else None,
            effective_end_date=existing.effective_end_date if existing is not None else None,
        )
        if period_status == "current":
            raise ValidationError(
                f"Periode {format_month_year(year, month)} masih berjalan dan belum dapat ditutup sebelum bulan berakhir."
            )
        if period_status == "future":
            raise ValidationError(
                f"Periode {format_month_year(year, month)} berada di masa depan dan tidak dapat ditutup."
            )

        if existing is None:
            default_period, _ = self.get_or_default_budget_period(year, month)
            existing = self.period_repo.upsert(default_period)

        if existing.period_closed:
            return existing

        closed_timestamp = datetime.now(timezone.utc)
        return self.period_repo.set_period_closed(
            year,
            month,
            period_closed=True,
            closed_at=closed_timestamp,
        )

    def reopen_budget_period(self, year: int, month: int) -> BudgetPeriod:
        """Membuka kembali periode yang sudah ditutup sehingga transaksi dapat diubah dan reward terkunci ulang."""
        existing = self.period_repo.get_by_year_month(year, month)
        if existing is None:
            raise ValidationError(
                f"Periode {format_month_year(year, month)} belum tersimpan sehingga tidak perlu dibuka kembali."
            )
        if not existing.period_closed:
            return existing
        return self.period_repo.set_period_closed(
            year,
            month,
            period_closed=False,
            closed_at=None,
        )

    def delete_budget_period(self, year: int, month: int) -> bool:
        """Menghapus target budget periode tertentu selama periode tersebut belum ditutup."""
        existing = self.period_repo.get_by_year_month(year, month)
        if existing is None:
            raise ValidationError(
                f"Target budget {format_month_year(year, month)} belum tersimpan."
            )
        self._assert_period_is_open(year, month, "menghapus target budget")
        return self.period_repo.delete(year, month)

    # ------------------------------------------------------------------
    # Categories
    # ------------------------------------------------------------------
    def get_deleted_categories(self) -> set[str]:
        """Mengembalikan himpunan lowercase nama kategori yang sengaja dihapus pengguna."""
        setting = self.settings_repo.get("deleted_categories")
        if setting is None or not str(setting.value or "").strip():
            return set()
        try:
            parsed = json.loads(setting.value)
        except (ValueError, TypeError):
            return set()
        if not isinstance(parsed, list):
            return set()
        return {str(item).strip().lower() for item in parsed if str(item).strip()}

    def save_deleted_categories(self, names: set[str] | list[str]) -> list[str]:
        """Menyimpan daftar hitam nama kategori terhapus sebagai JSON array lowercase."""
        normalized = sorted({str(item).strip().lower() for item in names if str(item).strip()})
        self.settings_repo.upsert(
            "deleted_categories",
            json.dumps(normalized, ensure_ascii=False),
            description="Daftar nama kategori terhapus agar tidak dibuat ulang otomatis.",
        )
        return normalized

    def get_dismissed_data_check_hints(self) -> list[str]:
        """Mengembalikan daftar kunci peringatan Perlu Dicek yang sudah dikonfirmasi benar."""
        setting = self.settings_repo.get("dismissed_data_check_hints")
        if setting is None or not str(setting.value or "").strip():
            return []
        try:
            parsed = json.loads(setting.value)
        except (ValueError, TypeError):
            return []
        if not isinstance(parsed, list):
            return []
        cleaned = [str(item).strip() for item in parsed if str(item).strip()]
        return list(dict.fromkeys(cleaned))[-200:]

    def save_dismissed_data_check_hints(self, hint_keys: list[str] | set[str]) -> list[str]:
        """Menyimpan daftar unik kunci peringatan Perlu Dicek (maksimal 200 terbaru)."""
        cleaned = [str(item).strip() for item in hint_keys if str(item).strip()]
        normalized = list(dict.fromkeys(cleaned))[-200:]
        self.settings_repo.upsert(
            "dismissed_data_check_hints",
            json.dumps(normalized, ensure_ascii=False),
            description="Daftar kunci peringatan Perlu Dicek yang sudah ditandai benar.",
        )
        return normalized

    def dismiss_data_check_hint(self, hint_key: str) -> list[str]:
        """Menandai satu peringatan Perlu Dicek sebagai sudah benar secara permanen."""
        clean_key = str(hint_key or "").strip()
        if not clean_key:
            raise ValidationError("Kunci peringatan tidak boleh kosong.")
        if len(clean_key) > 200:
            raise ValidationError("Kunci peringatan terlalu panjang.")
        current = self.get_dismissed_data_check_hints()
        if clean_key in current:
            return current
        current.append(clean_key)
        return self.save_dismissed_data_check_hints(current)

    def list_categories(self, *, active_only: bool = True) -> list[Category]:
        return self.category_repo.list_all(active_only=active_only)

    def create_category(self, name: str, *, budget_scope: str = "daily") -> Category:
        clean_name = validate_category_name(name)
        clean_scope = validate_category_budget_scope(budget_scope)
        existing = self.category_repo.get_by_name(clean_name)
        if existing is not None:
            raise ValidationError(f"Kategori '{clean_name}' sudah terdaftar.")
        created = self.category_repo.create(
            clean_name,
            transaction_type="expense",
            budget_scope=clean_scope,
        )
        deleted_set = self.get_deleted_categories()
        lower_name = clean_name.strip().lower()
        if lower_name in deleted_set:
            deleted_set.discard(lower_name)
            self.save_deleted_categories(deleted_set)
        return created

    def update_category(
        self,
        category_id: int,
        *,
        name: str | None = None,
        is_active: bool | None = None,
        budget_scope: str | None = None,
    ) -> Category:
        """Memperbarui nama, status aktif, dan tipe budget kategori pengeluaran."""
        existing = self.category_repo.get_by_id(category_id)
        if existing is None:
            raise ValidationError("Kategori tidak ditemukan.")
        clean_name = existing.name if name is None else validate_category_name(name)
        by_name = self.category_repo.get_by_name(clean_name)
        if by_name is not None and by_name.id != category_id:
            raise ValidationError(f"Nama kategori '{clean_name}' sudah dipakai kategori lain.")
        resolved_active = existing.is_active if is_active is None else bool(is_active)
        resolved_scope = (
            existing.budget_scope
            if budget_scope is None
            else validate_category_budget_scope(budget_scope)
        )
        updated = self.category_repo.update(
            category_id,
            name=clean_name,
            is_active=resolved_active,
            budget_scope=resolved_scope,
        )
        deleted_set = self.get_deleted_categories()
        lower_name = clean_name.strip().lower()
        if lower_name in deleted_set:
            deleted_set.discard(lower_name)
            self.save_deleted_categories(deleted_set)
        return updated

    def delete_category(self, category_id: int) -> bool:
        """Menghapus kategori permanen jika belum dipakai di transaksi mana pun."""
        existing = self.category_repo.get_by_id(category_id)
        if existing is None:
            raise ValidationError("Kategori tidak ditemukan.")
        usage = self.category_repo.count_usage(category_id)
        if usage > 0:
            raise ValidationError(
                f"Kategori '{existing.name}' masih dipakai pada {usage} transaksi. "
                "Nonaktifkan saja agar riwayat transaksi tetap aman."
            )
        deleted = self.category_repo.delete(category_id)
        if deleted:
            deleted_set = self.get_deleted_categories()
            deleted_set.add(existing.name.strip().lower())
            self.save_deleted_categories(deleted_set)
        return deleted

    def get_sandbox_mode(self) -> str:
        """Mengembalikan mode sandbox aktif ('clean' atau 'demo')."""
        setting = self.settings_repo.get("sandbox_mode")
        if setting is not None and setting.value in ("clean", "demo"):
            return setting.value
        return "demo"

    def set_sandbox_mode(self, mode: str) -> None:
        """Menyimpan mode sandbox ('clean' agar tidak isi otomatis, atau 'demo')."""
        if mode not in ("clean", "demo"):
            raise ValidationError("Mode sandbox harus 'clean' atau 'demo'.")
        self.settings_repo.upsert(
            "sandbox_mode",
            mode,
            description="Status data awal: 'clean' (mulai dari 0) atau 'demo' (data contoh).",
        )

    # ------------------------------------------------------------------
    # Pos Terkunci Non-Operasional (Tabungan/Buffer, Kewajiban, Lainnya)
    # ------------------------------------------------------------------
    def _require_locked_pocket_repo(self) -> LockedPocketRepository:
        if self.locked_pocket_repo is None:
            raise RuntimeError("Repository Pos Terkunci belum dikonfigurasi pada BudgetControlService.")
        return self.locked_pocket_repo

    def list_locked_pockets(self, *, active_only: bool = True) -> list[LockedPocket]:
        if self.locked_pocket_repo is None:
            return []
        return self.locked_pocket_repo.list_all(active_only=active_only)

    def get_locked_pocket(self, pocket_id: int) -> LockedPocket | None:
        if self.locked_pocket_repo is None:
            return None
        return self.locked_pocket_repo.get_by_id(pocket_id)

    def create_locked_pocket(
        self,
        *,
        name: str,
        pocket_type: str = "savings_buffer",
        allocated_amount: MoneyAmount = 0,
        account_id: int | None = None,
        notes: str = "",
        is_active: bool = True,
    ) -> LockedPocket:
        """Membuat Pos Terkunci baru tanpa mengubah saldo asli rekening m-Banking."""
        repo = self._require_locked_pocket_repo()
        validated = validate_locked_pocket_input(
            name=name,
            pocket_type=pocket_type,
            allocated_amount=allocated_amount,
            account_id=account_id,
            notes=notes,
            is_active=is_active,
        )
        if validated["account_id"] is not None:
            if self.account_repo is None or self.account_repo.get_by_id(validated["account_id"]) is None:
                raise ValidationError("Rekening acuan Pos Terkunci tidak ditemukan.")
        return repo.create(LockedPocket(id=None, **validated))

    def update_locked_pocket(
        self,
        pocket_id: int,
        *,
        name: str,
        pocket_type: str = "savings_buffer",
        allocated_amount: MoneyAmount = 0,
        account_id: int | None = None,
        notes: str = "",
        is_active: bool = True,
    ) -> LockedPocket:
        repo = self._require_locked_pocket_repo()
        existing = repo.get_by_id(pocket_id)
        if existing is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        validated = validate_locked_pocket_input(
            name=name,
            pocket_type=pocket_type,
            allocated_amount=allocated_amount,
            account_id=account_id,
            notes=notes,
            is_active=is_active,
        )
        if validated["account_id"] is not None:
            if self.account_repo is None or self.account_repo.get_by_id(validated["account_id"]) is None:
                raise ValidationError("Rekening acuan Pos Terkunci tidak ditemukan.")
        return repo.update(LockedPocket(id=pocket_id, **validated))

    def delete_locked_pocket(self, pocket_id: int) -> bool:
        repo = self._require_locked_pocket_repo()
        existing = repo.get_by_id(pocket_id)
        if existing is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        if to_money_decimal(existing.spent_amount) > Decimal("0.00"):
            raise ValidationError(
                f"Pos Terkunci '{existing.name}' masih terhubung ke transaksi aktif. "
                "Nonaktifkan saja agar histori transaksi tetap rapi."
            )
        return repo.delete(pocket_id)

    def use_locked_pocket(
        self,
        pocket_id: int,
        *,
        amount: MoneyAmount,
        transaction_date: date | str | None = None,
        account_id: int | None = None,
        category_id: int | None = None,
        description: str = "",
    ) -> tuple[Transaction, LockedPocket]:
        """Mencatat pemakaian dana Pos Terkunci: memotong saldo dompet + sisa pos tanpa menyentuh budget harian."""
        repo = self._require_locked_pocket_repo()
        pocket = repo.get_by_id(pocket_id)
        if pocket is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        target_account_id = account_id if account_id is not None else pocket.account_id
        if target_account_id is None:
            raise ValidationError("Pilih dompet/rekening sumber dana untuk mencatat pemakaian Pos Terkunci.")
        cat_id = category_id if category_id is not None else self._resolve_default_expense_category_id()
        tx_date = (
            validate_date_value(transaction_date, "Tanggal pemakaian pos")
            if transaction_date is not None and str(transaction_date).strip()
            else get_today_wib()
        )
        desc = validate_description(description) or f"Pakai Pos Terkunci: {pocket.name}"
        tx = self.record_expense(
            transaction_date=tx_date,
            amount=amount,
            category_id=cat_id,
            description=desc[:200],
            is_reward=False,
            is_complete=True,
            account_id=target_account_id,
            locked_pocket_id=pocket_id,
        )
        updated_pocket = repo.get_by_id(pocket_id) or pocket
        return tx, updated_pocket

    def release_locked_pocket(self, pocket_id: int) -> dict[str, Any]:
        """Menutup Pos Terkunci dan mengembalikan sisa alokasi yang belum terpakai ke Dana Bebas Murni."""
        repo = self._require_locked_pocket_repo()
        existing = repo.get_by_id(pocket_id)
        if existing is None:
            raise LookupError("Pos Terkunci tidak ditemukan.")
        released_d = max(Decimal("0.00"), to_money_decimal(existing.remaining_amount))
        spent_d = max(Decimal("0.00"), to_money_decimal(existing.spent_amount))
        updated = repo.update(
            LockedPocket(
                id=pocket_id,
                name=existing.name,
                pocket_type=existing.pocket_type,
                allocated_amount=to_money_number(spent_d),
                account_id=existing.account_id,
                notes=existing.notes,
                is_active=False,
            )
        )
        return {
            "pocket": updated,
            "released_amount": to_money_number(released_d),
        }

    # ------------------------------------------------------------------
    # Kamus Keyword Otomatis & Ganti Kategori 1-Klik (Sesi 3)
    # ------------------------------------------------------------------
    def _require_keyword_repo(self) -> CategoryKeywordRepository:
        if self.keyword_repo is None:
            raise RuntimeError("Repository Kamus Keyword belum dikonfigurasi pada BudgetControlService.")
        return self.keyword_repo

    def list_category_keywords(self) -> list[CategoryKeyword]:
        """Mengembalikan seluruh aturan Kamus Keyword tersimpan."""
        if self.keyword_repo is None:
            return []
        return self.keyword_repo.list_all()

    def save_category_keyword(self, keyword: str, category_id: int) -> CategoryKeyword:
        """Menyimpan atau memperbarui aturan pemetaan kata kunci ke kategori."""
        repo = self._require_keyword_repo()
        clean_kw = re.sub(r"\s+", " ", str(keyword or "").strip().lower())
        if len(clean_kw) < 2:
            raise ValidationError("Kata kunci minimal terdiri dari 2 karakter.")
        if len(clean_kw) > 60:
            raise ValidationError("Kata kunci maksimal 60 karakter.")
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None:
            raise ValidationError("Kategori tujuan tidak ditemukan.")
        return repo.upsert(clean_kw, int(category_id))

    def delete_category_keyword(self, keyword_id: int) -> bool:
        """Menghapus satu aturan Kamus Keyword berdasarkan ID."""
        repo = self._require_keyword_repo()
        return repo.delete(int(keyword_id))

    _HISTORY_AND_LEARN_STOPWORDS: frozenset[str] = frozenset(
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
    _GENERIC_LEARN_DESCRIPTIONS: frozenset[str] = frozenset(
        {
            "pengeluaran harian",
            "pengeluaran reward",
            "lainnya",
            "pengeluaran",
            "transaksi",
            "belanja",
            "transfer antar-akun",
        }
    )
    _COMPOUND_HEAD_WORDS: frozenset[str] = frozenset(
        {
            "kopi",
            "makan",
            "minum",
            "nasi",
            "mie",
            "ayam",
            "es",
            "teh",
            "soto",
            "bakso",
            "sate",
            "tiket",
            "baju",
            "sepatu",
            "obat",
            "tagihan",
            "iuran",
            "sewa",
            "kado",
            "hadiah",
            "paket",
            "langganan",
            "service",
            "servis",
        }
    )
    _AUTO_BANK_SKIP_PHRASES: tuple[str, ...] = (
        "biaya admin",
        "pajak bunga",
        "bunga bank",
        "bunga tabungan",
    )

    @classmethod
    def _extract_clean_learning_tokens(cls, description: str) -> list[str]:
        raw_tokens = re.findall(r"[a-z0-9][a-z0-9\-']{1,}", str(description or "").strip().lower())
        tokens: list[str] = []
        for token in raw_tokens:
            clean = token.strip("-'")
            if len(clean) < 3 or clean.isdigit() or clean in cls._HISTORY_AND_LEARN_STOPWORDS:
                continue
            if re.fullmatch(r"\d+(?:k|rb|ribu|jt|juta|m)", clean):
                continue
            tokens.append(clean)
        return tokens

    @staticmethod
    def extract_suggested_keyword(description: str) -> str | None:
        """Mengekstrak kata kunci merchant/item utama dari deskripsi transaksi."""
        tokens = BudgetCoreMixin._extract_clean_learning_tokens(description)
        if not tokens:
            return None
        return tokens[0][:40]

    def get_category_history_signals(self, limit: int = 300) -> dict[str, dict[int, int]]:
        """Membangun peta token/bigram deskripsi transaksi aktif terbaru ke frekuensi kategori."""
        safe_limit = max(1, int(limit))
        recent = self.transaction_repo.list_recent(limit=safe_limit)
        signals: dict[str, dict[int, int]] = {}
        for tx in recent:
            if (
                tx.deleted_at is not None
                or tx.transaction_type != "expense"
                or tx.category_id is None
            ):
                continue
            desc = re.sub(r"\s+", " ", str(tx.description or "").strip().lower())
            if not desc or desc in self._GENERIC_LEARN_DESCRIPTIONS:
                continue
            cid = int(tx.category_id)
            tokens = self._extract_clean_learning_tokens(desc)
            if not tokens:
                continue
            keys = set(tokens)
            for i in range(min(len(tokens) - 1, 4)):
                keys.add(f"{tokens[i]} {tokens[i + 1]}")
            for key in keys:
                bucket = signals.setdefault(key, {})
                bucket[cid] = bucket.get(cid, 0) + 1
        return signals

    @staticmethod
    def _is_covered_by_builtin_category_keywords(candidate: str, category_name: str) -> bool:
        """Cek apakah kandidat keyword sudah tercakup oleh daftar kata kunci bawaan kategori."""
        from services.smart_parser import CATEGORY_KEYWORDS

        target_name = category_name.strip().lower()
        padded = f" {candidate.strip().lower()} "
        for builtin_cat_name, keywords in CATEGORY_KEYWORDS:
            if builtin_cat_name.strip().lower() != target_name:
                continue
            for kw in keywords:
                kw_lower = kw.strip().lower()
                if not kw_lower:
                    continue
                if " " in kw_lower:
                    if kw_lower in padded:
                        return True
                elif re.search(rf"\b{re.escape(kw_lower)}\b", padded):
                    return True
        return False

    def learn_category_keyword_from_transaction(self, description: str, category_id: int) -> bool:
        """Menyimpan kata/frasa inti deskripsi ke Kamus Keyword secara idempoten."""
        if self.keyword_repo is None or category_id is None:
            return False
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None or not cat.is_active or cat.name.strip().lower() == "lainnya":
            return False
        desc = re.sub(r"\s+", " ", str(description or "").strip().lower())
        if not desc or desc in self._GENERIC_LEARN_DESCRIPTIONS:
            return False
        if any(phrase in desc for phrase in self._AUTO_BANK_SKIP_PHRASES):
            return False
        tokens = self._extract_clean_learning_tokens(desc)
        if not tokens:
            return False
        if len(tokens) >= 2 and tokens[0] in self._COMPOUND_HEAD_WORDS:
            candidate = f"{tokens[0]} {tokens[1]}"[:40]
        else:
            candidate = tokens[0][:40]
        if len(candidate) < 3:
            return False
        existing = self.keyword_repo.get_by_keyword(candidate)
        if existing is not None and int(existing.category_id) == int(category_id):
            return False
        if existing is None and self._is_covered_by_builtin_category_keywords(candidate, cat.name):
            from services.smart_parser import auto_categorize_description

            active_cats = self.category_repo.list_all(active_only=True)
            predicted_id, _ = auto_categorize_description(candidate, active_cats)
            if predicted_id == int(category_id):
                return False
        self.keyword_repo.upsert(candidate, int(category_id))
        return True

    def update_transaction_category(
        self,
        transaction_id: int,
        category_id: int,
    ) -> dict[str, Any]:
        """Mengubah kategori sebuah transaksi secara instan (1-klik) dan menawarkan saran keyword."""
        existing = self.transaction_repo.get_by_id(transaction_id, include_deleted=False)
        if existing is None:
            raise ValidationError("Transaksi tidak ditemukan atau sudah dihapus.")

        self._assert_date_period_is_open(
            existing.transaction_date, "mengubah kategori transaksi"
        )
        cat = self.category_repo.get_by_id(int(category_id))
        if cat is None:
            raise ValidationError("Kategori yang dipilih tidak ditemukan.")

        updated_model = Transaction(
            id=existing.id,
            transaction_date=existing.transaction_date,
            amount=existing.amount,
            category_id=int(category_id),
            category_name=cat.name,
            description=existing.description,
            is_reward=existing.is_reward,
            is_complete=existing.is_complete,
            transaction_type=existing.transaction_type,
            account_id=existing.account_id,
            idempotency_hash=existing.idempotency_hash,
            locked_pocket_id=existing.locked_pocket_id,
            locked_pocket_name=existing.locked_pocket_name,
            split_bill_id=existing.split_bill_id,
            deleted_at=existing.deleted_at,
        )
        saved = self.transaction_repo.update(updated_model)

        # Sinkronkan perubahan kategori ke induk Split Bill / Utang-Piutang tertaut
        if saved.split_bill_id is not None and self.split_bill_repo is not None:
            sb = self.split_bill_repo.get_by_id(saved.split_bill_id)
            if sb is not None and sb.category_id != int(category_id):
                self.split_bill_repo.update(
                    SplitBill(
                        id=sb.id,
                        transaction_date=sb.transaction_date,
                        merchant=sb.merchant,
                        category_id=int(category_id),
                        payer_type=sb.payer_type,
                        payer_name=sb.payer_name,
                        account_id=sb.account_id,
                        subtotal=sb.subtotal,
                        tax_amount=sb.tax_amount,
                        service_amount=sb.service_amount,
                        fee_amount=sb.fee_amount,
                        discount_amount=sb.discount_amount,
                        grand_total=sb.grand_total,
                        personal_share=sb.personal_share,
                        distribution_mode=sb.distribution_mode,
                        participants=list(sb.participants),
                        shares=list(sb.shares),
                        linked_transaction_id=sb.linked_transaction_id,
                        destination_account_info=sb.destination_account_info,
                        notes=sb.notes,
                        items=list(sb.items),
                    )
                )
        if self.reimbursement_repo is not None:
            for r in self.reimbursement_repo.list_all(include_deleted=False):
                if r.id is None:
                    continue
                is_linked = (
                    (saved.split_bill_id is not None and r.split_bill_id == saved.split_bill_id)
                    or r.linked_transaction_id == saved.id
                )
                if is_linked and r.category_id != int(category_id):
                    self.reimbursement_repo.update(
                        ReimbursementEntry(
                            id=r.id,
                            direction=r.direction,
                            transaction_date=r.transaction_date,
                            counterparty=r.counterparty,
                            description=r.description,
                            category_id=int(category_id),
                            total_amount=r.total_amount,
                            personal_share=r.personal_share,
                            reimbursable_amount=r.reimbursable_amount,
                            split_count=r.split_count,
                            account_id=r.account_id,
                            linked_transaction_id=r.linked_transaction_id,
                            status=r.status,
                            settlement_account_id=r.settlement_account_id,
                            settlement_date=r.settlement_date,
                            settled_at=r.settled_at,
                            paid_amount=r.paid_amount,
                            due_date=r.due_date,
                            debt_category=r.debt_category,
                            split_bill_id=r.split_bill_id,
                        )
                    )

        suggested_kw = self.extract_suggested_keyword(saved.description or "")
        if suggested_kw and self.keyword_repo is not None:
            existing_kw = self.keyword_repo.get_by_keyword(suggested_kw)
            if existing_kw is not None and int(existing_kw.category_id) == int(category_id):
                suggested_kw = None

        return {
            "transaction": saved,
            "category": cat,
            "suggested_keyword": suggested_kw,
        }
