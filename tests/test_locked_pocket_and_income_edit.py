"""Tes regresi Revisi A: Pos Terkunci saat ubah tanggal dan edit/hapus/pulihkan pemasukan."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """TestClient FastAPI terisolasi dengan SQLite sementara yang bersih."""
    db_file = tmp_path / "revisi_a_test.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PFA_DB_PATH", str(db_file))
    with TestClient(create_app()) as test_client:
        yield test_client


def _setup_period(client: TestClient, year: int, month: int) -> None:
    res = client.put(
        f"/api/settings/periods/{year}/{month}",
        json={
            "monthly_budget": 3_000_000,
            "default_daily_budget": 100_000,
        },
    )
    assert res.status_code == 200, res.text


def _create_account(client: TestClient, name: str, initial_balance: int) -> dict:
    res = client.post(
        "/api/wallets/accounts",
        json={"name": name, "account_type": "bank", "initial_balance": initial_balance},
    )
    assert res.status_code == 200, res.text
    return res.json()["account"]


def _get_category_id(client: TestClient) -> int:
    cats = client.get("/api/meta").json()["categories"]
    assert cats
    return int(cats[0]["id"])


def test_locked_pocket_preserved_when_changing_date_same_month_and_cross_month(client: TestClient) -> None:
    """Memindahkan tanggal transaksi Pos Terkunci (sama bulan / beda bulan, sertakan / hilangkan field) tetap menjaga aturan."""
    _setup_period(client, 2026, 11)
    _setup_period(client, 2026, 12)
    bca = _create_account(client, "Bank BCA", 5_000_000)
    cat_id = _get_category_id(client)

    pocket = client.post(
        "/api/locked-pockets",
        json={
            "name": "Kos Bulanan",
            "pocket_type": "routine_obligation",
            "allocated_amount": 1_500_000,
            "account_id": bca["id"],
        },
    ).json()["item"]

    created = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-11-05",
            "amount": 1_000_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "locked_pocket_id": pocket["id"],
            "description": "DP Kos",
        },
    )
    assert created.status_code == 200, created.text
    tx_id = created.json()["transaction"]["id"]

    # Uji A: ubah tanggal ke hari lain di bulan yang sama dengan menyertakan locked_pocket_id
    upd_a = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": "2026-11-18",
            "amount": 1_000_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "locked_pocket_id": pocket["id"],
            "description": "DP Kos pindah tgl 18",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_a.status_code == 200, upd_a.text
    assert upd_a.json()["transaction"]["locked_pocket_id"] == pocket["id"]

    day_old = client.get("/api/calendar/day?date=2026-11-05&year=2026&month=11&as_of_date=2026-11-25").json()
    day_new = client.get("/api/calendar/day?date=2026-11-18&year=2026&month=11&as_of_date=2026-11-25").json()
    assert day_old["day_summary"]["actual_today"] == 0
    assert day_old["day_summary"]["locked_pocket_spending_today"] == 0
    assert day_new["day_summary"]["actual_today"] == 0
    assert day_new["day_summary"]["locked_pocket_spending_today"] == 1_000_000

    pockets_a = client.get("/api/locked-pockets?active_only=false").json()["items"]
    kos_a = next(p for p in pockets_a if p["id"] == pocket["id"])
    assert kos_a["spent_amount"] == 1_000_000
    assert kos_a["remaining_amount"] == 500_000

    # Uji B: ubah tanggal ke hari lain di bulan yang sama TANPA mengirim field locked_pocket_id
    upd_b = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": "2026-11-22",
            "amount": 1_000_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "description": "DP Kos pindah tgl 22",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_b.status_code == 200, upd_b.text
    assert upd_b.json()["transaction"]["locked_pocket_id"] == pocket["id"]

    day_b = client.get("/api/calendar/day?date=2026-11-22&year=2026&month=11&as_of_date=2026-11-25").json()
    assert day_b["day_summary"]["actual_today"] == 0
    assert day_b["day_summary"]["locked_pocket_spending_today"] == 1_000_000

    # Cek metadata mutasi rekening membawa locked_pocket_id dan locked_pocket_name
    muts = client.get(f"/api/wallets/accounts/{bca['id']}/mutations?year=2026&month=11&as_of_date=2026-11-25").json()
    tx_mut = next(m for m in muts["mutations"] if m["entity_type"] == "transaction" and m["entity_id"] == tx_id)
    assert tx_mut["locked_pocket_id"] == pocket["id"]
    assert tx_mut["locked_pocket_name"] == "Kos Bulanan"
    assert tx_mut["account_id"] == bca["id"]
    assert tx_mut["amount"] == 1_000_000
    assert tx_mut["is_reward"] is False
    assert tx_mut["is_complete"] is True

    # Uji C: pindah ke bulan berbeda (Desember 2026) tanpa field lalu dengan field
    upd_c1 = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": "2026-12-03",
            "amount": 1_000_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "description": "DP Kos geser ke Des",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_c1.status_code == 200, upd_c1.text
    assert upd_c1.json()["transaction"]["locked_pocket_id"] == pocket["id"]

    upd_c2 = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": "2026-12-07",
            "amount": 1_000_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "locked_pocket_id": pocket["id"],
            "description": "DP Kos geser ke 7 Des",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_c2.status_code == 200, upd_c2.text
    assert upd_c2.json()["transaction"]["locked_pocket_id"] == pocket["id"]

    dash_nov = client.get("/api/dashboard?year=2026&month=11&as_of_date=2026-11-30").json()
    dash_dec = client.get("/api/dashboard?year=2026&month=12&as_of_date=2026-12-10").json()
    assert dash_nov["monthly_summary"]["core_budget_expense"] == 0
    assert dash_nov["monthly_summary"]["locked_pocket_expense"] == 0
    assert dash_dec["monthly_summary"]["core_budget_expense"] == 0
    assert dash_dec["monthly_summary"]["locked_pocket_expense"] == 1_000_000

    day_dec = client.get("/api/calendar/day?date=2026-12-07&year=2026&month=12&as_of_date=2026-12-10").json()
    assert day_dec["day_summary"]["actual_today"] == 0
    assert day_dec["day_summary"]["locked_pocket_spending_today"] == 1_000_000

    pockets_c = client.get("/api/locked-pockets?active_only=false").json()["items"]
    kos_c = next(p for p in pockets_c if p["id"] == pocket["id"])
    assert kos_c["spent_amount"] == 1_000_000
    assert kos_c["remaining_amount"] == 500_000


def test_locked_pocket_preserved_when_pocket_is_inactive_or_released(client: TestClient) -> None:
    """Setelah Pos Terkunci habis/dilepas (hilang dari meta.locked_pockets), ubah tanggal tetap mempertahankan ikatannya."""
    _setup_period(client, 2026, 11)
    _setup_period(client, 2026, 12)
    bca = _create_account(client, "Bank BCA", 2_000_000)
    cat_id = _get_category_id(client)

    pocket = client.post(
        "/api/locked-pockets",
        json={
            "name": "Dana Kado",
            "pocket_type": "other",
            "allocated_amount": 500_000,
            "account_id": bca["id"],
        },
    ).json()["item"]

    created = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-11-06",
            "amount": 500_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "locked_pocket_id": pocket["id"],
            "description": "Kado Ulang Tahun",
        },
    )
    assert created.status_code == 200, created.text
    tx_id = created.json()["transaction"]["id"]

    # Lepas / nonaktifkan pos agar tidak lagi muncul di meta.locked_pockets aktif
    rel = client.post(f"/api/locked-pockets/{pocket['id']}/release")
    assert rel.status_code == 200, rel.text
    meta = client.get("/api/meta?as_of_date=2026-11-25").json()
    assert meta["locked_pockets"] == []

    # Edit tanggal di bulan sama sambil menyertakan locked_pocket_id pos nonaktif
    upd_same = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": "2026-11-20",
            "amount": 500_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "locked_pocket_id": pocket["id"],
            "description": "Kado Ulang Tahun",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_same.status_code == 200, upd_same.text
    assert upd_same.json()["transaction"]["locked_pocket_id"] == pocket["id"]
    assert upd_same.json()["transaction"]["locked_pocket_name"] == "Dana Kado"

    # Edit tanggal ke bulan berikutnya sambil menghilangkan field locked_pocket_id
    upd_next = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": "2026-12-02",
            "amount": 500_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "description": "Kado Ulang Tahun geser Des",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert upd_next.status_code == 200, upd_next.text
    assert upd_next.json()["transaction"]["locked_pocket_id"] == pocket["id"]
    assert upd_next.json()["transaction"]["locked_pocket_name"] == "Dana Kado"

    day_old = client.get("/api/calendar/day?date=2026-11-06&year=2026&month=11&as_of_date=2026-11-25").json()
    day_new = client.get("/api/calendar/day?date=2026-12-02&year=2026&month=12&as_of_date=2026-12-10").json()
    assert day_old["day_summary"]["actual_today"] == 0
    assert day_new["day_summary"]["actual_today"] == 0
    assert day_new["day_summary"]["locked_pocket_spending_today"] == 500_000

    all_pockets = client.get("/api/locked-pockets?active_only=false").json()["items"]
    kado = next(p for p in all_pockets if p["id"] == pocket["id"])
    assert kado["is_active"] is False
    assert kado["spent_amount"] == 500_000


def test_locked_pocket_explicit_detach_with_null_works(client: TestClient) -> None:
    """Jika pengguna sengaja mengirim locked_pocket_id: null, transaksi dilepas ke budget harian."""
    _setup_period(client, 2026, 11)
    bca = _create_account(client, "Bank BCA", 2_000_000)
    cat_id = _get_category_id(client)

    pocket = client.post(
        "/api/locked-pockets",
        json={
            "name": "Dana Servis",
            "pocket_type": "other",
            "allocated_amount": 800_000,
            "account_id": bca["id"],
        },
    ).json()["item"]

    tx_id = client.post(
        "/api/transactions",
        json={
            "transaction_date": "2026-11-10",
            "amount": 300_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "locked_pocket_id": pocket["id"],
            "description": "Ganti Oli",
        },
    ).json()["transaction"]["id"]

    detach = client.put(
        f"/api/transactions/{tx_id}",
        json={
            "transaction_date": "2026-11-10",
            "amount": 300_000,
            "category_id": cat_id,
            "account_id": bca["id"],
            "locked_pocket_id": None,
            "description": "Ganti Oli masuk budget harian",
            "is_reward": False,
            "is_complete": True,
        },
    )
    assert detach.status_code == 200, detach.text
    assert detach.json()["transaction"]["locked_pocket_id"] is None

    day = client.get("/api/calendar/day?date=2026-11-10&year=2026&month=11&as_of_date=2026-11-15").json()
    assert day["day_summary"]["actual_today"] == 300_000
    assert day["day_summary"]["locked_pocket_spending_today"] == 0

    all_pockets = client.get("/api/locked-pockets?active_only=false").json()["items"]
    servis = next(p for p in all_pockets if p["id"] == pocket["id"])
    assert servis["spent_amount"] == 0
    assert servis["remaining_amount"] == 800_000


def test_income_edit_amount_custom_source_wallet_switch_and_cross_month(client: TestClient) -> None:
    """Edit pemasukan memperbarui nominal, sumber kustom, catatan, dompet lama/baru, dan pindah bulan."""
    _setup_period(client, 2026, 11)
    _setup_period(client, 2026, 12)
    bca = _create_account(client, "Bank BCA", 1_000_000)
    gopay = _create_account(client, "GoPay", 200_000)

    created = client.post(
        "/api/wallets/incomes",
        json={
            "account_id": bca["id"],
            "entry_date": "2026-11-10",
            "amount": 2_000_000,
            "source": "Gaji Bulanan",
            "notes": "Awal",
        },
    )
    assert created.status_code == 200, created.text
    inc_id = created.json()["income"]["id"]

    w_before = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-15").json()
    assert next(a for a in w_before["accounts"] if a["id"] == bca["id"])["current_balance"] == 3_000_000
    assert next(a for a in w_before["accounts"] if a["id"] == gopay["id"])["current_balance"] == 200_000

    upd = client.put(
        f"/api/wallets/incomes/{inc_id}",
        json={
            "account_id": gopay["id"],
            "entry_date": "2026-12-04",
            "amount": 2_500_000,
            "source": "Jual Kamera Bekas",
            "notes": "COD Bandung",
        },
    )
    assert upd.status_code == 200, upd.text
    inc_upd = upd.json()["income"]
    assert inc_upd["account_id"] == gopay["id"]
    assert inc_upd["entry_date"] == "2026-12-04"
    assert inc_upd["amount"] == 2_500_000
    assert inc_upd["source"] == "Jual Kamera Bekas"
    assert inc_upd["notes"] == "COD Bandung"

    w_nov = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-15").json()
    assert w_nov["incomes"] == []
    assert next(a for a in w_nov["accounts"] if a["id"] == bca["id"])["current_balance"] == 1_000_000
    assert next(a for a in w_nov["accounts"] if a["id"] == gopay["id"])["current_balance"] == 2_700_000

    w_dec = client.get("/api/wallets?year=2026&month=12&as_of_date=2026-12-10").json()
    assert len(w_dec["incomes"]) == 1
    assert w_dec["incomes"][0]["source"] == "Jual Kamera Bekas"
    assert w_dec["incomes"][0]["amount"] == 2_500_000

    day_dec = client.get("/api/calendar/day?date=2026-12-04&year=2026&month=12&as_of_date=2026-12-10").json()
    assert len(day_dec["incomes"]) == 1
    assert day_dec["incomes"][0]["source"] == "Jual Kamera Bekas"
    assert day_dec["incomes"][0]["amount"] == 2_500_000


def test_income_edit_blocked_when_source_or_target_period_closed(client: TestClient) -> None:
    """Edit pemasukan ditolak bila periode asal ataupun periode tujuan sudah ditutup."""
    _setup_period(client, 2026, 10)
    _setup_period(client, 2026, 11)
    bca = _create_account(client, "Bank BCA", 1_000_000)

    oct_inc_id = client.post(
        "/api/wallets/incomes",
        json={
            "account_id": bca["id"],
            "entry_date": "2026-10-15",
            "amount": 500_000,
            "source": "Bonus Oktober",
            "notes": "",
        },
    ).json()["income"]["id"]

    nov_inc_id = client.post(
        "/api/wallets/incomes",
        json={
            "account_id": bca["id"],
            "entry_date": "2026-11-12",
            "amount": 600_000,
            "source": "Freelance November",
            "notes": "",
        },
    ).json()["income"]["id"]

    close_res = client.post(
        "/api/periods/2026/10/close",
        json={"confirmed": True, "as_of_date": "2026-11-20"},
    )
    assert close_res.status_code == 200, close_res.text

    # Periode asal tertutup
    fail_source = client.put(
        f"/api/wallets/incomes/{oct_inc_id}",
        json={
            "account_id": bca["id"],
            "entry_date": "2026-10-16",
            "amount": 700_000,
            "source": "Bonus Oktober Edit",
            "notes": "",
        },
    )
    assert fail_source.status_code == 422

    # Periode tujuan tertutup
    fail_target = client.put(
        f"/api/wallets/incomes/{nov_inc_id}",
        json={
            "account_id": bca["id"],
            "entry_date": "2026-10-20",
            "amount": 600_000,
            "source": "Pindah ke Oktober",
            "notes": "",
        },
    )
    assert fail_target.status_code == 422

    # Saldo dan daftar November tidak berubah
    w_nov = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-20").json()
    assert next(a for a in w_nov["accounts"] if a["id"] == bca["id"])["current_balance"] == 2_100_000
    assert len(w_nov["incomes"]) == 1
    assert w_nov["incomes"][0]["id"] == nov_inc_id
    assert w_nov["incomes"][0]["entry_date"] == "2026-11-12"


def test_income_delete_and_restore_recalculates_wallet_balance(client: TestClient) -> None:
    """Hapus dan pulihkan pemasukan menghitung ulang saldo dompet dengan tepat."""
    _setup_period(client, 2026, 11)
    bca = _create_account(client, "Bank BCA", 1_000_000)

    inc_id = client.post(
        "/api/wallets/incomes",
        json={
            "account_id": bca["id"],
            "entry_date": "2026-11-14",
            "amount": 750_000,
            "source": "Cashback",
            "notes": "Promo",
        },
    ).json()["income"]["id"]

    w_after_create = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-15").json()
    assert next(a for a in w_after_create["accounts"] if a["id"] == bca["id"])["current_balance"] == 1_750_000

    del_res = client.delete(f"/api/wallets/incomes/{inc_id}")
    assert del_res.status_code == 200, del_res.text
    w_after_del = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-15").json()
    assert next(a for a in w_after_del["accounts"] if a["id"] == bca["id"])["current_balance"] == 1_000_000

    rest_res = client.post(f"/api/wallets/incomes/{inc_id}/restore")
    assert rest_res.status_code == 200, rest_res.text
    w_after_rest = client.get("/api/wallets?year=2026&month=11&as_of_date=2026-11-15").json()
    assert next(a for a in w_after_rest["accounts"] if a["id"] == bca["id"])["current_balance"] == 1_750_000
