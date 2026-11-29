"""Test-only: empty the usage ledger so a migration downgrade test can reach the guard it is about.

The ledger refuses to be downgraded while it has rows (``0059``), and its rows cannot be deleted, so a
test that walks the schema back below it first switches the guard off for its own owned database.
"""

from sqlalchemy import text


async def clear_usage_ledger(factory) -> None:  # type: ignore[no-untyped-def]
    async with factory() as s, s.begin():
        await s.execute(text("ALTER TABLE usage_events DISABLE TRIGGER guard_usage_immutable"))
        await s.execute(text("DELETE FROM usage_events"))
        await s.execute(text("ALTER TABLE usage_events ENABLE TRIGGER guard_usage_immutable"))
