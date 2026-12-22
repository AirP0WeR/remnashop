from dataclasses import replace
from typing import Any, Final, Optional, Union

from loguru import logger

from app.core.actor import Actor
from app.core.config import AppConfig
from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role, SessionAudience
from app.core.events import visible_event_ip
from app.core.exceptions import RetryableTaskError
from app.core.security.permissions import Permission, PermissionPolicy
from app.core.usecase import UseCase
from app.modules.notifications.dto import (
    PUSH_URL,
    DeliverNotificationDto,
    NotificationChannel,
    NotificationGroup,
    PushMessage,
    channels_for,
    group_of,
)
from app.modules.notifications.render import NotificationRenderer, notification_args
from app.modules.notifications.sources import BotTokenSource, NotificationRendererFactory
from app.modules.notifications.telegram_data import CardData, TelegramCardDataLoader
from app.modules.notifications.telegram_layout import LAYOUTS, build_telegram_card
from app.modules.notifications.telegram_queue import AdminTelegramQueue
from app.modules.notifications.webpush import WebPushSender
from app.modules.recurring_payments import (
    RecurringReason,
)
from app.modules.users import UserDto, UserRepository, visible_user

_RECIPIENT_ROLES: Final[tuple[Role, ...]] = (Role.ADMIN, Role.OWNER)
_RECIPIENT_ROLE_NAMES: Final[frozenset[str]] = frozenset(role.name for role in _RECIPIENT_ROLES)
# the person a card is about, and what names a colleague without their contacts
_SUBJECT_KEYS: Final[tuple[str, ...]] = ("user", "target")
_KEPT_STAFF_FIELDS: Final[tuple[str, ...]] = ("id", "login", "name", "role")
_PRIVATE_ARGS: Final[frozenset[str]] = frozenset(
    {"hwid", "platform", "device_model", "os_version", "destination"}
)
# push services cap the payload near 4 KB and Telegram a message at 4096 chars;
# a raw backup error can exceed both
MAX_BODY_LENGTH: Final[int] = 1000


_RECURRING_REASON_EVENTS: Final[frozenset[str]] = frozenset(
    {"RecurringPaymentPausedEvent", "RecurringPaymentExhaustedEvent"}
)


def _for_admins(data: DeliverNotificationDto) -> bool:
    # an auto-renewal pause reaches admins only when the shop, not the customer, must act
    if data.event_type not in _RECURRING_REASON_EVENTS:
        return True
    try:
        return RecurringReason(str(data.payload.get("reason"))).policy.admin_notice
    except ValueError:
        return True


def _wanted_channels(
    user: UserDto, group: NotificationGroup, actor_id: Optional[int]
) -> frozenset[NotificationChannel]:
    if user.is_blocked or user.deleted_at is not None or user.id == actor_id:
        return frozenset()
    if not PermissionPolicy.has_permission(user, Permission.NOTIFICATIONS_VIEW):
        return frozenset()
    return channels_for(user, group)


def _cut(value: Union[str, int]) -> Union[str, int]:
    if isinstance(value, str) and len(value) > MAX_BODY_LENGTH:
        return value[: MAX_BODY_LENGTH - 1] + "…"
    return value


def _with_gateway_name(
    renderer: NotificationRenderer, locale: Locale, args: dict[str, Union[str, int]]
) -> dict[str, Union[str, int]]:
    gateway = args.get("gateway_type")
    if not isinstance(gateway, str):
        return args
    # the provider's name as the shop shows it, not the enum value
    return {**args, "gateway_type": renderer.text(locale, f"gateway-name.{gateway}") or gateway}


def _visible_card(
    reader: UserDto,
    payload: dict[str, Any],
    args: dict[str, Union[str, int]],
    data: CardData,
) -> tuple[dict[str, Any], dict[str, Union[str, int]], CardData]:
    # a colleague's contacts, devices and subscriptions need ADMINS_MANAGE, as in the dashboard
    if PermissionPolicy.has_permission(reader, Permission.ADMINS_MANAGE):
        return payload, args, data
    for key in _SUBJECT_KEYS:
        snapshot = payload.get(key)
        if (
            isinstance(snapshot, dict)
            and snapshot.get("role") in _RECIPIENT_ROLE_NAMES
            and snapshot.get("id") != reader.id
        ):
            named = {k: v for k, v in snapshot.items() if k in _KEPT_STAFF_FIELDS}
            payload = {**payload, key: named}
            args = {k: v for k, v in args.items() if k not in _PRIVATE_ARGS}
    if data.owner is not None and visible_user(reader, data.owner) is None:
        data = replace(data, user=None, order=None, subscription=None, used_traffic=None)
    return payload, args, data


def _coalescing_notes(
    renderer: NotificationRenderer, user: UserDto, data: DeliverNotificationDto
) -> str:
    notes = ""
    if data.suppressed:
        count: dict[str, Union[str, int]] = {"count": data.suppressed}
        notes += "\n" + renderer.render_message(user.language, "ntf-suppressed", count)
    if data.sources_merged:
        notes += "\n" + renderer.render_message(user.language, "ntf-sources-merged", {})
    return notes


class DeliverNotificationUseCase(UseCase[DeliverNotificationDto, None]):
    required_permission = None

    def __init__(
        self,
        user_repository: UserRepository,
        uow: UnitOfWork,
        push_sender: WebPushSender,
        renderer_factory: NotificationRendererFactory,
        bot_token_source: BotTokenSource,
        card_data_loader: TelegramCardDataLoader,
        telegram_queue: AdminTelegramQueue,
        config: AppConfig,
    ) -> None:
        self._user_repository = user_repository
        self._uow = uow
        self._push_sender = push_sender
        self._renderer_factory = renderer_factory
        self._bot_token_source = bot_token_source
        self._card_data_loader = card_data_loader
        self._telegram_queue = telegram_queue
        self._config = config

    async def _card_data(
        self,
        data: DeliverNotificationDto,
        targets: list[tuple[UserDto, frozenset[NotificationChannel]]],
    ) -> CardData:
        layout = LAYOUTS.get(data.event_type)
        if layout is None or not (layout.sections or layout.load_user):
            return CardData()
        if not any(NotificationChannel.TELEGRAM in channels for _, channels in targets):
            return CardData()
        return await self._card_data_loader.load(
            layout.sections, data.payload, load_user=layout.load_user
        )

    async def _execute(self, actor: Actor, data: DeliverNotificationDto) -> None:
        group = group_of(data.event_type)
        if group is None or not _for_admins(data):
            return
        try:
            async with self._uow:
                users = await self._user_repository.list_by_roles(_RECIPIENT_ROLES)
            targets = [(u, _wanted_channels(u, group, data.actor_id)) for u in users]
            targets = [(u, channels) for u, channels in targets if channels]
            if not targets:
                return
            renderer = await self._renderer_factory.build()
            token, proxy = await self._bot_token_source.get_bot_token()
        except Exception as error:
            # nothing sent yet, so running the whole task again is safe
            raise RetryableTaskError(f"Notification for {data.event_type} not sent") from error
        card_data = await self._card_data(data, targets) if token else CardData()
        for user, channels in targets:
            ip = visible_event_ip(user, data.event_type, data.payload, data.ip_address)
            args = _with_gateway_name(
                renderer, user.language, notification_args(data.payload, ip, user.language)
            )
            title, body = renderer.render(user.language, data.event_type, args)
            if len(body) > MAX_BODY_LENGTH:
                body = body[: MAX_BODY_LENGTH - 1] + "…"
            notes = _coalescing_notes(renderer, user, data)
            if NotificationChannel.PUSH in channels:
                try:
                    await self._push_sender.send(
                        user.id,
                        PushMessage(
                            title=title, body=body + notes, url=PUSH_URL, tag=data.event_type
                        ),
                        SessionAudience.DASHBOARD,
                    )
                except Exception:
                    logger.exception(f"Push notification for {user.log} failed")
            if NotificationChannel.TELEGRAM in channels and token and user.telegram_id:
                payload, args, visible_data = _visible_card(user, data.payload, args, card_data)
                try:
                    await self._telegram_queue.send(
                        token,
                        proxy,
                        user.telegram_id,
                        build_telegram_card(
                            renderer,
                            user.language,
                            event_type=data.event_type,
                            payload=payload,
                            args={k: _cut(v) for k, v in args.items()},
                            data=visible_data,
                            build=self._config.build,
                            title=title,
                            body=body,
                            notes=notes,
                        ),
                    )
                except Exception:
                    logger.exception(f"Telegram notification for {user.log} failed")
