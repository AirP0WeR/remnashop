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
_THIRD: Final[int] = 9_900_003


def _email(telegram_id: int) -> str:
    return f"race-{telegram_id}@example.com"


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
            for value in (_FIRST, _SECOND, _THIRD):
                await repository.remove_entry(BlacklistKind.TELEGRAM_ID, str(value))
                await repository.remove_entry(BlacklistKind.EMAIL, _email(value))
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


def _entries(*telegram_ids: int) -> dict[BlacklistKind, list[str]]:
    return {
        BlacklistKind.TELEGRAM_ID: [str(value) for value in telegram_ids],
        BlacklistKind.EMAIL: [_email(value) for value in telegram_ids],
    }


async def _store(engine: AsyncEngine, *telegram_ids: int) -> None:
    async with AsyncSession(engine) as session:
        await BlacklistRepository(session).add_entries(_entries(*telegram_ids))
        await session.commit()


async def _race_batches(
    engines: tuple[AsyncEngine, AsyncEngine],
    *,
    add_first: bool,
    first_ids: tuple[int, ...],
    add_second: bool,
    second_ids: tuple[int, ...],
) -> tuple[list[int], list[str]]:
    async with AsyncSession(engines[0]) as first, AsyncSession(engines[1]) as second:
        first_repository = BlacklistRepository(first)
        second_repository = BlacklistRepository(second)
        write_first = first_repository.add_entries if add_first else first_repository.remove_entries
        write_second = (
            second_repository.add_entries if add_second else second_repository.remove_entries
        )
        first_pid = await first.scalar(select(func.pg_backend_pid()))
        second_pid = await second.scalar(select(func.pg_backend_pid()))
        assert first_pid is not None and second_pid is not None
        assert await write_first(_entries(*first_ids))
        pending = asyncio.create_task(write_second(_entries(*second_ids)))
        await _wait_until_blocked(engines[0], second_pid, by=first_pid)
        await first.commit()
        assert await pending
        await second.commit()

    async with AsyncSession(engines[0]) as reader:
        blacklist = await BlacklistRepository(reader).get_blacklist()
    ours = (_FIRST, _SECOND, _THIRD)
    return (
        [value for value in blacklist.telegram_ids if value in ours],
        [value for value in blacklist.emails if value in map(_email, ours)],
    )


async def test_parallel_batch_adds_keep_every_entry_once(
    engine_pair: tuple[AsyncEngine, AsyncEngine],
) -> None:
    # _SECOND is in both batches: the later one must see it as stored
    assert await _race_batches(
        engine_pair,
        add_first=True,
        first_ids=(_FIRST, _SECOND),
        add_second=True,
        second_ids=(_SECOND, _THIRD),
    ) == ([_FIRST, _SECOND, _THIRD], [_email(v) for v in (_FIRST, _SECOND, _THIRD)])


async def test_parallel_batch_removes_drop_both(
    engine_pair: tuple[AsyncEngine, AsyncEngine],
) -> None:
    await _store(engine_pair[0], _FIRST, _SECOND, _THIRD)

    assert await _race_batches(
        engine_pair,
        add_first=False,
        first_ids=(_FIRST,),
        add_second=False,
        second_ids=(_SECOND,),
    ) == ([_THIRD], [_email(_THIRD)])


async def test_a_batch_add_keeps_a_parallel_batch_remove(
    engine_pair: tuple[AsyncEngine, AsyncEngine],
) -> None:
    await _store(engine_pair[0], _FIRST, _SECOND)

    assert await _race_batches(
        engine_pair,
        add_first=False,
        first_ids=(_FIRST,),
        add_second=True,
        second_ids=(_THIRD,),
    ) == ([_SECOND, _THIRD], [_email(_SECOND), _email(_THIRD)])
