from app.core.db.uow import UnitOfWork
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.saved_methods.dto import OwnSavedMethodDto, SavedMethodDto
from app.modules.saved_methods.grouping import same_card
from app.modules.saved_methods.ports import SavedMethodUsage
from app.modules.saved_methods.repository import SavedMethodRepository
from app.modules.users import UserDto


class ListOwnSavedMethodsUseCase(UseCase[None, list[OwnSavedMethodDto], UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        saved_method_repository: SavedMethodRepository,
        saved_method_usage: SavedMethodUsage,
        uow: UnitOfWork,
    ) -> None:
        self._saved_methods = saved_method_repository
        self._usage = saved_method_usage
        self._uow = uow

    async def _execute(self, actor: UserDto, data: None) -> list[OwnSavedMethodDto]:
        async with self._uow:
            cards = await self._saved_methods.list_by_user(actor.id)
            if not cards:
                return []
            renewed = await self._usage.auto_renewed_subscriptions([card.id for card in cards])
        groups: list[list[SavedMethodDto]] = []
        for card in cards:
            group = next((group for group in groups if same_card(group[0], card)), None)
            if group is None:
                groups.append([card])
            else:
                group.append(card)
        return [
            OwnSavedMethodDto(
                id=group[0].id,
                kind=group[0].kind,
                last4=group[0].last4,
                expiry_month=group[0].expiry_month,
                expiry_year=group[0].expiry_year,
                one_tap=any(card.one_tap for card in group),
                auto_renew_subscription_ids=sorted(
                    subscription_id
                    for card in group
                    for subscription_id in renewed.get(card.id, [])
                ),
            )
            for group in groups
        ]
