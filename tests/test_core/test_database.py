"""Database dependency tests."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db


async def test_get_db_yields_and_closes_session() -> None:
    gen = get_db()
    session = await anext(gen)
    assert isinstance(session, AsyncSession)
    await gen.aclose()
