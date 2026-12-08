"""Categorization rule schemas."""

from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.rules import MAX_PATTERN_LENGTH, validate_pattern
from app.models.categorization_rule import PatternType

PatternValue = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PATTERN_LENGTH)
]
Priority = Annotated[int, Field(ge=-1000, le=1000)]


class RuleCreate(BaseModel):
    category_id: int
    pattern_type: PatternType
    pattern_value: PatternValue
    priority: Priority = 0
    is_active: bool = True

    @model_validator(mode="after")
    def _valid_pattern(self) -> Self:
        validate_pattern(self.pattern_type, self.pattern_value)
        return self


class RuleUpdate(BaseModel):
    """Omitted fields are untouched. The pattern is re-validated against the resulting type."""

    category_id: int | None = None
    pattern_type: PatternType | None = None
    pattern_value: PatternValue | None = None
    priority: Priority | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> Self:
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class RuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    pattern_type: PatternType
    pattern_value: str
    priority: int
    is_active: bool
    created_at: datetime
