from typing import Optional, cast

from sqlalchemy import CursorResult, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.filters import in_ids
from app.core.db.models.saved_payment_method import SavedPaymentMethod
from app.core.db.models.transaction import Transaction
from app.core.enums import TransactionStatus
from app.modules.saved_methods.dto import CardLabelDto, CreateSavedMethodDto, SavedMethodDto


class SavedMethodRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _to_dto(self, row: SavedPaymentMethod) -> SavedMethodDto:
        return SavedMethodDto.model_validate(row, from_attributes=True)

    async def create_for_order(self, data: CreateSavedMethodDto) -> SavedMethodDto:
        # a concurrent settlement of the same order waits here and gets its row
        row = await self.session.scalar(
            insert(SavedPaymentMethod)
            .values(
                user_id=data.user_id,
                shop_id=data.shop_id,
                provider_method_id=data.provider_method_id,
                source_transaction_id=data.source_transaction_id,
                kind=data.kind,
                last4=data.last4,
                expiry_month=data.expiry_month,
                expiry_year=data.expiry_year,
            )
            .on_conflict_do_nothing(index_elements=[SavedPaymentMethod.source_transaction_id])
            .returning(SavedPaymentMethod)
        )
        if row is None:
            row = (
                await self.session.scalars(
                    select(SavedPaymentMethod).where(
                        SavedPaymentMethod.source_transaction_id == data.source_transaction_id
                    )
                )
            ).one()
        return self._to_dto(row)

    async def find(self, method_id: int) -> Optional[SavedMethodDto]:
        row = await self.session.scalar(
            select(SavedPaymentMethod)
            .where(SavedPaymentMethod.id == method_id)
            .execution_options(populate_existing=True)
        )
        return self._to_dto(row) if row is not None else None

    async def list_by_user(self, user_id: int, *, for_update: bool = False) -> list[SavedMethodDto]:
        stmt = (
            select(SavedPaymentMethod)
            .where(SavedPaymentMethod.user_id == user_id)
            .order_by(SavedPaymentMethod.id.desc())
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update()
        return [self._to_dto(row) for row in await self.session.scalars(stmt)]

    async def hold(self, method_id: int, user_id: int) -> bool:
        """Keeps the card from being removed until this transaction ends; False when it's gone."""
        return (
            await self.session.scalar(
                select(SavedPaymentMethod.id)
                .where(SavedPaymentMethod.id == method_id, SavedPaymentMethod.user_id == user_id)
                .with_for_update(key_share=True)
            )
            is not None
        )

    async def has_open_charge(self, ids: list[int]) -> bool:
        return bool(
            await self.session.scalar(
                select(
                    exists().where(
                        in_ids(Transaction.saved_method_id, ids),
                        Transaction.status == TransactionStatus.PENDING,
                        Transaction.saved_charge_at.is_not(None),
                    )
                )
            )
        )

    async def shop_has_any(self) -> bool:
        return bool(await self.session.scalar(select(exists(select(SavedPaymentMethod.id)))))

    async def has_any(self, user_id: int) -> bool:
        return bool(
            await self.session.scalar(select(exists().where(SavedPaymentMethod.user_id == user_id)))
        )

    async def allow_one_tap(self, method_id: int) -> None:
        await self._set_one_tap(method_id, True)

    async def disallow_one_tap(self, method_id: int) -> None:
        await self._set_one_tap(method_id, False)

    async def _set_one_tap(self, method_id: int, value: bool) -> None:
        await self.session.execute(
            update(SavedPaymentMethod)
            .where(SavedPaymentMethod.id == method_id)
            .values(one_tap=value)
        )

    async def fill_label(self, method_id: int, label: CardLabelDto) -> None:
        await self.session.execute(
            update(SavedPaymentMethod)
            .where(SavedPaymentMethod.id == method_id)
            .values(
                last4=func.coalesce(SavedPaymentMethod.last4, label.last4),
                expiry_month=func.coalesce(SavedPaymentMethod.expiry_month, label.expiry_month),
                expiry_year=func.coalesce(SavedPaymentMethod.expiry_year, label.expiry_year),
            )
        )

    async def delete(self, ids: list[int]) -> int:
        result = await self.session.execute(
            delete(SavedPaymentMethod).where(in_ids(SavedPaymentMethod.id, ids))
        )
        return cast(CursorResult, result).rowcount

    async def delete_all_by_user(self, user_id: int) -> int:
        result = await self.session.execute(
            delete(SavedPaymentMethod).where(SavedPaymentMethod.user_id == user_id)
        )
        return cast(CursorResult, result).rowcount
