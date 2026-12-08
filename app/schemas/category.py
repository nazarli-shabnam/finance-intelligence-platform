"""Category schemas."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Color = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
Icon = Annotated[str, Field(max_length=50)]


class CategoryCreate(BaseModel):
    name: Name
    parent_id: int | None = None
    color: Color | None = None
    icon: Icon | None = None


class CategoryUpdate(BaseModel):
    """Omitted fields are left alone; an explicit `parent_id: null` moves to the top level."""

    name: Name | None = None
    parent_id: int | None = None
    color: Color | None = None
    icon: Icon | None = None


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    parent_id: int | None
    color: str | None
    icon: str | None
    is_global: bool
    created_at: datetime


class CategoryTree(CategoryRead):
    children: list["CategoryTree"] = []
