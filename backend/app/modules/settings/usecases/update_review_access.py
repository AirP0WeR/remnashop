from loguru import logger

from app.core.actor import Actor
from app.core.config import AppConfig
from app.core.db.uow import UnitOfWork
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.settings.dto import ReviewAccessDto, UpdateReviewAccessDto
from app.modules.settings.events import CabinetReviewAccessChangedEvent
from app.modules.settings.repository import SettingsRepository
from app.modules.settings.review_access import review_access_view
from app.modules.users import UserRepository


class UpdateReviewAccessUseCase(UseCase[UpdateReviewAccessDto, ReviewAccessDto]):
    required_permission = Permission.CABINET_REVIEW_ACCESS_UPDATE

    def __init__(
        self,
        settings_repository: SettingsRepository,
        user_repository: UserRepository,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
        config: AppConfig,
    ) -> None:
        self._settings_repository = settings_repository
        self._user_repository = user_repository
        self._event_publisher = event_publisher
        self._uow = uow
        self._config = config

    async def _execute(self, actor: Actor, data: UpdateReviewAccessDto) -> ReviewAccessDto:
        async with self._uow:
            settings = await self._settings_repository.get_cabinet_auth_settings()
            if (
                data.recurring_consent is not None
                and data.recurring_consent != settings.review_recurring_consent
            ):
                settings = await self._settings_repository.set_review_recurring_consent(
                    data.recurring_consent
                )
                await self._event_publisher.publish(
                    CabinetReviewAccessChangedEvent(actor=actor, action="update")
                )
                logger.info(
                    f"{actor.log} Set site review auto-renewal consent to {data.recurring_consent}"
                )
            account = await self._user_repository.find_review_account()
        return review_access_view(settings, self._config, account is not None)
