import importlib
import json
from types import ModuleType
from typing import Any, Final, Optional

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import Locale, Role
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository

_MIGRATION: Final[ModuleType] = importlib.import_module(
    "app.core.db.migrations.versions.1073_failures_take_moved_events"
)


@pytest.mark.parametrize(
    ("stored", "failures"),
    [
        ({"failures": [], "money": ["telegram"], "broadcasts": ["push"]}, ["push", "telegram"]),
        ({"failures": ["push"], "money": ["push"]}, ["push"]),
        # "bell" is left in matrices saved while it was a choice
        ({"failures": [], "money": ["bell"]}, []),
        # no saved failures: the default, which already holds every channel
        ({"money": ["push"]}, None),
        (None, None),
    ],
)
async def test_failures_get_the_channels_of_the_groups_its_events_left(
    session: AsyncSession,
    user_repository: UserRepository,
    stored: Optional[dict[str, Any]],
    failures: Optional[list[str]],
) -> None:
    user = await user_repository.create(
        CreateUserDto(login="admin", name="admin", role=Role.ADMIN, language=Locale.EN)
    )
    await session.execute(
        text("UPDATE users SET notification_channels = CAST(:value AS jsonb) WHERE id = :id"),
        {"value": None if stored is None else json.dumps(stored), "id": user.id},
    )

    await session.execute(text(_MIGRATION._WIDEN_FAILURES))

    after = await session.scalar(
        text("SELECT notification_channels FROM users WHERE id = :id"), {"id": user.id}
    )
    assert (after or {}).get("failures") == failures
    # every other group as it was
    assert {k: v for k, v in (after or {}).items() if k != "failures"} == {
        k: v for k, v in (stored or {}).items() if k != "failures"
    }
