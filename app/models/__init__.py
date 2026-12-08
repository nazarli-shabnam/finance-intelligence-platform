"""Database models. Import every model here so Alembic can detect them."""

from app.database import Base
from app.models.account import Account, AccountType
from app.models.categorization_rule import CategorizationRule, PatternType
from app.models.category import Category
from app.models.transaction import CategorySource, Transaction
from app.models.user import User

__all__ = [
    "Account",
    "AccountType",
    "Base",
    "CategorizationRule",
    "Category",
    "CategorySource",
    "PatternType",
    "Transaction",
    "User",
]
