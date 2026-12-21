from typing import Any

import pytest

from app.core.enums import Locale, Role
from app.core.event_bus import EventBus
from app.modules.subscriptions.subscribers import register_subscribers
from app.modules.subscriptions.tasks import lift_blacklist_switch_offs_task
from app.modules.users import UserDto
from app.modules.users.events import UserBlockChangedEvent, UsersBulkUnblockedEvent
from tests.fakes.events import stored_event


def _user(user_id: int, role: Role = Role.USER) -> UserDto:
    return UserDto(
        id=user_id, login=f"u{user_id}", name=f"u{user_id}", role=role, language=Locale.EN
    )


async def test_bulk_unblock_queues_each_user(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    async def _kiq(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(lift_blacklist_switch_offs_task, "kiq", _kiq)
    bus = EventBus()
    register_subscribers(bus)
    admin = _user(1, Role.ADMIN)

    await bus.dispatch_stored(
        stored_event(UsersBulkUnblockedEvent(actor=admin, count=2, user_ids=[7, 8]))
    )
    await bus.dispatch_stored(
        stored_event(UserBlockChangedEvent(actor=admin, target=_user(9), action="unblock"))
    )
    await bus.dispatch_stored(
        stored_event(UserBlockChangedEvent(actor=admin, target=_user(10), action="block"))
    )

    assert calls == [{"user_id": 7}, {"user_id": 8}, {"user_id": 9}]
