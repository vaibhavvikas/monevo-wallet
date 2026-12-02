from contextlib import closing
import sqlite3

from fastapi.testclient import TestClient
import pytest

from wallet.api import create_app
from wallet.migrate import apply_sql, migrate, schema_version


@pytest.mark.parametrize("previous_version", [0, 1])
def test_migration_preserves_existing_wallet(tmp_path, previous_version):
    path = tmp_path / "wallet.db"
    account_id = "d0b78280-9025-47b2-a6f0-779dd4ade4b8"
    payload = '{"amount":250}'
    stored_reply = '{"id":"' + account_id + '","balance_paise":250}'
    with closing(sqlite3.connect(path)) as connection:
        apply_sql(connection, "00001_initial.sql")
        connection.execute("INSERT INTO accounts VALUES (?, ?)", (account_id, 250))
        connection.execute(
            "INSERT INTO idempotency VALUES (?, ?, ?, ?)",
            (f"deposits/{account_id}", "original-deposit", payload, stored_reply),
        )
        connection.execute(f"PRAGMA user_version = {previous_version}")
        connection.commit()

    migrate(path)
    migrate(path)
    with closing(sqlite3.connect(path)) as connection:
        assert schema_version(connection) == 1
        assert connection.execute("SELECT COUNT(*) FROM deposits").fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM transfers").fetchone() == (0,)
    with TestClient(create_app(path)) as client:
        response = client.post(
            f"/accounts/{account_id}/deposits",
            headers={"Idempotency-Key": "original-deposit"},
            json={"amount_paise": 250},
        )
        assert response.status_code == 200
        assert client.get(f"/accounts/{account_id}/balance").json()["balance_paise"] == 250


def test_unrecognized_schema_is_left_unversioned(tmp_path):
    path = tmp_path / "wallet.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE accounts (id TEXT PRIMARY KEY)")
    with pytest.raises(RuntimeError, match="does not match"):
        migrate(path)
    with closing(sqlite3.connect(path)) as connection:
        assert schema_version(connection) == 0


def test_app_requires_explicit_migration(tmp_path):
    path = tmp_path / "wallet.db"
    with pytest.raises(RuntimeError, match="requires migration"):
        with TestClient(create_app(path)):
            pass
    assert not path.exists()


def test_migration_refuses_newer_database(tmp_path):
    path = tmp_path / "wallet.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA user_version = 2")
    with pytest.raises(RuntimeError, match="newer than this app"):
        migrate(path)


def test_invalid_migration_rolls_back_schema(tmp_path, monkeypatch):
    import wallet.migrate as migrations

    path = tmp_path / "wallet.db"
    apply_sql = migrations.apply_sql

    def broken_migration(connection, filename):
        apply_sql(connection, filename)
        connection.execute("INVALID SQL")

    monkeypatch.setattr(migrations, "apply_sql", broken_migration)
    with pytest.raises(sqlite3.OperationalError):
        migrate(path)
    with closing(sqlite3.connect(path)) as connection:
        assert schema_version(connection) == 0
        assert migrations.schema(connection) == {}
