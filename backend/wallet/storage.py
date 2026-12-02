from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from wallet.domain import Account, WalletError
from wallet.service import Payload


class SQLiteAccountRepository:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def get(self, account_id: str) -> Account:
        row = self.connection.execute(
            "SELECT id, balance_paise FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        if row is None:
            raise WalletError("account_not_found", "Account not found.")
        return Account(*row)

    def save(self, account: Account) -> None:
        self.connection.execute(
            """INSERT INTO accounts VALUES (?, ?)
            ON CONFLICT (id) DO UPDATE SET balance_paise = excluded.balance_paise""",
            (account.id, account.balance_paise),
        )

    def record_deposit(self, deposit_id: str, account_id: str, amount: int) -> None:
        self.connection.execute(
            "INSERT INTO deposits (id, account_id, amount_paise) VALUES (?, ?, ?)",
            (deposit_id, account_id, amount),
        )

    def record_transfer(self, transfer_id: str, source_id: str, destination_id: str, amount: int) -> None:
        self.connection.execute(
            """INSERT INTO transfers (id, from_account_id, to_account_id, amount_paise)
            VALUES (?, ?, ?, ?)""",
            (transfer_id, source_id, destination_id, amount),
        )

    def replay(self, scope: str, key: str, fingerprint: str) -> Payload | None:
        row = self.connection.execute(
            "SELECT fingerprint, response FROM idempotency WHERE scope = ? AND key = ?",
            (scope, key),
        ).fetchone()
        if row is None:
            return None
        if row[0] != fingerprint:
            raise WalletError("idempotency_conflict", "This key belongs to a different request.")
        return json.loads(row[1])

    def remember(self, scope: str, key: str, fingerprint: str, result: Payload) -> None:
        self.connection.execute(
            "INSERT INTO idempotency VALUES (?, ?, ?, ?)",
            (scope, key, fingerprint, json.dumps(result)),
        )


class SQLiteUnitOfWork:
    def __init__(self, path: Path):
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(
            self.path, timeout=5, isolation_level=None,
            autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL,
        )

    @contextmanager
    def transaction(self, write: bool):
        with closing(self._connect()) as connection:
            try:
                connection.execute("PRAGMA foreign_keys = ON")
                if write:
                    connection.execute("PRAGMA synchronous = FULL")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield SQLiteAccountRepository(connection)
                connection.commit()
            except sqlite3.OperationalError as error:
                connection.rollback()
                code = error.sqlite_errorcode
                if (code & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise WalletError("database_busy", "Wallet busy. Try again.") from error
                raise
            except BaseException:
                connection.rollback()
                raise
