from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.db.models import Subscription
from app.modules.notifications.telegram_data import CardSection, TelegramCardDataLoader
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository
from tests.fakes.container import make_test_container
from tests.modules.broadcasts.factories import add_subscription


async def test_a_card_knows_whose_subscription_it_shows(
    session: AsyncSession, config: AppConfig, user_repository: UserRepository
) -> None:
    owner = await user_repository.create(CreateUserDto(name="o", telegram_id=81_001))
    await add_subscription(session, owner.id)
    subscription_id = await session.scalar(
        select(Subscription.id).where(Subscription.user_id == owner.id)
    )
    container = make_test_container(session, config)
    async with container() as request:
        loader = await request.get(TelegramCardDataLoader)
        data = await loader.load(
            frozenset({CardSection.PLAN}), {"subscription_id": subscription_id}, load_user=False
        )
    await container.close()

    assert data.subscription is not None
    assert data.owner is not None and data.owner.id == owner.id
