from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from wallet.api import create_app
from wallet.domain import Account, MAX_BALANCE, WalletError
from wallet.migrate import migrate
from wallet.storage import SQLiteAccountRepository


@pytest.fixture
def client(tmp_path):
    path = tmp_path / "wallet.db"
    migrate(path)
    with TestClient(create_app(path)) as client:
        yield client


def write_headers(key=None):
    return {"Idempotency-Key": key if key is not None else str(uuid4())}


def account(client, initial=0):
    result = client.post("/accounts", headers=write_headers())
    assert result.status_code == 201
    assert result.json()["balance_paise"] == 0
    account_id = result.json()["id"]
    if initial:
        assert client.post(f"/accounts/{account_id}/deposits", headers=write_headers(), json={"amount_paise": initial}).status_code == 200
    return account_id


def balance(client, account_id):
    return client.get(f"/accounts/{account_id}/balance").json()["balance_paise"]


def transfer(client, source, destination, amount, key=None):
    headers = write_headers(key)
    return client.post("/transfers", headers=headers, json={
        "from_account_id": source, "to_account_id": destination, "amount_paise": amount,
    })


def test_successful_transfer(client):
    source, destination = account(client, 1000), account(client, 200)
    result = transfer(client, source, destination, 300)
    assert result.status_code == 201
    assert result.json()["from_balance_paise"] == 700
    assert (balance(client, source), balance(client, destination)) == (700, 500)


def test_refused_transfer(client):
    source, destination = account(client, 1000), account(client, 200)
    result = transfer(client, source, destination, 1001)
    assert result.status_code == 409
    assert result.json()["code"] == "insufficient_funds"
    assert (balance(client, source), balance(client, destination)) == (1000, 200)


def test_concurrent_transfers_conserve_money(client, tmp_path):
    source, destination = account(client, 1000), account(client)
    barrier = Barrier(20, timeout=10)

    def move(_):
        barrier.wait()
        return transfer(client, source, destination, 100)

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(move, range(20)))

    assert sorted(result.status_code for result in results) == [201] * 10 + [409] * 10
    assert all(result.json()["code"] == "insufficient_funds" for result in results if result.status_code == 409)
    assert (balance(client, source), balance(client, destination)) == (0, 1000)
    with closing(sqlite3.connect(tmp_path / "wallet.db")) as connection:
        assert connection.execute("SELECT COUNT(*), SUM(amount_paise) FROM transfers").fetchone() == (10, 1000)


def test_concurrent_retry_and_conflicting_payload(client):
    source, destination = account(client, 1000), account(client)
    barrier = Barrier(2, timeout=10)

    def move(_):
        barrier.wait()
        return transfer(client, source, destination, 200, "same-transfer")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(move, range(2))

    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    conflict = transfer(client, source, destination, 300, "same-transfer")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "idempotency_conflict"
    assert (balance(client, source), balance(client, destination)) == (800, 200)


def test_create_and_deposit_replay_after_restart(tmp_path):
    path = tmp_path / "wallet.db"
    migrate(path)
    create_headers = {"Idempotency-Key": "create"}
    deposit_headers = {"Idempotency-Key": "credit"}
    with TestClient(create_app(path)) as before:
        created = before.post("/accounts", headers=create_headers)
        account_id = created.json()["id"]
        endpoint = f"/accounts/{account_id}/deposits"
        credited = before.post(endpoint, headers=deposit_headers, json={"amount_paise": 250})
        assert credited.status_code == 200
    with TestClient(create_app(path)) as after:
        assert after.post("/accounts", headers=create_headers).json() == created.json()
        assert after.post(endpoint, headers=deposit_headers, json={"amount_paise": 250}).json() == credited.json()
        assert balance(after, account_id) == 250
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT account_id, amount_paise FROM deposits").fetchall() == [
            (account_id, 250),
        ]


def test_rolls_back_debit_if_credit_write_fails(client, monkeypatch):
    source, destination = account(client, 500), account(client, 50)
    save = SQLiteAccountRepository.save

    def fail_second_write(repository, entry):
        if entry.id == destination:
            raise RuntimeError("simulated storage failure")
        save(repository, entry)

    monkeypatch.setattr(SQLiteAccountRepository, "save", fail_second_write)
    with pytest.raises(RuntimeError, match="simulated storage failure"):
        transfer(client, source, destination, 100, "failed")
    assert (balance(client, source), balance(client, destination)) == (500, 50)
    monkeypatch.setattr(SQLiteAccountRepository, "save", save)
    assert transfer(client, source, destination, 100, "failed").status_code == 201


@pytest.mark.parametrize("amount", [0, -1, 1.0, True, "1", MAX_BALANCE + 1])
def test_api_rejects_invalid_amount(client, amount):
    account_id = account(client)
    response = client.post(f"/accounts/{account_id}/deposits", headers=write_headers(), json={"amount_paise": amount})
    assert response.status_code == 422
    assert balance(client, account_id) == 0


def test_account_rules():
    entry = Account("example")
    entry.credit(MAX_BALANCE)
    with pytest.raises(WalletError, match="too large"):
        entry.credit(1)
    entry.debit(MAX_BALANCE)
    assert entry.balance_paise == 0
    with pytest.raises(WalletError, match="Insufficient funds"):
        entry.debit(1)


def test_missing_and_same_account(client):
    account_id = account(client)
    missing = "00000000-0000-0000-0000-000000000001"
    assert client.get(f"/accounts/{missing}/balance").status_code == 404
    assert transfer(client, account_id, missing, 1).status_code == 404
    assert transfer(client, account_id, account_id, 1).status_code == 422


def test_transfer_to_full_account_keeps_source_intact(client):
    source, destination = account(client, 1), account(client, MAX_BALANCE)
    result = transfer(client, source, destination, 1)
    assert result.status_code == 409
    assert result.json()["code"] == "balance_overflow"
    assert (balance(client, source), balance(client, destination)) == (1, MAX_BALANCE)


@pytest.mark.parametrize("key", [None, "", " "])
def test_writes_require_a_valid_idempotency_key(client, key):
    source, destination = account(client, 100), account(client)
    headers = {} if key is None else write_headers(key)
    writes = [
        ("/accounts", {}),
        (f"/accounts/{source}/deposits", {"amount_paise": 50}),
        ("/transfers", {
            "from_account_id": source, "to_account_id": destination, "amount_paise": 50,
        }),
    ]
    for path, body in writes:
        result = client.post(path, json=body, headers=headers)
        assert result.status_code == 422
        assert result.json()["detail"][0]["loc"] == ["header", "Idempotency-Key"]
    assert (balance(client, source), balance(client, destination)) == (100, 0)


def test_successful_operations_are_recorded_once(client, tmp_path):
    source, destination = account(client), account(client)
    endpoint = f"/accounts/{source}/deposits"
    headers = write_headers()
    deposited = client.post(endpoint, headers=headers, json={"amount_paise": 1000})
    assert deposited.status_code == 200
    assert client.post(endpoint, headers=headers, json={"amount_paise": 1000}).json() == deposited.json()
    key = str(uuid4())
    moved = transfer(client, source, destination, 300, key)
    assert moved.status_code == 201
    assert transfer(client, source, destination, 300, key).json() == moved.json()
    assert transfer(client, source, destination, 701).status_code == 409
    assert (balance(client, source), balance(client, destination)) == (700, 300)

    with closing(sqlite3.connect(tmp_path / "wallet.db")) as connection:
        assert connection.execute("SELECT account_id, amount_paise FROM deposits").fetchall() == [
            (source, 1000),
        ]
        assert connection.execute(
            "SELECT id, from_account_id, to_account_id, amount_paise FROM transfers"
        ).fetchall() == [(moved.json()["id"], source, destination, 300)]


def test_operation_record_rolls_back_if_idempotency_write_fails(client, tmp_path, monkeypatch):
    source, destination = account(client, 500), account(client)

    def fail(*_):
        raise RuntimeError("simulated idempotency write failure")

    monkeypatch.setattr(SQLiteAccountRepository, "remember", fail)
    with pytest.raises(RuntimeError, match="simulated idempotency write failure"):
        transfer(client, source, destination, 100)
    assert (balance(client, source), balance(client, destination)) == (500, 0)
    with closing(sqlite3.connect(tmp_path / "wallet.db")) as connection:
        assert connection.execute("SELECT COUNT(*) FROM transfers").fetchone() == (0,)


def test_deposit_rolls_back_if_idempotency_write_fails(client, tmp_path, monkeypatch):
    account_id = account(client)
    endpoint = f"/accounts/{account_id}/deposits"
    headers = write_headers()

    def fail(*_):
        raise RuntimeError("simulated idempotency write failure")

    with monkeypatch.context() as patch:
        patch.setattr(SQLiteAccountRepository, "remember", fail)
        with pytest.raises(RuntimeError, match="simulated idempotency write failure"):
            client.post(endpoint, headers=headers, json={"amount_paise": 250})

    assert balance(client, account_id) == 0
    with closing(sqlite3.connect(tmp_path / "wallet.db")) as connection:
        assert connection.execute("SELECT COUNT(*) FROM deposits").fetchone() == (0,)
    assert client.post(endpoint, headers=headers, json={"amount_paise": 250}).status_code == 200
    assert balance(client, account_id) == 250
