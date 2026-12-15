from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import PaymentMethodKind
from app.modules.saved_methods.dto import CreateSavedMethodDto, SavedMethodDto
from app.modules.saved_methods.repository import SavedMethodRepository


async def save_card(session: AsyncSession, user_id: int, **overrides: Any) -> SavedMethodDto:
    values: dict[str, Any] = {
        "user_id": user_id,
        "shop_id": "1000",
        "provider_method_id": "method-token",
        "source_transaction_id": None,
        "kind": PaymentMethodKind.BANK_CARD,
        "last4": "4444",
        "expiry_month": 8,
        "expiry_year": 2028,
    }
    values.update(overrides)
    one_tap = values.pop("one_tap", False)
    repository = SavedMethodRepository(session)
    method = await repository.create_for_order(CreateSavedMethodDto(**values))
    if one_tap:
        await repository.allow_one_tap(method.id)
    found = await repository.find(method.id)
    assert found is not None
    return found
