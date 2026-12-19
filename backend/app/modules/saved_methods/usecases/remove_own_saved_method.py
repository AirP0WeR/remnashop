from loguru import logger

from app.core.db.uow import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, NotFoundError
from app.core.ports import EventPublisher
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.saved_methods.dto import RemoveSavedMethodDto
from app.modules.saved_methods.events import SavedMethodRemovedEvent
from app.modules.saved_methods.grouping import same_card
from app.modules.saved_methods.ports import SavedMethodUsage
from app.modules.saved_methods.repository import SavedMethodRepository
from app.modules.users import UserDto


class RemoveOwnSavedMethodUseCase(UseCase[RemoveSavedMethodDto, None, UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        saved_method_repository: SavedMethodRepository,
        saved_method_usage: SavedMethodUsage,
        event_publisher: EventPublisher,
        uow: UnitOfWork,
    ) -> None:
        self._saved_methods = saved_method_repository
        self._usage = saved_method_usage
        self._event_publisher = event_publisher
        self._uow = uow

    async def _execute(self, actor: UserDto, data: RemoveSavedMethodDto) -> None:
        async with self._uow:
            cards = await self._saved_methods.list_by_user(actor.id)
            card = next((card for card in cards if card.id == data.method_id), None)
            if card is None:
                raise NotFoundError(
                    f"Saved card '{data.method_id}' not found",
                    code=ErrorCode.SAVED_METHOD_NOT_FOUND,
                )
            copies = [other.id for other in cards if same_card(card, other)]
            renewed = await self._usage.auto_renewed_subscriptions(copies)
            # before the cards themselves: fulfillment locks the two in this order
            await self._usage.release(copies, channel=data.channel, ip_address=data.client_ip)
            # waits out a checkout holding the card, then sees its order
            await self._saved_methods.list_by_user(actor.id, for_update=True)
            if await self._saved_methods.has_open_charge(copies):
                # its resend needs the card
                raise ConflictError(
                    f"Saved card '{card.id}' has a charge without an outcome yet",
                    code=ErrorCode.SAVED_METHOD_CHARGING,
                )
            await self._saved_methods.delete(copies)
            await self._event_publisher.publish(
                SavedMethodRemovedEvent(
                    user=actor,
                    kind=card.kind,
                    last4=card.last4,
                    subscription_ids=sorted(
                        subscription_id for ids in renewed.values() for subscription_id in ids
                    ),
                    ip_address=data.client_ip,
                )
            )
        logger.info(f"{actor.log} Removed saved card '{card.id}'")
