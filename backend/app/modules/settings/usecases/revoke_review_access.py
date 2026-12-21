from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings.events import CabinetReviewAccessChangedEvent
from app.modules.settings.repository import SettingsRepository
from app.modules.users import SessionRevoker, UserRepository


class RevokeReviewAccessUseCase(UseCase[None, None]):
    required_permission = Permission.CABINET_REVIEW_ACCESS_REVOKE

    def __init__(
        self,
        settings_repository: SettingsRepository,
        user_repository: UserRepository,
        session_revoker: SessionRevoker,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._settings_repository = settings_repository
        self._user_repository = user_repository
        self._session_revoker = session_revoker
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, actor: Actor, data: None) -> None:
        async with self._uow:
            await self._settings_repository.set_review_access(None, None, None)
            # the next review starts from one-time payments again
            await self._settings_repository.set_review_recurring_consent(False)
            account = await self._user_repository.find_review_account()
            if account is not None:
                await self._session_revoker.revoke_all_by_user(account.id)
            await self._event_publisher.publish(
                CabinetReviewAccessChangedEvent(actor=actor, action="revoke")
            )
        logger.info(f"{actor.log} Revoked site review access")
