"""Tes struktur modular BudgetControlService dan paket services/mixins/."""

from __future__ import annotations

from pathlib import Path

from models.validators import ValidationError as ModelsValidationError
from services.budget_service import (
    BudgetControlService,
    ValidationError,
    _KEEP_EXISTING,
)
from services.mixins import (
    _KEEP_EXISTING as SHARED_KEEP_EXISTING,
    AnalyticsMixin,
    BudgetCoreMixin,
    DebtSplitMixin,
    PlannerDashboardMixin,
    RecurringMixin,
    TransactionLedgerMixin,
    WealthMixin,
)

EXPECTED_MIXINS = (
    BudgetCoreMixin,
    TransactionLedgerMixin,
    PlannerDashboardMixin,
    DebtSplitMixin,
    WealthMixin,
    RecurringMixin,
    AnalyticsMixin,
)

IGNORED_DUNDERS = {
    "__module__",
    "__doc__",
    "__dict__",
    "__weakref__",
    "__annotations__",
    "__firstlineno__",
    "__static_attributes__",
}


def test_budget_service_line_count_under_limit() -> None:
    root = Path(__file__).resolve().parents[1]
    service_file = root / "services" / "budget_service.py"
    line_count = len(service_file.read_text(encoding="utf-8").splitlines())
    assert line_count < 400, f"services/budget_service.py terlalu panjang: {line_count} baris"


def test_all_seven_mixins_present_without_method_conflicts() -> None:
    mro = BudgetControlService.__mro__
    for mixin in EXPECTED_MIXINS:
        assert mixin in mro, f"{mixin.__name__} tidak ditemukan pada MRO BudgetControlService"

    seen: dict[str, str] = {}
    for cls in (BudgetControlService, *EXPECTED_MIXINS):
        for name in cls.__dict__:
            if name in IGNORED_DUNDERS:
                continue
            assert name not in seen, (
                f"Konflik nama method '{name}' antara {seen[name]} dan {cls.__name__}"
            )
            seen[name] = cls.__name__


def test_core_domain_methods_accessible_on_service() -> None:
    required_methods = (
        # BudgetCoreMixin
        "start_new_period",
        "list_locked_pockets",
        "list_category_keywords",
        # TransactionLedgerMixin
        "record_expense",
        "create_account",
        "run_account_automation",
        # PlannerDashboardMixin
        "get_dashboard_snapshot",
        "save_budget_planner",
        # DebtSplitMixin
        "list_reimbursements",
        "create_split_bill",
        # WealthMixin
        "get_wealth_overview",
        "create_financial_goal",
        # RecurringMixin
        "list_recurring_templates",
        "get_recurring_status",
        # AnalyticsMixin
        "get_category_detail",
        "get_category_analytics",
        # BudgetControlService factory methods
        "from_sqlite",
        "from_database_url",
        "from_env",
    )
    for method_name in required_methods:
        assert hasattr(BudgetControlService, method_name), (
            f"Method '{method_name}' hilang dari BudgetControlService"
        )


def test_backward_compatible_reexports() -> None:
    assert _KEEP_EXISTING is SHARED_KEEP_EXISTING
    assert ValidationError is ModelsValidationError


def test_service_and_mixins_free_of_em_en_dashes() -> None:
    root = Path(__file__).resolve().parents[1]
    targets = [root / "services" / "budget_service.py"]
    targets.extend(sorted((root / "services" / "mixins").glob("*.py")))
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert "\u2013" not in text, f"En-dash ditemukan di {path.relative_to(root)}"
        assert "\u2014" not in text, f"Em-dash ditemukan di {path.relative_to(root)}"
