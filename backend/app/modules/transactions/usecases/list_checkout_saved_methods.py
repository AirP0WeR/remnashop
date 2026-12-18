from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.transactions.dto import ListPaymentMethodsDto, SavedMethodOfferDto
from app.modules.transactions.saved_method_offer import SavedMethodOffers
from app.modules.users import UserDto


class ListCheckoutSavedMethodsUseCase(
    UseCase[ListPaymentMethodsDto, list[SavedMethodOfferDto], UserDto]
):
    required_permission = Permission.PUBLIC

    def __init__(self, saved_method_offers: SavedMethodOffers, uow: UnitOfWork) -> None:
        self._saved_method_offers = saved_method_offers
        self._uow = uow

    async def _execute(
        self, actor: UserDto, data: ListPaymentMethodsDto
    ) -> list[SavedMethodOfferDto]:
        async with self._uow:
            return await self._saved_method_offers.available(actor.id, in_telegram=data.in_telegram)
