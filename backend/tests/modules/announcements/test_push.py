import json
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.config import AppConfig
from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role, SessionAudience
from app.core.utils.time import datetime_now
from app.modules.announcements.feed import parse_feed
from app.modules.announcements.repository import AnnouncementRepository
from app.modules.announcements.usecases import PushAnnouncementUseCase
from app.modules.notifications.dto import PushMessage, UpdateNotificationSettingsDto
from app.modules.notifications.repository import NotificationRepository
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository


class FakePush:
    def __init__(self, fail_for: frozenset[int] = frozenset()) -> None:
        self.sent: list[tuple[int, PushMessage]] = []
        self.audiences: set[SessionAudience] = set()
        self._fail_for = fail_for

    async def send(self, user_id: int, message: PushMessage, audience: SessionAudience) -> int:
        if user_id in self._fail_for:
            raise RuntimeError("push service down")
        self.audiences.add(audience)
        self.sent.append((user_id, message))
        return 1


async def _user(
    repo: UserRepository, uow: UnitOfWork, login: str, role: Role, **extra: Any
) -> UserDto:
    async with uow:
        return await repo.create(CreateUserDto(login=login, name=login, role=role, **extra))


async def _announce(
    repo: AnnouncementRepository, uow: UnitOfWork, notify_at: datetime, **item: Any
) -> None:
    body = {"id": "a", "title": {"en": "Hi", "ru": "Привет"}, "notify_at": notify_at.isoformat()}
    async with uow:
        await repo.replace_all(parse_feed(json.dumps({"items": [{**body, **item}]}).encode()))


@pytest.fixture
async def push_configured(notification_repository: NotificationRepository, uow: UnitOfWork) -> None:
    async with uow:
        await notification_repository.set_vapid_keys("public", "private")
        await notification_repository.update_settings(
            UpdateNotificationSettingsDto(vapid_contact="mailto:a@b.c")
        )


async def _push(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
    push: FakePush,
    announcement_id: str = "a",
) -> None:
    await PushAnnouncementUseCase(
        announcement_repository,
        user_repository,
        NotificationRepository(announcement_repository.session),
        uow,
        push,  # type: ignore[arg-type]
        AppConfig.get(),
    ).system(announcement_id)


@pytest.mark.usefixtures("push_configured")
async def test_pushes_admins_and_owner_in_their_language(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    owner = await _user(user_repository, uow, "own", Role.OWNER, language=Locale.RU)
    admin = await _user(user_repository, uow, "adm", Role.ADMIN)
    await _announce(announcement_repository, uow, datetime_now(), text={"en": "Body"})
    push = FakePush()
    await _push(announcement_repository, user_repository, uow, push)

    sent = dict(push.sent)
    assert sent.keys() == {owner.id, admin.id}
    assert sent[owner.id].title == "Привет"
    assert sent[admin.id].title == "Hi"
    assert sent[admin.id].body == "Body"
    assert sent[admin.id].url == "/dashboard?bell=open"
    assert sent[admin.id].tag == "announcement:a"
    assert push.audiences == {SessionAudience.DASHBOARD}


@pytest.mark.usefixtures("push_configured")
async def test_body_falls_back_to_the_first_slide(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    await _user(user_repository, uow, "adm", Role.ADMIN)
    await _announce(
        announcement_repository, uow, datetime_now(), slides=[{"text": {"en": "Slide"}}]
    )
    push = FakePush()
    await _push(announcement_repository, user_repository, uow, push)
    assert [m.body for _, m in push.sent] == ["Slide"]


@pytest.mark.usefixtures("push_configured")
async def test_skips_role_filtered_and_blocked(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    owner = await _user(user_repository, uow, "own", Role.OWNER)
    await _user(user_repository, uow, "adm", Role.ADMIN)
    await _user(user_repository, uow, "blk", Role.ADMIN, is_blocked=True)
    await _announce(announcement_repository, uow, datetime_now(), roles=["OWNER"])
    push = FakePush()
    await _push(announcement_repository, user_repository, uow, push)
    assert [uid for uid, _ in push.sent] == [owner.id]


async def test_admin_created_after_the_announcement_gets_nothing(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    await _user(user_repository, uow, "adm", Role.ADMIN)
    await _announce(announcement_repository, uow, datetime_now() - timedelta(hours=1))
    push = FakePush()
    await _push(announcement_repository, user_repository, uow, push)
    assert push.sent == []


async def test_version_range_outside_build_sends_nothing(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    await _user(user_repository, uow, "adm", Role.ADMIN)
    await _announce(announcement_repository, uow, datetime_now(), versions="<0.0.1")
    push = FakePush()
    await _push(announcement_repository, user_repository, uow, push)
    assert push.sent == []


async def test_missing_announcement_is_a_no_op(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    await _user(user_repository, uow, "adm", Role.ADMIN)
    push = FakePush()
    await _push(announcement_repository, user_repository, uow, push, "missing")
    assert push.sent == []


@pytest.mark.usefixtures("push_configured")
async def test_one_failed_send_does_not_stop_others(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    owner = await _user(user_repository, uow, "own", Role.OWNER)
    admin = await _user(user_repository, uow, "adm", Role.ADMIN)
    await _announce(announcement_repository, uow, datetime_now())
    push = FakePush(fail_for=frozenset({owner.id}))
    await _push(announcement_repository, user_repository, uow, push)
    assert [uid for uid, _ in push.sent] == [admin.id]


async def test_nothing_is_sent_without_push_setup(
    announcement_repository: AnnouncementRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    await _user(user_repository, uow, "adm", Role.ADMIN)
    await _announce(announcement_repository, uow, datetime_now())
    push = FakePush()
    await _push(announcement_repository, user_repository, uow, push)
    assert push.sent == []
