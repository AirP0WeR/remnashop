from decimal import Decimal

import pytest
from dishka import AsyncContainer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.enums import ReferralRewardType
from app.modules.account_merge import CustomerAccountMerger
from app.modules.referrals.dto import AttachReferralOnRegistrationDto, UpdateReferralSettingsDto
from app.modules.referrals.repository import ReferralRepository
from app.modules.referrals.usecases import AttachReferralOnRegistrationUseCase
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository
from tests.fakes.container import make_test_container

REWARD = 5


class Shop:
    def __init__(self, request: AsyncContainer, users: UserRepository) -> None:
        self._request = request
        self._users = users

    async def reward(self, reward_type: ReferralRewardType) -> None:
        referrals = await self._request.get(ReferralRepository)
        await referrals.update_settings(
            UpdateReferralSettingsDto(
                enabled=True, invitee_reward_type=reward_type, invitee_reward_amount=REWARD
            )
        )

    async def join(self, name: str, invited_by: UserDto) -> UserDto:
        newcomer = await self._users.create(CreateUserDto(name=name, email=f"{name}@x.io"))
        attach = await self._request.get(AttachReferralOnRegistrationUseCase)
        assert invited_by.referral_code is not None
        await attach.system(
            AttachReferralOnRegistrationDto(
                user_id=newcomer.id, referral_code=invited_by.referral_code
            )
        )
        joined = await self._users.find_by_id(newcomer.id)
        assert joined is not None
        return joined

    async def absorb(self, current: UserDto, other: UserDto) -> UserDto:
        merger = await self._request.get(CustomerAccountMerger)
        await merger.merge(current, other.id, "127.0.0.1")
        # frees the slot for the next mailbox
        return await self._users.set_email(current.id, None)


@pytest.fixture
async def shop(session: AsyncSession, config: AppConfig, user_repository: UserRepository):
    container = make_test_container(session, config)
    async with container() as request:
        shop = Shop(request, user_repository)
        await shop.reward(ReferralRewardType.EXTRA_DAYS)
        yield shop
    await container.close()


async def _customer(user_repository: UserRepository, telegram_id: int) -> UserDto:
    return await user_repository.create(CreateUserDto(name="me", telegram_id=telegram_id))


async def test_inviting_oneself_pays_nothing(shop: Shop, user_repository) -> None:
    me = await _customer(user_repository, 71_001)

    for round_ in range(2):
        me = await shop.absorb(me, await shop.join(f"self{round_}", invited_by=me))

    assert me.bonus_days == 0


async def test_accounts_invited_by_a_friend_pay_once(shop: Shop, user_repository) -> None:
    friend = await _customer(user_repository, 71_002)
    me = await _customer(user_repository, 71_003)

    for round_ in range(3):
        me = await shop.absorb(me, await shop.join(f"friend{round_}", invited_by=friend))

    assert me.bonus_days == REWARD


async def test_switching_the_reward_type_does_not_pay_twice(shop: Shop, user_repository) -> None:
    friend = await _customer(user_repository, 71_004)
    me = await shop.join("days", invited_by=friend)
    await user_repository.set_email(me.id, None)
    await shop.reward(ReferralRewardType.POINTS)

    me = await shop.absorb(me, await shop.join("points", invited_by=friend))

    assert (me.bonus_days, me.points) == (REWARD, Decimal(0))


async def test_days_earned_otherwise_survive_the_merge(shop: Shop, user_repository) -> None:
    me = await _customer(user_repository, 71_005)
    other = await shop.join("earner", invited_by=me)
    await user_repository.credit_bonus_days(other.id, 7)

    me = await shop.absorb(me, other)

    assert me.bonus_days == 7


async def test_a_spent_reward_never_takes_the_balance_below_zero(
    shop: Shop, user_repository
) -> None:
    me = await _customer(user_repository, 71_006)
    other = await shop.join("spender", invited_by=me)
    await user_repository.credit_bonus_days(other.id, -REWARD)

    me = await shop.absorb(me, other)

    assert me.bonus_days == 0


async def test_the_inviter_absorbed_by_the_invited_account(shop: Shop, user_repository) -> None:
    inviter = await _customer(user_repository, 71_007)
    me = await shop.join("invited", invited_by=inviter)

    me = await shop.absorb(me, inviter)

    assert me.bonus_days == 0


async def test_a_reward_spent_before_the_merge_still_counts(shop: Shop, user_repository) -> None:
    # the days it bought move over with the subscription they went to
    friend = await _customer(user_repository, 71_008)
    me = await shop.join("saver", invited_by=friend)
    await user_repository.set_email(me.id, None)
    await user_repository.credit_bonus_days(me.id, 7)
    other = await shop.join("spent", invited_by=friend)
    await user_repository.credit_bonus_days(other.id, -REWARD)

    me = await shop.absorb(me, other)

    assert me.bonus_days == 7
