"""Transaction schemas. Amounts are signed: income > 0, expense < 0."""

import datetime as dt
import json
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.models.transaction import CategorySource

Amount = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
MAX_METADATA_BYTES = 4096


def _check_amount(value: Decimal | None) -> Decimal | None:
    if value is not None and value == 0:
        raise ValueError("amount must not be zero")
    return value


def _check_metadata(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is not None and len(json.dumps(value)) > MAX_METADATA_BYTES:
        raise ValueError(f"metadata must be at most {MAX_METADATA_BYTES} bytes of JSON")
    return value


class TransactionCreate(BaseModel):
    account_id: int
    amount: Amount
    description: Description
    date: dt.date
    category_id: int | None = None
    metadata: dict[str, Any] | None = None

    _amount = field_validator("amount")(_check_amount)
    _metadata = field_validator("metadata")(_check_metadata)


class TransactionUpdate(BaseModel):
    """Omitted fields are untouched. `category_id` and `metadata` may be set to null to clear."""

    account_id: int | None = None
    amount: Amount | None = None
    description: Description | None = None
    date: dt.date | None = None
    category_id: int | None = None
    metadata: dict[str, Any] | None = None

    _amount = field_validator("amount")(_check_amount)
    _metadata = field_validator("metadata")(_check_metadata)

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> Self:
        for field in ("account_id", "amount", "description", "date"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TransactionRead(BaseModel):
    id: int
    account_id: int
    amount: Decimal
    description: str
    date: dt.date
    category_id: int | None
    category_source: CategorySource | None
    is_income: bool
    metadata: dict[str, Any] | None
    created_at: dt.datetime
    updated_at: dt.datetime


class TransactionFilters(BaseModel):
    """Query parameters for listing transactions."""

    model_config = ConfigDict(extra="forbid")

    account_id: int | None = None
    category_id: int | None = None
    uncategorized: bool = False
    is_income: bool | None = None
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    q: str | None = Field(default=None, min_length=1, max_length=200)
    sort_by: Literal["date", "amount", "created_at"] = "date"
    order: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _check_ranges(self) -> Self:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must not be after date_to")
        if (
            self.min_amount is not None
            and self.max_amount is not None
            and self.min_amount > self.max_amount
        ):
            raise ValueError("min_amount must not exceed max_amount")
        if self.uncategorized and self.category_id is not None:
            raise ValueError("uncategorized and category_id are mutually exclusive")
        return self


class TransactionPage(BaseModel):
    items: list[TransactionRead]
    total: int
    limit: int
    offset: int


class CategorizeRequest(BaseModel):
    """Run categorization rules over existing transactions. Manual categories are never changed."""

    account_id: int | None = None
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    include_rule_assigned: bool = False
    dry_run: bool = False

    @model_validator(mode="after")
    def _check_dates(self) -> Self:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must not be after date_to")
        return self


class CategorizeChange(BaseModel):
    transaction_id: int
    category_id: int
    rule_id: int


class CategorizeResponse(BaseModel):
    considered: int
    matched: int
    updated: int
    dry_run: bool
    truncated: bool = False  # stopped at the time budget; run again to continue
    sample: list[CategorizeChange]
