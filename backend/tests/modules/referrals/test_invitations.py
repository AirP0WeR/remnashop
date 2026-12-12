from datetime import timedelta
from typing import Optional

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.models import ReferralInvite
from app.core.db.uow import UnitOfWork
from app.core.enums import AccessMode, AdLinkChannel, Locale, ReferralLinkMode
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError
from app.core.utils.time import datetime_now
from app.modules.access.dto import AccessDenial, CheckRegistrationAccessDto
from app.modules.access.usecases import CheckRegistrationAccessUseCase
from app.modules.advertising import AdLinkRepository
from app.modules.blacklist import BlacklistRepository
from app.modules.referrals.dto import UpdateReferralSettingsDto
from app.modules.referrals.invitations import INVITE_TOKEN_LENGTH, ReferralInvitations
from app.modules.referrals.invite_repository import ReferralInviteRepository
from app.modules.referrals.repository import ReferralRepository
from app.modules.referrals.usecases import (
    CreateOwnReferralInviteUseCase,
    GetOwnReferralStatsUseCase,
    ListOwnReferralInvitesUseCase,
    PruneReferralInvitesUseCase,
)
from app.modules.settings import GetAccessSettingsUseCase, SettingsRepository
from app.modules.settings.dto import UpdateAccessSettingsDto
from app.modules.users.dto import (
    CabinetSignInMethod,
    CreateUserDto,
    RegisterCabinetUserDto,
    RegisterTelegramUserDto,
    UserDto,
)
from app.modules.users.events import CabinetUserRegisteredEvent, TelegramUserRegisteredEvent
from app.modules.users.repository import UserRepository
from app.modules.users.usecases import RegisterCabinetUserUseCase, RegisterTelegramUserUseCase
from tests.fakes.events import RecordingEventPublisher


@pytest.fixture
def invite_repository(session: AsyncSession) -> ReferralInviteRepository:
    return ReferralInviteRepository(session)


@pytest.fixture
def referral_repository(session: AsyncSession) -> ReferralRepository:
    return ReferralRepository(session)


@pytest.fixture
def create_invite(
    invite_repository: ReferralInviteRepository,
    referral_repository: ReferralRepository,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> CreateOwnReferralInviteUseCase:
    return CreateOwnReferralInviteUseCase(
        invite_repository, referral_repository, user_repository, uow
    )


async def _set_mode(
    referral_repository: ReferralRepository,
    uow: UnitOfWork,
    mode: ReferralLinkMode,
    **values: int,
) -> None:
    async with uow:
        await referral_repository.update_settings(
            UpdateReferralSettingsDto(link_mode=mode, **values)  # type: ignore[arg-type]
        )


async def _owner(user_repository: UserRepository, telegram_id: int = 990_001) -> UserDto:
    return await user_repository.create(CreateUserDto(name="owner", telegram_id=telegram_id))


async def _register(
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    uow: UnitOfWork,
    referral_invitations: ReferralInvitations,
    *,
    telegram_id: int,
    referral_code: Optional[str],
) -> tuple[UserDto, Optional[str]]:
    publisher = RecordingEventPublisher()
    use_case = RegisterTelegramUserUseCase(
        user_repository, blacklist_repository, uow, publisher, referral_invitations
    )
    user = await use_case.system(
        RegisterTelegramUserDto(
            telegram_id=telegram_id,
            name="new",
            language=Locale.EN,
            referral_code=referral_code,
        )
    )
    events = [e for e in publisher.events if isinstance(e, TelegramUserRegisteredEvent)]
    return user, events[0].referral_code if events else None


async def _invite(session: AsyncSession, token: str) -> ReferralInvite:
    row = await session.scalar(select(ReferralInvite).where(ReferralInvite.token == token))
    assert row is not None
    await session.refresh(row)
    return row


async def test_a_one_time_link_brings_one_newcomer_and_names_its_owner(
    session: AsyncSession,
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    referral_repository: ReferralRepository,
    referral_invitations: ReferralInvitations,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    owner = await _owner(user_repository)
    invite = await create_invite(owner)
    assert len(invite.token) == INVITE_TOKEN_LENGTH

    first, first_code = await _register(
        user_repository,
        blacklist_repository,
        uow,
        referral_invitations,
        telegram_id=990_101,
        referral_code=invite.token,
    )
    _, second_code = await _register(
        user_repository,
        blacklist_repository,
        uow,
        referral_invitations,
        telegram_id=990_102,
        referral_code=invite.token,
    )

    assert first_code == owner.referral_code
    assert second_code is None
    row = await _invite(session, invite.token)
    assert row.used_by_id == first.id
    assert row.used_at is not None


async def test_an_existing_user_does_not_spend_a_link(
    session: AsyncSession,
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    referral_repository: ReferralRepository,
    referral_invitations: ReferralInvitations,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    owner = await _owner(user_repository)
    invite = await create_invite(owner)
    await user_repository.create(CreateUserDto(name="old", telegram_id=990_201))

    await _register(
        user_repository,
        blacklist_repository,
        uow,
        referral_invitations,
        telegram_id=990_201,
        referral_code=invite.token,
    )

    assert (await _invite(session, invite.token)).used_at is None


async def test_an_expired_link_or_a_blocked_owner_brings_no_referrer(
    session: AsyncSession,
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    referral_repository: ReferralRepository,
    referral_invitations: ReferralInvitations,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    owner = await _owner(user_repository)
    expired = await create_invite(owner)
    await session.execute(
        update(ReferralInvite)
        .where(ReferralInvite.id == expired.id)
        .values(expires_at=datetime_now() - timedelta(minutes=1))
    )
    blocked_owner = await _owner(user_repository, telegram_id=990_002)
    of_blocked = await create_invite(blocked_owner)
    await user_repository.set_blocked(blocked_owner.id, True)

    _, expired_code = await _register(
        user_repository,
        blacklist_repository,
        uow,
        referral_invitations,
        telegram_id=990_301,
        referral_code=expired.token,
    )
    _, blocked_code = await _register(
        user_repository,
        blacklist_repository,
        uow,
        referral_invitations,
        telegram_id=990_302,
        referral_code=of_blocked.token,
    )

    assert expired_code is None
    assert blocked_code is None
    assert (await _invite(session, of_blocked.token)).used_at is None


async def test_a_rolled_back_registration_gives_the_link_back(
    session: AsyncSession,
    user_repository: UserRepository,
    referral_repository: ReferralRepository,
    referral_invitations: ReferralInvitations,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    owner = await _owner(user_repository)
    invite = await create_invite(owner)

    with pytest.raises(RuntimeError):
        async with uow:
            newcomer = await user_repository.create(CreateUserDto(name="new", telegram_id=990_401))
            assert await referral_invitations.redeem(invite.token, newcomer.id, datetime_now())
            raise RuntimeError("registration failed")

    assert (await _invite(session, invite.token)).used_at is None


async def test_a_link_is_spent_once_however_many_claim_it(
    user_repository: UserRepository,
    invite_repository: ReferralInviteRepository,
    referral_repository: ReferralRepository,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    owner = await _owner(user_repository)
    invite = await create_invite(owner)
    first = await user_repository.create(CreateUserDto(name="a", telegram_id=990_501))
    second = await user_repository.create(CreateUserDto(name="b", telegram_id=990_502))
    now = datetime_now()

    assert await invite_repository.claim(invite.token, first.id, now) == owner.id
    assert await invite_repository.claim(invite.token, second.id, now) is None


async def test_one_time_mode_drops_a_permanent_code_and_permanent_mode_keeps_it(
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    referral_repository: ReferralRepository,
    referral_invitations: ReferralInvitations,
    uow: UnitOfWork,
) -> None:
    owner = await _owner(user_repository)
    assert owner.referral_code is not None

    _, kept = await _register(
        user_repository,
        blacklist_repository,
        uow,
        referral_invitations,
        telegram_id=990_601,
        referral_code=owner.referral_code,
    )
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    _, dropped = await _register(
        user_repository,
        blacklist_repository,
        uow,
        referral_invitations,
        telegram_id=990_602,
        referral_code=owner.referral_code,
    )

    assert kept == owner.referral_code
    assert dropped is None


async def test_a_cabinet_registration_spends_the_link_too(
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    referral_repository: ReferralRepository,
    referral_invitations: ReferralInvitations,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    owner = await _owner(user_repository)
    invite = await create_invite(owner)
    publisher = RecordingEventPublisher()
    use_case = RegisterCabinetUserUseCase(
        user_repository, blacklist_repository, uow, publisher, referral_invitations
    )

    await use_case.system(
        RegisterCabinetUserDto(
            name="web",
            language=Locale.EN,
            email="web-invite@example.test",
            method=CabinetSignInMethod.EMAIL,
            referral_code=invite.token,
        )
    )

    [event] = [e for e in publisher.events if isinstance(e, CabinetUserRegisteredEvent)]
    assert event.referral_code == owner.referral_code


async def test_creating_links_needs_the_one_time_mode_and_stops_at_the_limit(
    user_repository: UserRepository,
    invite_repository: ReferralInviteRepository,
    referral_repository: ReferralRepository,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    async with uow:  # committed, so the refused call's rollback below keeps it
        owner = await _owner(user_repository)
    with pytest.raises(ConflictError) as disabled:
        await create_invite(owner)
    assert disabled.value.code is ErrorCode.REFERRAL_INVITES_DISABLED

    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME, invite_max_active=2)
    await create_invite(owner)
    await create_invite(owner)
    with pytest.raises(ConflictError) as limit:
        await create_invite(owner)
    assert limit.value.code is ErrorCode.REFERRAL_INVITE_LIMIT

    live = await ListOwnReferralInvitesUseCase(invite_repository, uow)(owner)
    assert len(live) == 2
    assert live[0].expires_at > datetime_now() + timedelta(hours=23)


async def test_own_stats_hide_the_permanent_code_in_the_one_time_mode(
    user_repository: UserRepository,
    referral_repository: ReferralRepository,
    uow: UnitOfWork,
) -> None:
    owner = await _owner(user_repository)
    stats = GetOwnReferralStatsUseCase(referral_repository, user_repository, uow)

    assert (await stats(owner)).referral_code == owner.referral_code
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    result = await stats(owner)
    assert result.referral_code is None
    assert result.program.link_mode is ReferralLinkMode.ONE_TIME


async def test_invite_only_admits_a_live_link_and_refuses_a_spent_one_or_a_permanent_code(
    user_repository: UserRepository,
    referral_repository: ReferralRepository,
    settings_repository: SettingsRepository,
    ad_link_repository: AdLinkRepository,
    invite_repository: ReferralInviteRepository,
    referral_invitations: ReferralInvitations,
    create_invite: CreateOwnReferralInviteUseCase,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await settings_repository.update_access_settings(
            UpdateAccessSettingsDto(mode=AccessMode.INVITED)
        )
    await _set_mode(referral_repository, uow, ReferralLinkMode.ONE_TIME)
    owner = await _owner(user_repository)
    invite = await create_invite(owner)
    check = CheckRegistrationAccessUseCase(
        GetAccessSettingsUseCase(settings_repository, uow),
        user_repository,
        ad_link_repository,
        referral_invitations,
        uow,
    )

    async def denial(code: Optional[str]) -> Optional[AccessDenial]:
        return await check.system(
            CheckRegistrationAccessDto(
                channel=AdLinkChannel.BOT, telegram_id=990_701, referral_code=code
            )
        )

    assert await denial(invite.token) is None
    assert await denial(owner.referral_code) is AccessDenial.INVITE_ONLY
    spender = await user_repository.create(CreateUserDto(name="s", telegram_id=990_702))
    await invite_repository.claim(invite.token, spender.id, datetime_now())
    assert await denial(invite.token) is AccessDenial.INVITE_ONLY


async def test_pruning_drops_only_unused_links_expired_a_week_ago(
    session: AsyncSession,
    user_repository: UserRepository,
    invite_repository: ReferralInviteRepository,
    uow: UnitOfWork,
) -> None:
    owner = await _owner(user_repository)
    now = datetime_now()
    long_expired = await invite_repository.create(owner.id, "OLDUNUSED001", now - timedelta(days=8))
    recent = await invite_repository.create(owner.id, "NEWUNUSED001", now - timedelta(days=1))
    spent = await invite_repository.create(owner.id, "OLDSPENT0001", now - timedelta(days=8))
    await session.execute(
        update(ReferralInvite).where(ReferralInvite.id == spent.id).values(used_at=now)
    )

    await PruneReferralInvitesUseCase(invite_repository, uow).system()

    left = set(await session.scalars(select(ReferralInvite.id)))
    assert long_expired.id not in left
    assert {recent.id, spent.id} <= left
