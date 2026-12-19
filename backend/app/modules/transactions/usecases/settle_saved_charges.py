from datetime import timedelta
from typing import Final

from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.transactions.repository import TransactionRepository
from app.modules.transactions.saved_charge import SavedMethodCharge

# the checkout that sent the charge is still waiting for its answer before that
_SENT_AGO: Final[timedelta] = timedelta(minutes=1)
_BATCH_SIZE: Final[int] = 200


class SettleSavedChargesUseCase(UseCase[None, None]):
    required_permission = None

    def __init__(
        self,
        transaction_repository: TransactionRepository,
        saved_method_charge: SavedMethodCharge,
        uow: UnitOfWork,
    ) -> None:
        self._transaction_repository = transaction_repository
        self._saved_method_charge = saved_method_charge
        self._uow = uow

    async def _execute(self, actor: Actor, data: None) -> None:
        async with self._uow:
            orders = await self._transaction_repository.list_open_saved_charges(
                datetime_now() - _SENT_AGO, _BATCH_SIZE
            )
        for order in orders:
            try:
                await self._saved_method_charge.run(order.id, first_attempt=False)
            except Exception:  # one order's failure must not hold back the rest of the sweep
                logger.exception(f"Saved-card order '{order.id}' was not settled")
