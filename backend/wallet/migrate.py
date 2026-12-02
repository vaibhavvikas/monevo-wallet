from contextlib import closing
from importlib.resources import files
import os
from pathlib import Path
import sqlite3

MIGRATIONS = ("00001_initial.sql",)


def database_path() -> Path:
    return Path(os.environ.get("WALLET_DB_PATH", "wallet-data/wallet.sqlite3"))


def schema_version(connection: sqlite3.Connection) -> int:
    return connection.execute("PRAGMA user_version").fetchone()[0]


def schema(connection: sqlite3.Connection) -> dict[str, str]:
    rows = connection.execute(
        "SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
    )
    return {name: " ".join(sql.split()) for name, sql in rows}


def apply_sql(connection: sqlite3.Connection, migration: str) -> None:
    # Execute each statement inside the caller's transaction.
    # sqlite3.executescript would implicitly commit it in legacy transaction mode.
    script = files("wallet").joinpath("migrations", migration).read_text(encoding="utf-8")
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            connection.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError(f"Incomplete SQL statement in {migration}")


def migrate(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            version = schema_version(connection)
            if version > len(MIGRATIONS):
                raise RuntimeError(f"Database schema version {version} is newer than this app.")

            if version == 0 and (existing := schema(connection)):
                with closing(sqlite3.connect(":memory:")) as reference:
                    apply_sql(reference, MIGRATIONS[0])
                    if existing != schema(reference):
                        raise RuntimeError("Unversioned database does not match the initial wallet schema.")
                connection.execute("PRAGMA user_version = 1")
                version = 1

            for number in range(version + 1, len(MIGRATIONS) + 1):
                apply_sql(connection, MIGRATIONS[number - 1])
                connection.execute(f"PRAGMA user_version = {number}")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise

        connection.execute("PRAGMA journal_mode = WAL")


def require_current_schema(path: Path) -> None:
    if path.is_file():
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
            version = schema_version(connection)
        if version == len(MIGRATIONS):
            return
        if version > len(MIGRATIONS):
            raise RuntimeError(f"Database schema version {version} is newer than this app.")
    raise RuntimeError("Wallet database requires migration. Run python -m wallet.migrate before startup.")


if __name__ == "__main__":
    migrate(database_path())
