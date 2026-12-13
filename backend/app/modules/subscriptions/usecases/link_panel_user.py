from loguru import logger
from remnapy import RemnawaveSDK
from remnapy.exceptions import NotFoundError as RemnawaveNotFoundError

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import SubscriptionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, NotFoundError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.plans import PlanRepository
from app.modules.subscriptions.dto import LinkPanelUserDto, SubscriptionDto
from app.modules.subscriptions.eligibility import PurchaseEligibility
from app.modules.subscriptions.events import SubscriptionEditedEvent
from app.modules.subscriptions.panel_sync import create_imported, is_recent_panel_user
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users import UserRepository, assert_own_or_manageable, get_visible_target


class LinkPanelUserUseCase(UseCase[LinkPanelUserDto, SubscriptionDto]):
    """Makes a panel user no subscription stands for a subscription of the
    customer, by the panel import's rules; the panel user stays as it is."""

    required_permission = Permission.SUBSCRIPTIONS_LINK_PANEL_USER

    def __init__(
        self,
        subscription_repository: SubscriptionRepository,
        user_repository: UserRepository,
        plan_repository: PlanRepository,
        remnawave_sdk: RemnawaveSDK,
        eligibility: PurchaseEligibility,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._subscription_repository = subscription_repository
        self._user_repository = user_repository
        self._plan_repository = plan_repository
        self._remnawave_sdk = remnawave_sdk
        self._eligibility = eligibility
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, actor: Actor, data: LinkPanelUserDto) -> SubscriptionDto:
        try:
            panel_user = await self._remnawave_sdk.users.get_user_by_id(data.remnawave_user_id)
        except RemnawaveNotFoundError as error:
            raise NotFoundError(
                f"Panel user '{data.remnawave_user_id}' not found",
                code=ErrorCode.PANEL_USER_NOT_FOUND,
            ) from error
        if is_recent_panel_user(panel_user, datetime_now()):
            raise ConflictError(
                f"Panel user '{panel_user.id}' may still be provisioned by a purchase",
                code=ErrorCode.PANEL_USER_TOO_RECENT,
            )

        async with self._uow:
            owner = await get_visible_target(
                self._user_repository, actor, data.user_id, for_update=True
            )
            assert_own_or_manageable(actor, owner)
            linked = await self._subscription_repository.find_by_remnawave_user_id_for_update(
                panel_user.id
            )
            if linked is not None and linked.status is not SubscriptionStatus.DELETED:
                raise self._already_linked(panel_user.id)
            if data.respect_subscription_limit:
                await self._subscription_repository.acquire_purchase_cap_lock(owner.id)
                await self._eligibility.assert_below_cap(owner.id, lock=True)
            plans = await self._plan_repository.list_all()
            created = await create_imported(self._subscription_repository, panel_user, owner, plans)
            await self._event_publisher.publish(
                SubscriptionEditedEvent(
                    actor=actor,
                    target=owner,
                    action="link_panel_user",
                    subscription_id=created.id,
                )
            )

        logger.info(
            f"{actor.log} Linked panel user '{panel_user.id}' to user '{owner.id}' "
            f"as subscription '{created.id}'"
        )
        return created

    def _already_linked(self, remnawave_user_id: int) -> ConflictError:
        return ConflictError(
            f"Panel user '{remnawave_user_id}' already has a subscription",
            code=ErrorCode.PANEL_USER_ALREADY_LINKED,
        )
