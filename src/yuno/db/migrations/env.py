"""Alembic environment: async, URL from settings or the -x url=... argument."""

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

import yuno.db.payments  # noqa: F401  (register the payments tables)
from yuno.db.models import Base
from yuno.settings import get_settings

target_metadata = Base.metadata


def _url() -> str:
    return context.get_x_argument(as_dictionary=True).get("url") or get_settings().database_url


def _include_name(name, type_, parent_names):  # noqa: ANN001
    return type_ != "schema" or name in (None, "public", "payments")


def _run(connection) -> None:  # noqa: ANN001
    context.configure(connection=connection, target_metadata=target_metadata, include_schemas=True,
                      include_name=_include_name, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def _main() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as conn:
        await conn.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_main())
