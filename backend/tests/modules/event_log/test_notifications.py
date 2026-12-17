import datetime
from typing import Optional

import pytest

from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role
from app.core.events import EventCategory
from app.core.exceptions import PermissionDeniedError
from app.modules.event_log.dto import UNREAD_COUNT_LIMIT, EventLogEntryDto
from app.modules.event_log.repository import EventLogRepository
from app.modules.event_log.usecases import (
    ClearNotificationsUseCase,
    GetNotificationsUseCase,
    MarkNotificationsReadUseCase,
)
from app.modules.notifications.dto import (
    NOTIFICATION_GROUPS,
    NotificationGroup,
    bell_event_types,
)
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository

NOW = datetime.datetime.now(datetime.timezone.utc)


@pytest.fixture
async def owner(user_repository: UserRepository, uow: UnitOfWork) -> UserDto:
    async with uow:
        user = await user_repository.create(
            CreateUserDto(login="owner", name="owner", role=Role.OWNER, language=Locale.EN)
        )
    return user


async def _log(
    repository: EventLogRepository,
    event_type: str,
    *,
    minutes_ago: int,
    actor_id: Optional[int] = None,
) -> None:
    await repository.create(
        EventLogEntryDto(
            category=EventCategory.AUTH,
            event_type=event_type,
            occurred_at=NOW - datetime.timedelta(minutes=minutes_ago),
            actor_id=actor_id,
            payload={},
        )
    )


async def test_notifications_keep_listed_types_newest_first_and_skip_own_actions(
    event_log_repository: EventLogRepository, uow: UnitOfWork, owner: UserDto
) -> None:
    await _log(event_log_repository, "LoginFailedEvent", minutes_ago=10)
    await _log(event_log_repository, "LoginSucceededEvent", minutes_ago=5)  # not a notification
    await _log(event_log_repository, "BackupFailedEvent", minutes_ago=1)
    await _log(event_log_repository, "BackupRestoredEvent", minutes_ago=2, actor_id=owner.id)

    result = await GetNotificationsUseCase(event_log_repository, uow)(owner)

    assert [item.event_type for item in result.items] == ["BackupFailedEvent", "LoginFailedEvent"]
    assert result.unread_count == 2


async def test_unread_count_only_counts_events_after_seen_at(
    event_log_repository: EventLogRepository, uow: UnitOfWork, owner: UserDto
) -> None:
    await _log(event_log_repository, "LoginFailedEvent", minutes_ago=10)
    await _log(event_log_repository, "BackupFailedEvent", minutes_ago=1)
    seen = owner.model_copy(update={"notifications_seen_at": NOW - datetime.timedelta(minutes=5)})

    result = await GetNotificationsUseCase(event_log_repository, uow)(seen)

    assert len(result.items) == 2
    assert result.unread_count == 1


async def test_unread_count_stops_at_its_cap(
    event_log_repository: EventLogRepository, uow: UnitOfWork, owner: UserDto
) -> None:
    for minutes_ago in range(UNREAD_COUNT_LIMIT + 5):
        await _log(event_log_repository, "LoginFailedEvent", minutes_ago=minutes_ago)

    result = await GetNotificationsUseCase(event_log_repository, uow)(owner)

    assert result.unread_count == UNREAD_COUNT_LIMIT


async def test_admin_with_revoke_cannot_get_notifications(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    admin = UserDto(
        id=2,
        login="admin",
        name="admin",
        role=Role.ADMIN,
        language=Locale.EN,
        permission_revokes=["NOTIFICATIONS_VIEW"],
    )

    with pytest.raises(PermissionDeniedError):
        await GetNotificationsUseCase(event_log_repository, uow)(admin)


async def test_mark_read_stores_seen_at(
    user_repository: UserRepository, uow: UnitOfWork, owner: UserDto
) -> None:
    await MarkNotificationsReadUseCase(user_repository, uow)(owner)

    stored = await user_repository.find_by_id(owner.id)
    assert stored is not None
    assert stored.notifications_seen_at is not None


async def test_clear_hides_earlier_events_and_marks_them_read(
    event_log_repository: EventLogRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
    owner: UserDto,
) -> None:
    await _log(event_log_repository, "LoginFailedEvent", minutes_ago=10)
    await ClearNotificationsUseCase(user_repository, uow)(owner)
    # module-level NOW can lag a long run by minutes, so stamp this one off the real clock
    after_clear = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=1)
    await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.AUTH,
            event_type="BackupFailedEvent",
            occurred_at=after_clear,
            actor_id=None,
            payload={},
        )
    )

    cleared = await user_repository.find_by_id(owner.id)
    assert cleared is not None
    assert cleared.notifications_cleared_at is not None
    assert cleared.notifications_seen_at == cleared.notifications_cleared_at

    result = await GetNotificationsUseCase(event_log_repository, uow)(cleared)

    assert [item.event_type for item in result.items] == ["BackupFailedEvent"]
    assert result.unread_count == 1


@pytest.mark.parametrize(
    ("money", "telegram_id", "shown"),
    [
        (["push"], None, True),
        (["telegram"], 5, True),
        (["push", "telegram"], 5, True),
        ([], 5, False),
        # Telegram unlinked since: its column is hidden, so it doesn't count
        (["telegram"], None, False),
    ],
)
async def test_bell_lists_groups_switched_on_for_push_or_the_bot(
    event_log_repository: EventLogRepository,
    uow: UnitOfWork,
    owner: UserDto,
    money: list[str],
    telegram_id: Optional[int],
    shown: bool,
) -> None:
    await _log(event_log_repository, "LoginFailedEvent", minutes_ago=3)
    await _log(event_log_repository, "SubscriptionPurchasedEvent", minutes_ago=2)
    admin = owner.model_copy(
        update={
            "telegram_id": telegram_id,
            "notification_channels": {group: [] for group in NOTIFICATION_GROUPS}
            | {"money": money},
        }
    )

    result = await GetNotificationsUseCase(event_log_repository, uow)(admin)

    expected = ["SubscriptionPurchasedEvent"] if shown else []
    assert [item.event_type for item in result.items] == expected
    assert result.unread_count == len(expected)


def test_bell_lists_only_critical_groups_by_default(owner: UserDto) -> None:
    assert bell_event_types(owner) == (
        NOTIFICATION_GROUPS[NotificationGroup.SECURITY]
        | NOTIFICATION_GROUPS[NotificationGroup.FAILURES]
        | NOTIFICATION_GROUPS[NotificationGroup.INFRASTRUCTURE]
    )


async def test_bell_payload_drops_contact_fields_without_event_log_permission(
    event_log_repository: EventLogRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
    owner: UserDto,
) -> None:
    await event_log_repository.create(
        EventLogEntryDto(
            category=EventCategory.AUTH,
            event_type="LoginFailedEvent",
            occurred_at=NOW,
            actor_email="a@x.io",
            payload={
                "user": {
                    "login": "l",
                    "name": "n",
                    "username": "u",
                    "email": "e@x.io",
                    "telegram_id": 5,
                }
            },
        )
    )
    async with uow:
        admin = await user_repository.create(
            CreateUserDto(
                login="adm",
                name="adm",
                role=Role.ADMIN,
                language=Locale.EN,
                permission_grants=["NOTIFICATIONS_VIEW"],
            )
        )
        # the log itself shows contacts, so the bell does too
        log_reader = await user_repository.create(
            CreateUserDto(
                login="log",
                name="log",
                role=Role.ADMIN,
                language=Locale.EN,
                permission_grants=["NOTIFICATIONS_VIEW", "EVENT_LOG_VIEW"],
            )
        )

    trimmed = (await GetNotificationsUseCase(event_log_repository, uow)(admin)).items[0]
    full = (await GetNotificationsUseCase(event_log_repository, uow)(owner)).items[0]
    from_log = (await GetNotificationsUseCase(event_log_repository, uow)(log_reader)).items[0]

    assert trimmed.payload["user"] == {"login": "l", "name": "n"}
    assert trimmed.actor_email is None
    assert full.payload["user"]["email"] == "e@x.io"
    assert full.actor_email == "a@x.io"
    assert from_log.payload["user"]["email"] == "e@x.io"
