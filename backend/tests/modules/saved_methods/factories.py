from datetime import timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.models import RecurringConsent, RecurringPayment
from app.core.enums import PaymentMethodKind, SubscriptionStatus
from app.core.utils.time import datetime_now
from app.modules.saved_methods.dto import CreateSavedMethodDto, SavedMethodDto
from app.modules.saved_methods.repository import SavedMethodRepository
from app.modules.subscriptions.dto import CreateSubscriptionDto
from app.modules.subscriptions.repository import SubscriptionRepository
from tests.modules.subscriptions.factories import make_plan_snapshot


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


async def add_mandate(
    session: AsyncSession, user_id: int, method_id: int, *, enabled: bool = True
) -> int:
    """A subscription renewing from the card under an active consent; its id."""
    subscription = await SubscriptionRepository(session).create(
        CreateSubscriptionDto(
            user_id=user_id,
            remnawave_user_id=uuid4().int % 2_000_000_000,
            status=SubscriptionStatus.ACTIVE,
            traffic_limit=100,
            device_limit=3,
            expire_at=datetime_now() + timedelta(days=10),
            url="https://example.com/mandate",
            plan_snapshot=make_plan_snapshot(),
        )
    )
    consent = RecurringConsent(
        user_id=user_id,
        owner_user_id=user_id,
        subscription_id=subscription.id,
        channel="CABINET",
        terms={},
    )
    session.add(consent)
    await session.flush()
    session.add(
        RecurringPayment(
            subscription_id=subscription.id,
            saved_method_id=method_id,
            shop_id="1000",
            consent_id=consent.id,
            enabled=enabled,
            customer_disabled=not enabled,
            next_attempt_at=datetime_now(),
        )
    )
    await session.flush()
    return subscription.id
