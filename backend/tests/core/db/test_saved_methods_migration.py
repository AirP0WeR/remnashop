import importlib
from types import ModuleType
from typing import Any, Final, Optional

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.encrypted_string import EncryptedString
from app.core.utils.time import datetime_now
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.users.repository import UserRepository
from tests.modules.loyalty.factories import paid_order
from tests.modules.subscriptions.factories import create_subscription

_MIGRATION: Final[ModuleType] = importlib.import_module(
    "app.core.db.migrations.versions.1073_saved_payment_methods"
)


async def _run(session: AsyncSession, step: str) -> None:
    def call(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(_MIGRATION, step)()

    await (await session.connection()).run_sync(call)


async def _encrypted(session: AsyncSession, value: str) -> str:
    dialect = (await session.connection()).dialect
    stored = EncryptedString().process_bind_param(value, dialect)
    assert stored is not None
    return stored


async def _decrypted(session: AsyncSession, value: Any) -> Optional[str]:
    return EncryptedString().process_result_value(value, (await session.connection()).dialect)


async def test_cards_move_to_the_customer_and_back(
    session: AsyncSession,
    user_repository: UserRepository,
    subscription_repository: SubscriptionRepository,
) -> None:
    rows = [
        await create_subscription(
            subscription_repository,
            user_repository,
            telegram_id=941_000 + n,
            remnawave_user_id=941_000 + n,
        )
        for n in range(5)
    ]
    orders = [await paid_order(session, row.user_id, "100") for row in rows]
    enabled, disabled, without_token, delivered, undelivered = range(5)
    await _run(session, "downgrade")

    async def mandate(index: int, token: Optional[str], *, on: bool) -> None:
        await session.execute(
            text(
                "INSERT INTO recurring_payments (subscription_id, source_transaction_id, "
                "payment_method_id, shop_id, enabled, customer_disabled, next_attempt_at) "
                "VALUES (:sub, :order, :token, '1000', :on, :off, :now)"
            ),
            {
                "sub": rows[index].id,
                "order": orders[index],
                "token": await _encrypted(session, token) if token else None,
                "on": on,
                "off": not on,
                "now": datetime_now(),
            },
        )

    async def order_token(index: int, token: str, *, fulfilled: bool) -> None:
        await session.execute(
            text(
                "UPDATE transactions SET saved_payment_method_id = :token, "
                "payment_method_shop_id = '1000', payment_method = 'SBP', "
                "fulfilled_at = CASE WHEN :done THEN now() END WHERE id = :id"
            ),
            {
                "token": await _encrypted(session, token),
                "done": fulfilled,
                "id": orders[index],
            },
        )

    await mandate(enabled, "token-on", on=True)
    await mandate(disabled, "token-off", on=False)
    await mandate(without_token, None, on=False)
    await order_token(enabled, "token-on", fulfilled=True)
    await order_token(delivered, "token-delivered", fulfilled=True)
    await order_token(undelivered, "token-undelivered", fulfilled=False)

    await _run(session, "upgrade")

    cards = (
        await session.execute(
            text(
                "SELECT id, user_id, shop_id, provider_method_id, source_transaction_id, "
                "kind::text AS kind, one_tap FROM saved_payment_methods"
            )
        )
    ).all()
    tokens = {await _decrypted(session, card.provider_method_id): card for card in cards}
    # a delivered order's copy belongs to no subscription any more: it goes
    assert set(tokens) == {"token-on", "token-off", "token-undelivered"}
    assert not any(card.one_tap for card in cards)
    assert all(card.shop_id == "1000" for card in cards)
    assert tokens["token-on"].user_id == rows[enabled].user_id
    assert tokens["token-on"].kind == "SBP"
    assert tokens["token-undelivered"].user_id == rows[undelivered].user_id

    mandates = dict(
        (
            await session.execute(
                text("SELECT subscription_id, saved_method_id FROM recurring_payments")
            )
        )
        .tuples()
        .all()
    )
    assert mandates == {
        rows[enabled].id: tokens["token-on"].id,
        rows[disabled].id: tokens["token-off"].id,
        rows[without_token].id: None,
    }
    linked = dict(
        (await session.execute(text("SELECT id, saved_method_id FROM transactions"))).tuples().all()
    )
    assert linked[orders[enabled]] == tokens["token-on"].id
    assert linked[orders[delivered]] is None
    assert linked[orders[undelivered]] == tokens["token-undelivered"].id

    await _run(session, "downgrade")

    restored = {
        subscription_id: await _decrypted(session, token)
        for subscription_id, token in (
            await session.execute(
                text("SELECT subscription_id, payment_method_id FROM recurring_payments")
            )
        ).all()
    }
    assert restored == {
        rows[enabled].id: "token-on",
        rows[disabled].id: "token-off",
        rows[without_token].id: None,
    }
    back = (
        await session.execute(
            text(
                "SELECT saved_payment_method_id, payment_method_shop_id "
                "FROM transactions WHERE id = :id"
            ),
            {"id": orders[undelivered]},
        )
    ).one()
    assert await _decrypted(session, back[0]) == "token-undelivered"
    assert back[1] == "1000"
