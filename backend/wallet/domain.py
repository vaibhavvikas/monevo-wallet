from dataclasses import dataclass

MAX_BALANCE = 2**63 - 1


class WalletError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Account:
    id: str
    balance_paise: int = 0

    def credit(self, amount: int) -> None:
        self.validate_amount(amount)
        if amount > MAX_BALANCE - self.balance_paise:
            raise WalletError("balance_overflow", "The resulting balance is too large.")
        self.balance_paise += amount

    def debit(self, amount: int) -> None:
        self.validate_amount(amount)
        if amount > self.balance_paise:
            raise WalletError("insufficient_funds", "Insufficient funds.")
        self.balance_paise -= amount

    @staticmethod
    def validate_amount(amount: int) -> None:
        if type(amount) is not int or not 0 < amount <= MAX_BALANCE:
            raise WalletError("invalid_amount", "Enter a positive integer amount in paise.")
