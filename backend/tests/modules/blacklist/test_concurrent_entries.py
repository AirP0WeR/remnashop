import asyncio
from collections.abc import AsyncIterator
from typing import Final

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.core.config import AppConfig
from app.core.db.models.blacklist import Blacklist
from app.core.db.singleton import SINGLETON_ID
from app.modules.blacklist import BlacklistKind
from app.modules.blacklist.repository import BlacklistRepository

_FIRST: Final[int] = 9_900_001
_SECOND: Final[int] = 9_900_002


@pytest.fixture
async def engine_pair(config: AppConfig) -> AsyncIterator[tuple[AsyncEngine, AsyncEngine]]:
    # both sides commit for real, so cleanup is by hand
    first = create_async_engine(config.database.dsn)
    second = create_async_engine(config.database.dsn)
    async with AsyncSession(first) as session:
        existed = await session.get(Blacklist, SINGLETON_ID) is not None
        # an existing row: both writers read it before either one commits
        await BlacklistRepository(session)._get_or_create_row()
        await session.commit()
    try:
        yield first, second
    finally:
        async with AsyncSession(first) as session:
            repository = BlacklistRepository(session)
            for value in (_FIRST, _SECOND):
                await repository.remove_entry(BlacklistKind.TELEGRAM_ID, str(value))
            if not existed:
                await session.execute(delete(Blacklist).where(Blacklist.id == SINGLETON_ID))
            await session.commit()
        await first.dispose()
        await second.dispose()


async def _wait_until_blocked(engine: AsyncEngine, pid: int, by: int) -> None:
    async with engine.connect() as observer, asyncio.timeout(10):
        while by not in (await observer.scalar(select(func.pg_blocking_pids(pid))) or []):
            await asyncio.sleep(0.01)


async def _race(engines: tuple[AsyncEngine, AsyncEngine], *, add: bool) -> list[int]:
    async with AsyncSession(engines[0]) as first, AsyncSession(engines[1]) as second:
        first_repository = BlacklistRepository(first)
        second_repository = BlacklistRepository(second)
        write_first = first_repository.add_entry if add else first_repository.remove_entry
        write_second = second_repository.add_entry if add else second_repository.remove_entry

        first_pid = await first.scalar(select(func.pg_backend_pid()))
        second_pid = await second.scalar(select(func.pg_backend_pid()))
        assert first_pid is not None and second_pid is not None
        assert await write_first(BlacklistKind.TELEGRAM_ID, str(_FIRST))
        # the second writer reads the row while the first still holds it uncommitted
        pending = asyncio.create_task(write_second(BlacklistKind.TELEGRAM_ID, str(_SECOND)))
        await _wait_until_blocked(engines[0], second_pid, by=first_pid)
        await first.commit()
        assert await pending
        await second.commit()

    async with AsyncSession(engines[0]) as reader:
        blacklist = await BlacklistRepository(reader).get_blacklist()
    return [value for value in blacklist.telegram_ids if value in (_FIRST, _SECOND)]


async def test_parallel_adds_keep_both_entries(
    engine_pair: tuple[AsyncEngine, AsyncEngine],
) -> None:
    assert sorted(await _race(engine_pair, add=True)) == [_FIRST, _SECOND]


async def test_parallel_removes_drop_both_entries(
    engine_pair: tuple[AsyncEngine, AsyncEngine],
) -> None:
    async with AsyncSession(engine_pair[0]) as session:
        repository = BlacklistRepository(session)
        await repository.add_entry(BlacklistKind.TELEGRAM_ID, str(_FIRST))
        await repository.add_entry(BlacklistKind.TELEGRAM_ID, str(_SECOND))
        await session.commit()

    assert await _race(engine_pair, add=False) == []
