"""Schemas for CSV import and mock data."""

from pydantic import BaseModel, Field


class ImportRowError(BaseModel):
    row: int
    message: str


class ImportResult(BaseModel):
    total_rows: int
    imported: int
    skipped_duplicates: int
    categorized: int
    error_count: int
    errors: list[ImportRowError]  # at most the first 100
    dry_run: bool
    categorization_truncated: bool = False


class MockDataRequest(BaseModel):
    account_id: int
    count: int = Field(default=200, ge=1, le=5000)
