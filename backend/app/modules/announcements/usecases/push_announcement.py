from loguru import logger

from app.core.actor import Actor
from app.core.config import AppConfig
from app.core.db.uow import UnitOfWork
from app.core.enums import Role, SessionAudience
from app.core.security.permissions import Permission, PermissionPolicy
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.announcements.dto import AnnouncementDto
from app.modules.announcements.repository import AnnouncementRepository
from app.modules.announcements.visibility import is_visible, parse_panel_version
from app.modules.notifications import (
    PUSH_URL,
    NotificationRepository,
    PushMessage,
    WebPushSender,
)
from app.modules.users import UserDto, UserRepository


def _localized(values: dict[str, str], language: str) -> str:
    return values.get(language) or values.get("en") or next(iter(values.values()), "")


class PushAnnouncementUseCase(UseCase[str, None]):
    required_permission = None

    def __init__(
        self,
        announcement_repository: AnnouncementRepository,
        user_repository: UserRepository,
        notification_repository: NotificationRepository,
        uow: UnitOfWork,
        push_sender: WebPushSender,
        config: AppConfig,
    ) -> None:
        self._announcement_repository = announcement_repository
        self._user_repository = user_repository
        self._notification_repository = notification_repository
        self._uow = uow
        self._push_sender = push_sender
        self._config = config

    def _sees(self, user: UserDto, announcement: AnnouncementDto) -> bool:
        if user.is_blocked or user.deleted_at is not None:
            return False
        if not PermissionPolicy.has_permission(user, Permission.OWN_ACCOUNT_MANAGE):
            return False
        # the bell hides items older than the account, so the push does too
        if user.created_at is not None and announcement.notify_at < user.created_at:
            return False
        return is_visible(
            announcement,
            role=user.role,
            panel_version=parse_panel_version(self._config.build.version),
            now=datetime_now(),
        )

    async def _execute(self, actor: Actor, announcement_id: str) -> None:
        async with self._uow:
            settings = await self._notification_repository.get_settings()
            # checked once here instead of by the sender for every admin
            if not settings.is_push_configured or settings.vapid_contact is None:
                return
            announcement = await self._announcement_repository.find_by_id(announcement_id)
            if announcement is None:
                return
            users = await self._user_repository.list_by_roles((Role.ADMIN, Role.OWNER))
        for user in users:
            if not self._sees(user, announcement):
                continue
            body = announcement.text or (announcement.slides[0].text if announcement.slides else {})
            message = PushMessage(
                title=_localized(announcement.title, user.language),
                body=_localized(body, user.language),
                url=PUSH_URL,
                tag=f"announcement:{announcement.id}",
            )
            try:
                await self._push_sender.send(user.id, message, SessionAudience.DASHBOARD)
            except Exception:
                logger.exception(f"Announcement push '{announcement.id}' for {user.log} failed")
