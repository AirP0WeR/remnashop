from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.saved_methods.repository import SavedMethodRepository
from app.modules.users import UserDto


class HasOwnSavedMethodsUseCase(UseCase[None, bool, UserDto]):
    """Whether the bot's menu offers saved payment methods: one query, the menu opens often."""

    required_permission = Permission.PUBLIC

    def __init__(self, saved_method_repository: SavedMethodRepository, uow: UnitOfWork) -> None:
        self._saved_methods = saved_method_repository
        self._uow = uow

    async def _execute(self, actor: UserDto, data: None) -> bool:
        async with self._uow:
            # cached by the bot: a shop that never saved a card skips the per-customer lookup
            if not await self._saved_methods.shop_has_any():
                return False
            return await self._saved_methods.has_any(actor.id)
