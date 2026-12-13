from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.enums import InviteeRewardTrigger
from app.core.exceptions import ConflictError
from app.core.ports import EventPublisher
from app.core.usecase import UseCase
from app.modules.referrals.dto import AttachReferralOnRegistrationDto
from app.modules.referrals.events import ReferralAttachedEvent
from app.modules.referrals.linking import closes_cycle, edge_level, reward_invitee
from app.modules.referrals.repository import ReferralRepository
from app.modules.users import UserRepository


class AttachReferralOnRegistrationUseCase(UseCase[AttachReferralOnRegistrationDto, None]):
    required_permission = None

    def __init__(
        self,
        referral_repository: ReferralRepository,
        user_repository: UserRepository,
        uow: UnitOfWork,
        event_publisher: EventPublisher,
    ) -> None:
        self._referral_repository = referral_repository
        self._user_repository = user_repository
        self._uow = uow
        self._event_publisher = event_publisher

    async def _execute(self, actor: Actor, data: AttachReferralOnRegistrationDto) -> None:
        # a stale or foreign link just leaves the newcomer unattached; the
        # program being off only holds back rewards, the invitation still counts
        async with self._uow:
            settings = await self._referral_repository.get_settings()
            user = await self._user_repository.find_by_id(data.user_id)
            referrer = await self._user_repository.find_by_referral_code(data.referral_code)
        if user is None or user.deleted_at is not None:
            return
        if referrer is None or referrer.id == user.id or referrer.is_blocked:
            logger.info(f"{user.log} Referral code '{data.referral_code}' not usable, skipping")
            return
        async with self._uow:
            if await closes_cycle(self._referral_repository, referrer.id, user.id):
                logger.info(f"{user.log} Referral code '{data.referral_code}' would close a cycle")
                return
            level = await edge_level(self._referral_repository, referrer.id, settings.max_level)

        try:
            async with self._uow:
                on_purchase = settings.invitee_reward_trigger is InviteeRewardTrigger.FIRST_PURCHASE
                await self._referral_repository.create_referral(
                    referrer_id=referrer.id,
                    referred_id=user.id,
                    level=level,
                    invitee_reward_due=on_purchase,
                )
                await self._event_publisher.publish(
                    ReferralAttachedEvent(
                        user=user,
                        referrer_id=referrer.id,
                        rewarded=settings.enabled
                        and any(amount > 0 for amount in settings.reward_amounts.values()),
                    )
                )
                if not on_purchase:
                    await reward_invitee(
                        self._user_repository, self._event_publisher, user, settings
                    )
        except ConflictError:
            # a redelivered task: the edge, and its reward, already exist
            logger.info(f"{user.log} Already attached to a referrer, skipping")
            return
        logger.info(f"{user.log} Attached to referrer '{referrer.id}' at level '{level}'")
