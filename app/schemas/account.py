"""Account schemas."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.account import AccountType


def _normalize_currency(value: str) -> str:
    return value.upper()


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: AccountType
    currency: str = Field(default="USD", pattern=r"^[A-Za-z]{3}$")

    _upper_currency = field_validator("currency")(_normalize_currency)


class AccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str | None) -> str | None:
        return None if value is None else _normalize_currency(value)


class AccountRead(BaseModel):
    """Balance is the sum of the account's signed transaction amounts (income > 0, expense < 0)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    type: AccountType
    currency: str
    created_at: datetime
    balance: Decimal = Decimal("0.00")
