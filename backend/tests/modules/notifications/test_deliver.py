from typing import Any, Optional

import pytest

from app.core.config import AppConfig
from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role, SessionAudience
from app.core.exceptions import RetryableTaskError
from app.modules.notifications.dto import (
    DeliverNotificationDto,
    NotificationChannel,
    NotificationGroup,
    PushMessage,
)
from app.modules.notifications.render import NotificationRenderer
from app.modules.notifications.telegram_data import CardData
from app.modules.notifications.usecases import DeliverNotificationUseCase
from app.modules.notifications.usecases import deliver_notification as deliver_module
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository

FTL = (
    "ntf-login-failed = Wrong password for { $login }\n    .title = Login failed\n"
    "ntf-suppressed = { $count } more not sent.\n"
    "ntf-sources-merged = Sources merged.\n"
    "ntf-transaction-refunded = Refunded via { $gateway_type }\n    .title = Refund\n"
    "ntf-torrent-blocker-report = { $user } went to { $destination } from { $ip }\n"
    "    .title = Torrent\n"
    "gateway-name =\n    .YOOKASSA = YooKassa\n"
)
BLOCKED_CHAT: int = 403
BROKEN_CHAT: int = 500


class FakePush:
    def __init__(self) -> None:
        self.sent: list[tuple[int, PushMessage]] = []
        self.audiences: set[SessionAudience] = set()

    async def send(self, user_id: int, message: PushMessage, audience: SessionAudience) -> int:
        self.audiences.add(audience)
        self.sent.append((user_id, message))
        return 1


class FakeRendererFactory:
    async def build(self) -> NotificationRenderer:
        return NotificationRenderer({Locale.EN: FTL}, default_locale=Locale.EN)


class FakeCardDataLoader:
    async def load(self, *args: Any, **kwargs: Any) -> CardData:
        return CardData()


class FakeBotTokenSource:
    def __init__(self, token: Optional[str]) -> None:
        self._token = token

    async def get_bot_token(self) -> tuple[Optional[str], Optional[str]]:
        return self._token, None


async def _staff(repo: UserRepository, uow: UnitOfWork, login: str, **extra: Any) -> UserDto:
    # one OWNER per database, so extra recipients are admins granted the bell
    return await _user(
        repo, uow, login, Role.ADMIN, permission_grants=["NOTIFICATIONS_VIEW"], **extra
    )


async def _user(
    repo: UserRepository, uow: UnitOfWork, login: str, role: Role, **extra: Any
) -> UserDto:
    async with uow:
        return await repo.create(
            CreateUserDto(login=login, name=login, role=role, language=Locale.EN, **extra)
        )


class FakeTelegramQueue:
    def __init__(self) -> None:
        self.calls: list[tuple[int, str]] = []

    async def send(self, token: str, proxy: Optional[str], chat_id: int, text: str) -> None:
        self.calls.append((chat_id, text))
        if chat_id == BROKEN_CHAT:
            raise RuntimeError("unexpected client error")


@pytest.fixture
def telegram_queue() -> FakeTelegramQueue:
    return FakeTelegramQueue()


def _use_case(
    user_repository: UserRepository,
    uow: UnitOfWork,
    push: FakePush,
    token: Optional[str],
    telegram_queue: Optional[FakeTelegramQueue] = None,
) -> DeliverNotificationUseCase:
    return DeliverNotificationUseCase(
        user_repository,
        uow,
        push,  # type: ignore[arg-type]
        FakeRendererFactory(),  # type: ignore[arg-type]
        FakeBotTokenSource(token),  # type: ignore[arg-type]
        FakeCardDataLoader(),  # type: ignore[arg-type]
        telegram_queue or FakeTelegramQueue(),  # type: ignore[arg-type]
        AppConfig.get(),
    )


def _login_failed(actor_id: Optional[int] = None) -> DeliverNotificationDto:
    return DeliverNotificationDto(
        event_type="LoginFailedEvent", payload={"login": "x"}, actor_id=actor_id, ip_address=None
    )


async def test_delivers_to_permitted_staff_except_the_actor(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    owner = await _user(user_repository, uow, "owner", Role.OWNER)
    actor = await _staff(user_repository, uow, "actor")
    admin = await _user(user_repository, uow, "admin", Role.ADMIN)
    revoked_admin = await _user(
        user_repository, uow, "revoked", Role.ADMIN, permission_revokes=["NOTIFICATIONS_VIEW"]
    )
    customer = await _user(user_repository, uow, "cust", Role.USER)
    push = FakePush()

    await _use_case(user_repository, uow, push, "token", telegram_queue).system(
        _login_failed(actor.id)
    )

    recipients = {user_id for user_id, _ in push.sent}
    assert {owner.id, admin.id} <= recipients
    assert recipients.isdisjoint({actor.id, revoked_admin.id, customer.id})
    message = next(m for user_id, m in push.sent if user_id == owner.id)
    assert (message.title, message.body) == ("Login failed", "Wrong password for x")
    assert message.url == "/dashboard?bell=open"
    assert message.tag == "LoginFailedEvent"
    assert push.audiences == {SessionAudience.DASHBOARD}


async def test_push_names_the_gateway_as_the_shop_shows_it(
    user_repository: UserRepository, uow: UnitOfWork
) -> None:
    owner = await _user(user_repository, uow, "owner", Role.OWNER)
    async with uow:
        await user_repository.set_notification_channels(owner.id, {"money": ["push"]})
    push = FakePush()
    refund = DeliverNotificationDto(
        event_type="TransactionRefundedEvent",
        payload={"gateway_type": "YOOKASSA"},
        actor_id=None,
        ip_address=None,
    )

    await _use_case(user_repository, uow, push, None).system(refund)

    assert [m.body for user_id, m in push.sent if user_id == owner.id] == ["Refunded via YooKassa"]


async def test_revoked_permission_and_switched_off_channel_get_nothing(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    revoked = await _user(
        user_repository, uow, "revoked", Role.OWNER, permission_revokes=["NOTIFICATIONS_VIEW"]
    )
    quiet = await _staff(user_repository, uow, "quiet")
    async with uow:
        await user_repository.set_notification_channels(quiet.id, {"security": []})
    push = FakePush()

    await _use_case(user_repository, uow, push, "token", telegram_queue).system(_login_failed())

    assert {user_id for user_id, _ in push.sent}.isdisjoint({revoked.id, quiet.id})


async def test_telegram_refusal_does_not_stop_other_deliveries(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    blocked = await _user(user_repository, uow, "blocked", Role.OWNER, telegram_id=BLOCKED_CHAT)
    other = await _staff(user_repository, uow, "other", telegram_id=777)
    push = FakePush()

    await _use_case(user_repository, uow, push, "token", telegram_queue).system(_login_failed())

    assert {chat for chat, _ in telegram_queue.calls} >= {BLOCKED_CHAT, 777}
    assert {user_id for user_id, _ in push.sent} >= {blocked.id, other.id}
    assert telegram_queue.calls[0][1] == (
        "#LoginFailedEvent\n\n<b>🔅 event: Login failed</b>\n\n"
        "ℹ️ <b>details</b>:\n<blockquote>• <b>method</b>: method-password\n"
        "• <b>login</b>: <code>x</code>\n• <b>ip</b>: <code>—</code></blockquote>"
    )


async def test_no_bot_token_skips_telegram(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    await _user(user_repository, uow, "owner", Role.OWNER, telegram_id=777)
    await _use_case(user_repository, uow, FakePush(), None, telegram_queue).system(_login_failed())
    assert telegram_queue.calls == []


async def test_event_outside_groups_is_ignored(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    await _user(user_repository, uow, "owner", Role.OWNER)
    push = FakePush()
    await _use_case(user_repository, uow, push, "token", telegram_queue).system(
        DeliverNotificationDto(
            event_type="LoginSucceededEvent", payload={}, actor_id=None, ip_address=None
        )
    )
    assert push.sent == []


async def test_unexpected_telegram_error_does_not_stop_other_admins(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    await _user(user_repository, uow, "owner", Role.OWNER, telegram_id=BROKEN_CHAT)
    await _staff(user_repository, uow, "other", telegram_id=777)

    await _use_case(user_repository, uow, FakePush(), "token", telegram_queue).system(
        _login_failed()
    )

    assert {chat for chat, _ in telegram_queue.calls} == {BROKEN_CHAT, 777}


async def test_long_body_is_cut_for_both_channels(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    await _user(user_repository, uow, "owner", Role.OWNER, telegram_id=777)
    push = FakePush()

    await _use_case(user_repository, uow, push, "token", telegram_queue).system(
        DeliverNotificationDto(
            event_type="LoginFailedEvent",
            payload={"login": "x" * 5000},
            actor_id=None,
            ip_address=None,
        )
    )

    [(_, message)] = push.sent
    assert len(message.body) <= deliver_module.MAX_BODY_LENGTH
    assert len(telegram_queue.calls[0][1]) <= deliver_module.MAX_BODY_LENGTH + 300


async def test_failure_before_sending_is_retryable(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    await _user(user_repository, uow, "owner", Role.OWNER)

    class BrokenFactory:
        async def build(self) -> NotificationRenderer:
            raise ConnectionError("translations unreachable")

    use_case = DeliverNotificationUseCase(
        user_repository,
        uow,
        FakePush(),  # type: ignore[arg-type]
        BrokenFactory(),  # type: ignore[arg-type]
        FakeBotTokenSource("token"),  # type: ignore[arg-type]
        FakeCardDataLoader(),  # type: ignore[arg-type]
        telegram_queue or FakeTelegramQueue(),  # type: ignore[arg-type]
        AppConfig.get(),
    )

    with pytest.raises(RetryableTaskError):
        await use_case.system(_login_failed())


async def test_suppressed_count_is_appended_to_the_body(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    owner = await _user(user_repository, uow, "owner", Role.OWNER)
    push = FakePush()
    data = DeliverNotificationDto(
        event_type="LoginFailedEvent",
        payload={"login": "x"},
        actor_id=None,
        ip_address=None,
        suppressed=3,
    )

    await _use_case(user_repository, uow, push, None, telegram_queue).system(data)

    message = next(m for user_id, m in push.sent if user_id == owner.id)
    assert message.body == "Wrong password for x\n3 more not sent."


async def test_a_merged_window_says_so_in_the_body(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    owner = await _user(user_repository, uow, "owner", Role.OWNER)
    push = FakePush()
    data = DeliverNotificationDto(
        event_type="LoginFailedEvent",
        payload={"login": "x"},
        actor_id=None,
        ip_address=None,
        sources_merged=True,
    )

    await _use_case(user_repository, uow, push, None, telegram_queue).system(data)

    message = next(m for user_id, m in push.sent if user_id == owner.id)
    assert message.body == "Wrong password for x\nSources merged."


async def test_telegram_card_shows_the_customer_but_not_the_system_actor(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    await _user(user_repository, uow, "owner", Role.OWNER, telegram_id=777)
    customer = {"id": 5, "name": "Ivan", "role": "USER", "telegram_id": 42, "username": "ivan"}
    system = {"id": -1, "name": "SYSTEM", "role": "SYSTEM"}

    for snapshot in (customer, system):
        await _use_case(user_repository, uow, FakePush(), "token", telegram_queue).system(
            DeliverNotificationDto(
                event_type="LoginFailedEvent",
                payload={"login": "x", "user": snapshot},
                actor_id=None,
                ip_address=None,
            )
        )

    shown, hidden = (text for _, text in telegram_queue.calls)
    assert "• <b>name</b>: Ivan\n• <b>telegram-id</b>: <code>42</code>" in shown
    assert "SYSTEM" not in hidden


async def test_telegram_card_hides_staff_contacts_from_other_admins(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    await _user(user_repository, uow, "owner", Role.OWNER, telegram_id=777)
    await _staff(user_repository, uow, "admin", telegram_id=778)
    subject = await _staff(user_repository, uow, "subject", telegram_id=779)
    snapshot = {"id": subject.id, "name": "Boss", "role": "ADMIN", "email": "boss@x.io"}

    await _use_case(user_repository, uow, FakePush(), "token", telegram_queue).system(
        DeliverNotificationDto(
            event_type="LoginFailedEvent",
            payload={"login": "x", "user": snapshot},
            actor_id=None,
            ip_address=None,
        )
    )

    cards = dict(telegram_queue.calls)
    assert "boss@x.io" in cards[777] and "boss@x.io" in cards[779]
    assert "Boss" in cards[778] and "boss@x.io" not in cards[778]


async def test_telegram_card_hides_a_staff_members_order_from_other_admins(
    user_repository: UserRepository,
    uow: UnitOfWork,
    telegram_queue: FakeTelegramQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    money = {NotificationGroup.MONEY.value: [NotificationChannel.TELEGRAM.value]}
    for login, role, chat in (("owner", Role.OWNER, 777), ("admin", Role.ADMIN, 778)):
        reader = await _user(user_repository, uow, login, role, telegram_id=chat)
        async with uow:
            await user_repository.set_notification_channels(reader.id, money)
    subject = await _staff(user_repository, uow, "subject", email="boss@x.io")

    async def _load(*_: Any, **__: Any) -> CardData:
        return CardData(owner=subject, user=subject)

    monkeypatch.setattr(FakeCardDataLoader, "load", _load)

    await _use_case(user_repository, uow, FakePush(), "token", telegram_queue).system(
        DeliverNotificationDto(
            event_type="TransactionRefundedEvent",
            payload={"user_id": subject.id},
            actor_id=None,
            ip_address=None,
        )
    )

    cards = dict(telegram_queue.calls)
    assert "boss@x.io" in cards[777] and "boss@x.io" not in cards[778]


async def test_telegram_card_hides_a_staff_members_device_from_other_admins(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    subscriptions = {NotificationGroup.SUBSCRIPTIONS.value: [NotificationChannel.TELEGRAM.value]}
    for login, role, chat in (("owner", Role.OWNER, 777), ("admin", Role.ADMIN, 778)):
        reader = await _user(user_repository, uow, login, role, telegram_id=chat)
        async with uow:
            await user_repository.set_notification_channels(reader.id, subscriptions)

    await _use_case(user_repository, uow, FakePush(), "token", telegram_queue).system(
        DeliverNotificationDto(
            event_type="SubscriptionDeviceAddedEvent",
            payload={
                "user": {"id": 5, "name": "Boss", "role": "ADMIN"},
                "hwid": "secret-hwid",
                "device_model": "Phone 9",
            },
            actor_id=None,
            ip_address=None,
        )
    )

    cards = dict(telegram_queue.calls)
    assert "secret-hwid" in cards[777] and "Phone 9" in cards[777]
    assert "Boss" in cards[778]
    assert "secret-hwid" not in cards[778] and "Phone 9" not in cards[778]


async def test_telegram_card_hides_where_a_colleagues_torrent_went(
    user_repository: UserRepository, uow: UnitOfWork, telegram_queue: FakeTelegramQueue
) -> None:
    customers = {NotificationGroup.CUSTOMERS.value: [NotificationChannel.TELEGRAM.value]}
    for login, role, chat in (("owner", Role.OWNER, 777), ("admin", Role.ADMIN, 778)):
        reader = await _user(user_repository, uow, login, role, telegram_id=chat)
        async with uow:
            await user_repository.set_notification_channels(reader.id, customers)

    await _use_case(user_repository, uow, FakePush(), "token", telegram_queue).system(
        DeliverNotificationDto(
            event_type="TorrentBlockerReportEvent",
            payload={
                "user": {"id": 5, "name": "Boss", "role": "ADMIN"},
                "node_name": "node",
                "destination": "1.2.3.4:6881",
            },
            actor_id=None,
            ip_address=None,
        )
    )

    cards = dict(telegram_queue.calls)
    assert "1.2.3.4:6881" in cards[777] and "1.2.3.4:6881" not in cards[778]


async def test_push_hides_where_a_colleagues_torrent_went(
    user_repository: UserRepository, uow: UnitOfWork
) -> None:
    customers = {NotificationGroup.CUSTOMERS.value: [NotificationChannel.PUSH.value]}
    owner = await _user(user_repository, uow, "owner", Role.OWNER)
    admin = await _user(user_repository, uow, "admin", Role.ADMIN)
    subject = await _user(user_repository, uow, "boss", Role.ADMIN)
    async with uow:
        for reader in (owner, admin):
            await user_repository.set_notification_channels(reader.id, customers)
    push = FakePush()

    # a customer when it happened, staff by the time it is sent
    await _use_case(user_repository, uow, push, None).system(
        DeliverNotificationDto(
            event_type="TorrentBlockerReportEvent",
            payload={
                "user": {"id": subject.id, "name": "Boss", "role": "USER", "username": "boss_tg"},
                "node_name": "node",
                "destination": "1.2.3.4:6881",
            },
            actor_id=subject.id,
            ip_address="203.0.113.7",
        )
    )

    bodies = {user_id: message.body for user_id, message in push.sent}
    assert bodies == {
        owner.id: "@boss_tg went to 1.2.3.4:6881 from 203.0.113.7",
        admin.id: "Boss went to *** from ***",
    }


_MONEY_PUSH = {NotificationGroup.MONEY.value: [NotificationChannel.PUSH.value]}


def _recurring(event_type: str, reason: str) -> DeliverNotificationDto:
    return DeliverNotificationDto(
        event_type=event_type,
        payload={"user_id": 1, "subscription_id": 2, "reason": reason},
        actor_id=None,
        ip_address=None,
    )


async def test_bank_decline_not_delivered_to_admins(
    user_repository: UserRepository, uow: UnitOfWork
) -> None:
    owner = await _user(user_repository, uow, "owner-r1", Role.OWNER)
    async with uow:
        await user_repository.set_notification_channels(owner.id, _MONEY_PUSH)
    push = FakePush()
    use_case = _use_case(user_repository, uow, push, "token")

    await use_case.system(_recurring("RecurringPaymentFailedEvent", "insufficient_funds"))
    await use_case.system(_recurring("RecurringPaymentUpcomingEvent", "none"))
    await use_case.system(_recurring("RecurringPaymentPausedEvent", "customer_disabled"))
    for reason in ("retries_exhausted", "card_expired", "fraud_suspected", "permission_revoked"):
        await use_case.system(_recurring("RecurringPaymentExhaustedEvent", reason))

    assert push.sent == []


async def test_configuration_error_delivered_to_admins(
    user_repository: UserRepository, uow: UnitOfWork
) -> None:
    owner = await _user(user_repository, uow, "owner-r2", Role.OWNER)
    async with uow:
        await user_repository.set_notification_channels(owner.id, _MONEY_PUSH)
    push = FakePush()

    await _use_case(user_repository, uow, push, "token").system(
        _recurring("RecurringPaymentPausedEvent", "provider_configuration_error")
    )

    assert {user_id for user_id, _ in push.sent} == {owner.id}
