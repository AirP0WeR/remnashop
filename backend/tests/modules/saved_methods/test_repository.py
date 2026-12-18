from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.models import RecurringPayment, Transaction
from app.core.utils.time import datetime_now
from app.modules.saved_methods.dto import CardLabelDto
from app.modules.saved_methods.repository import SavedMethodRepository
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users.repository import UserRepository
from tests.modules.loyalty.factories import make_user, paid_order
from tests.modules.saved_methods.factories import save_card
from tests.modules.subscriptions.factories import create_subscription


async def test_order_saves_one_card(session: AsyncSession, user_repository: UserRepository) -> None:
    user_id = await make_user(user_repository, 940_001)
    order_id = await paid_order(session, user_id, "100")

    first = await save_card(session, user_id, source_transaction_id=order_id)
    second = await save_card(session, user_id, source_transaction_id=order_id)

    assert first.id == second.id
    assert len(await SavedMethodRepository(session).list_by_user(user_id)) == 1


async def test_deleting_a_card_clears_both_references(
    session: AsyncSession,
    user_repository: UserRepository,
    subscription_repository: SubscriptionRepository,
) -> None:
    subscription = await create_subscription(
        subscription_repository, user_repository, telegram_id=940_002, remnawave_user_id=940_002
    )
    order_id = await paid_order(session, subscription.user_id, "100")
    card = await save_card(session, subscription.user_id, source_transaction_id=order_id)
    session.add(
        RecurringPayment(
            subscription_id=subscription.id,
            saved_method_id=card.id,
            next_attempt_at=datetime_now(),
        )
    )
    await session.flush()
    await session.execute(
        update(Transaction).where(Transaction.id == order_id).values(saved_method_id=card.id)
    )

    assert await SavedMethodRepository(session).delete([card.id]) == 1

    assert (await session.execute(select(RecurringPayment.saved_method_id))).all() == [(None,)]
    assert (
        await session.execute(select(Transaction.saved_method_id).where(Transaction.id == order_id))
    ).all() == [(None,)]


async def test_token_is_encrypted_and_absent_from_repr(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    user_id = await make_user(user_repository, 940_003)

    card = await save_card(session, user_id, provider_method_id="secret-token")

    stored = await session.scalar(text("SELECT provider_method_id FROM saved_payment_methods"))
    assert card.provider_method_id == "secret-token"
    assert "secret-token" not in stored
    assert "secret-token" not in repr(card)


async def test_fill_label_keeps_known_values(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    user_id = await make_user(user_repository, 940_004)
    card = await save_card(session, user_id, last4=None, expiry_month=1, expiry_year=None)

    repository = SavedMethodRepository(session)
    await repository.fill_label(
        card.id, CardLabelDto(last4="1234", expiry_month=9, expiry_year=2030)
    )

    filled = await repository.find(card.id)
    assert filled is not None
    assert (filled.last4, filled.expiry_month, filled.expiry_year) == ("1234", 1, 2030)


async def test_list_is_newest_first_and_only_the_customers_own(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    user_id = await make_user(user_repository, 940_005)
    other_id = await make_user(user_repository, 940_006)
    first = await save_card(session, user_id)
    second = await save_card(session, user_id)
    await save_card(session, other_id)

    cards = await SavedMethodRepository(session).list_by_user(user_id)

    assert [card.id for card in cards] == [second.id, first.id]


async def test_one_tap_is_off_until_allowed(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    user_id = await make_user(user_repository, 940_007)
    repository = SavedMethodRepository(session)
    card = await save_card(session, user_id)
    assert card.one_tap is False

    await repository.allow_one_tap(card.id)
    allowed = await repository.find(card.id)
    await repository.disallow_one_tap(card.id)
    refused = await repository.find(card.id)

    assert allowed is not None and allowed.one_tap is True
    assert refused is not None and refused.one_tap is False


async def test_delete_all_by_user_leaves_other_customers(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    user_id = await make_user(user_repository, 940_008)
    other_id = await make_user(user_repository, 940_009)
    await save_card(session, user_id)
    await save_card(session, user_id)
    kept = await save_card(session, other_id)

    repository = SavedMethodRepository(session)
    assert await repository.delete_all_by_user(user_id) == 2

    assert await repository.list_by_user(user_id) == []
    assert [card.id for card in await repository.list_by_user(other_id)] == [kept.id]


async def test_has_any_sees_only_the_customers_own(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    owner = await make_user(user_repository, 940_101)
    other = await make_user(user_repository, 940_102)
    repository = SavedMethodRepository(session)
    assert await repository.has_any(owner) is False

    await save_card(session, other)
    assert await repository.has_any(owner) is False
    await save_card(session, owner)
    assert await repository.has_any(owner) is True


async def test_shop_has_any_turns_on_with_the_first_card(
    session: AsyncSession, user_repository: UserRepository
) -> None:
    repository = SavedMethodRepository(session)
    await session.execute(text("DELETE FROM saved_payment_methods"))
    assert await repository.shop_has_any() is False

    await save_card(session, await make_user(user_repository, 940_111))
    assert await repository.shop_has_any() is True
