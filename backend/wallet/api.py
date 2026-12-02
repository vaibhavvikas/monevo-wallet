from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from wallet.domain import MAX_BALANCE, WalletError
from wallet.migrate import database_path, require_current_schema
from wallet.service import WalletService
from wallet.storage import SQLiteUnitOfWork

Amount = Annotated[int, Field(strict=True, gt=0, le=MAX_BALANCE)]
Key = Annotated[str, Header(
    alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"\S",
    description="Unique per operation. Reuse the same key when retrying.",
)]


class Deposit(BaseModel):
    amount_paise: Amount


class Transfer(Deposit):
    from_account_id: UUID
    to_account_id: UUID


class AccountResponse(BaseModel):
    id: UUID
    balance_paise: int


class TransferResponse(BaseModel):
    id: UUID
    from_balance_paise: int
    to_balance_paise: int


def create_app(database: Path | None = None) -> FastAPI:
    path = database if database is not None else database_path()
    storage = SQLiteUnitOfWork(path)
    wallet = WalletService(storage.transaction)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        require_current_schema(path)
        yield

    app = FastAPI(title="Monevo Wallet", lifespan=lifespan)

    @app.exception_handler(WalletError)
    async def wallet_error(_: Request, exc: WalletError):
        status = {
            "account_not_found": 404, "invalid_amount": 422, "same_account": 422,
            "database_busy": 503,
        }.get(exc.code, 409)
        headers = {"Retry-After": "1"} if status == 503 else None
        return JSONResponse({"code": exc.code, "message": str(exc)}, status, headers=headers)

    @app.post("/accounts", status_code=201, response_model=AccountResponse)
    def create_account(key: Key):
        return wallet.create_account(key)

    @app.get("/accounts/{account_id}/balance", response_model=AccountResponse)
    def balance(account_id: UUID):
        return wallet.balance(str(account_id))

    @app.post("/accounts/{account_id}/deposits", response_model=AccountResponse)
    def deposit(account_id: UUID, body: Deposit, key: Key):
        return wallet.deposit(str(account_id), body.amount_paise, key)

    @app.post("/transfers", status_code=201, response_model=TransferResponse)
    def transfer(body: Transfer, key: Key):
        return wallet.transfer(str(body.from_account_id), str(body.to_account_id), body.amount_paise, key)

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if (frontend / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(frontend / "index.html")

    return app


app = create_app()
