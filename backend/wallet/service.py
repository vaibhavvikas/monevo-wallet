from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import asdict
import json
from typing import Protocol
from uuid import uuid4

from wallet.domain import Account, WalletError

Payload = dict[str, str | int]


class WalletRepository(Protocol):
    def get(self, account_id: str) -> Account: ...
    def save(self, account: Account) -> None: ...
    def record_deposit(self, deposit_id: str, account_id: str, amount: int) -> None: ...
    def record_transfer(self, transfer_id: str, source_id: str, destination_id: str, amount: int) -> None: ...
    def replay(self, scope: str, key: str, fingerprint: str) -> Payload | None: ...
    def remember(self, scope: str, key: str, fingerprint: str, result: Payload) -> None: ...


class WalletService:
    def __init__(self, transaction: Callable[[bool], AbstractContextManager[WalletRepository]]):
        self.transaction = transaction

    def balance(self, account_id: str) -> Payload:
        with self.transaction(False) as repository:
            return asdict(repository.get(account_id))

    def create_account(self, key: str) -> Payload:
        def create(repository: WalletRepository) -> Payload:
            account = Account(str(uuid4()))
            repository.save(account)
            return asdict(account)

        return self._write("accounts", key, {}, create)

    def deposit(self, account_id: str, amount: int, key: str) -> Payload:
        def credit(repository: WalletRepository) -> Payload:
            account = repository.get(account_id)
            account.credit(amount)
            repository.save(account)
            repository.record_deposit(str(uuid4()), account_id, amount)
            return asdict(account)

        return self._write(f"deposits/{account_id}", key, {"amount": amount}, credit)

    def transfer(self, source_id: str, destination_id: str, amount: int, key: str) -> Payload:
        def move(repository: WalletRepository) -> Payload:
            if source_id == destination_id:
                raise WalletError("same_account", "Choose two different accounts.")
            source = repository.get(source_id)
            destination = repository.get(destination_id)
            source.debit(amount)
            destination.credit(amount)
            repository.save(source)
            repository.save(destination)
            transfer_id = str(uuid4())
            repository.record_transfer(transfer_id, source_id, destination_id, amount)
            return {
                "id": transfer_id,
                "from_balance_paise": source.balance_paise,
                "to_balance_paise": destination.balance_paise,
            }

        payload = {"source": source_id, "destination": destination_id, "amount": amount}
        return self._write("transfers", key, payload, move)

    def _write(
        self, scope: str, key: str, payload: Payload,
        operation: Callable[[WalletRepository], Payload],
    ) -> Payload:
        fingerprint = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        with self.transaction(True) as repository:
            replay = repository.replay(scope, key, fingerprint)
            if replay is not None:
                return replay

            result = operation(repository)
            repository.remember(scope, key, fingerprint, result)
            return result
