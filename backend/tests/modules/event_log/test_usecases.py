import datetime
from typing import Optional

import pytest

from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role
from app.core.events import MASKED, EventCategory
from app.core.exceptions import PermissionDeniedError
from app.modules.event_log.dto import EventLogEntryDto, ListEventLogDto
from app.modules.event_log.repository import EventLogRepository
from app.modules.event_log.usecases import (
    GetEventLogEntryUseCase,
    GetNotificationsUseCase,
    ListEventLogUseCase,
)
from app.modules.notifications.dto import NotificationChannel, NotificationGroup
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository

OWNER = UserDto(id=1, login="owner", name="owner", role=Role.OWNER, language=Locale.EN)
REGULAR_ADMIN = UserDto(id=2, login="admin", name="admin", role=Role.ADMIN, language=Locale.EN)
GRANTED_ADMIN = UserDto(
    id=3,
    login="admin2",
    name="admin2",
    role=Role.ADMIN,
    language=Locale.EN,
    permission_grants=["EVENT_LOG_VIEW"],
)


async def test_owner_can_list_event_log(
    event_log_repository: EventLogRepository,
    uow: UnitOfWork,
) -> None:
    await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.AUTH,
            event_type="LoginSucceededEvent",
            occurred_at=datetime.datetime.now(datetime.timezone.utc),
            payload={},
        )
    )

    use_case = ListEventLogUseCase(event_log_repository, uow)
    items, total = await use_case(OWNER, ListEventLogDto())

    assert total == 1
    assert len(items) == 1


async def test_regular_admin_without_grant_cannot_list_event_log(
    event_log_repository: EventLogRepository,
    uow: UnitOfWork,
) -> None:
    use_case = ListEventLogUseCase(event_log_repository, uow)

    with pytest.raises(PermissionDeniedError):
        await use_case(REGULAR_ADMIN, ListEventLogDto())


async def test_admin_with_grant_can_list_event_log(
    event_log_repository: EventLogRepository,
    uow: UnitOfWork,
) -> None:
    use_case = ListEventLogUseCase(event_log_repository, uow)

    items, total = await use_case(GRANTED_ADMIN, ListEventLogDto())

    assert total == 0
    assert items == []


async def test_list_event_log_passes_filters_through(
    event_log_repository: EventLogRepository,
    uow: UnitOfWork,
) -> None:
    await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.ADMIN_MANAGEMENT,
            event_type="AdminChangedEvent",
            occurred_at=datetime.datetime.now(datetime.timezone.utc),
            payload={},
        )
    )
    await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.AUTH,
            event_type="LoginSucceededEvent",
            occurred_at=datetime.datetime.now(datetime.timezone.utc),
            payload={},
        )
    )

    use_case = ListEventLogUseCase(event_log_repository, uow)
    items, total = await use_case(OWNER, ListEventLogDto(category=EventCategory.ADMIN_MANAGEMENT))

    assert total == 1
    assert items[0].event_type == "AdminChangedEvent"


async def test_list_event_log_masks_staff_ips_from_admins(
    event_log_repository: EventLogRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    # was a customer when acting, staff now
    promoted = await user_repository.create(
        CreateUserDto(name="promoted", login="promoted", role=Role.ADMIN)
    )
    customer = await user_repository.create(CreateUserDto(name="customer"))
    for user in (promoted, customer):
        await event_log_repository.create(
            EventLogEntryDto(
                category=EventCategory.USER,
                event_type="CabinetSignedInEvent",
                occurred_at=datetime.datetime.now(datetime.timezone.utc),
                actor_id=user.id,
                ip_address=f"203.0.113.{user.id % 250}",
                payload={"user": {"id": user.id, "role": "USER"}},
            )
        )
    use_case = ListEventLogUseCase(event_log_repository, uow)

    admin_view, _ = await use_case(GRANTED_ADMIN, ListEventLogDto())
    owner_view, _ = await use_case(OWNER, ListEventLogDto())

    by_actor = {item.actor_id: item.ip_address for item in admin_view}
    assert by_actor[promoted.id] == MASKED
    assert by_actor[customer.id] != MASKED
    assert MASKED not in {item.ip_address for item in owner_view}


async def _log_device(
    event_log_repository: EventLogRepository, user: UserDto
) -> Optional[EventLogEntryDto]:
    return await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.SUBSCRIPTION,
            event_type="SubscriptionDeviceAddedEvent",
            occurred_at=datetime.datetime.now(datetime.timezone.utc),
            actor_id=user.id,
            actor_login=user.login,
            actor_name=user.name,
            actor_email=user.email,
            payload={
                "user": {"id": user.id, "name": user.name, "role": "USER", "email": user.email},
                "hwid": f"hwid-{user.name}",
            },
        )
    )


async def test_a_colleagues_device_and_contacts_are_hidden_in_the_log_and_the_bell(
    event_log_repository: EventLogRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    # was a customer when acting, staff now
    colleague = await user_repository.create(
        CreateUserDto(name="boss", login="boss", role=Role.ADMIN, email="boss@x.io")
    )
    customer = await user_repository.create(CreateUserDto(name="ivan", email="ivan@x.io"))
    logged = await _log_device(event_log_repository, colleague)
    await _log_device(event_log_repository, customer)
    assert logged is not None
    reader = GRANTED_ADMIN.model_copy(
        update={
            "permission_grants": ["EVENT_LOG_VIEW", "EVENT_LOG_DETAIL_VIEW", "NOTIFICATIONS_VIEW"],
            "notification_channels": {
                NotificationGroup.SUBSCRIPTIONS.value: [NotificationChannel.PUSH.value]
            },
        }
    )

    listed, _ = await ListEventLogUseCase(event_log_repository, uow)(reader, ListEventLogDto())
    bell = await GetNotificationsUseCase(event_log_repository, uow)(reader)
    entry = await GetEventLogEntryUseCase(event_log_repository, uow)(reader, logged.id)
    for_owner = await GetEventLogEntryUseCase(event_log_repository, uow)(OWNER, logged.id)

    for items in (listed, bell.items):
        by_actor = {item.actor_id: item.payload for item in items}
        assert by_actor[colleague.id] == entry.payload
        assert by_actor[customer.id]["hwid"] == "hwid-ivan"
        assert by_actor[customer.id]["user"]["email"] == "ivan@x.io"
    assert entry.payload == {
        "user": {"id": colleague.id, "name": "boss", "role": "USER"},
        "hwid": MASKED,
    }
    assert for_owner.payload["hwid"] == "hwid-boss"


async def test_search_does_not_match_a_colleagues_contacts(
    event_log_repository: EventLogRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    colleague = await user_repository.create(
        CreateUserDto(
            name="Boss",
            login="chief",
            role=Role.ADMIN,
            email="secret@x.io",
            username="hidden_tg",
            telegram_id=777000222,
        )
    )
    customer = await user_repository.create(
        CreateUserDto(name="Ivan", email="ivan@x.io", telegram_id=777000333)
    )
    for user in (colleague, customer):
        await _log_device(event_log_repository, user)
    # acted on: found through the target
    await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.USER,
            event_type="UserBlockChangedEvent",
            occurred_at=datetime.datetime.now(datetime.timezone.utc),
            target_id=colleague.id,
            payload={},
        )
    )
    use_case = ListEventLogUseCase(event_log_repository, uow)

    async def found(reader: UserDto, search: str) -> int:
        items, total = await use_case(reader, ListEventLogDto(search=search))
        assert len(items) == total
        return total

    for contact in ("secret@x", "@hidden_tg", "777000222"):
        assert await found(GRANTED_ADMIN, contact) == 0
        assert await found(OWNER, contact) == 2
        assert await found(_log_reader(colleague), contact) == 2
    for name in ("chief", "Boss", str(colleague.id)):
        assert await found(GRANTED_ADMIN, name) == 2
    for contact in ("ivan@x", "777000333"):
        assert await found(GRANTED_ADMIN, contact) == 1


def _log_reader(user: UserDto) -> UserDto:
    return user.model_copy(update={"permission_grants": ["EVENT_LOG_VIEW"]})
