from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.public import get_auth_context
from app.core.config import AppConfig
from app.core.db.models.user import User
from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, PurchaseChannel, Role, SessionAudience
from app.core.security import create_access_token, hash_refresh_token
from app.core.utils.time import datetime_now
from app.modules.account_merge.rules import merged_user_fields
from app.modules.api_tokens.repository import ApiTokenRepository
from app.modules.auth.dto import CreateSessionDto
from app.modules.auth.repository import SessionRepository
from app.modules.blacklist import BlacklistRepository
from app.modules.referrals import ReferralInvitations
from app.modules.users.dto import CreateUserDto, RegisterTelegramUserDto, UserDto
from app.modules.users.last_seen import last_seen_is_stale
from app.modules.users.repository import UserRepository
from app.modules.users.usecases import RegisterTelegramUserUseCase
from tests.api.dependencies.test_public import _credentials, _fake_request
from tests.fakes.events import RecordingEventPublisher

_NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


async def _seen(session: AsyncSession, user_id: int) -> tuple[object, object]:
    row = (
        await session.execute(
            select(User.last_seen_at, User.last_seen_channel)
            .where(User.id == user_id)
            .execution_options(populate_existing=True)
        )
    ).one()
    return row.last_seen_at, row.last_seen_channel


def test_stale_after_the_interval_or_on_another_channel() -> None:
    fresh = UserDto(
        id=1,
        name="n",
        last_seen_at=_NOW - timedelta(seconds=30),
        last_seen_channel=PurchaseChannel.BOT,
    )
    assert not last_seen_is_stale(fresh, PurchaseChannel.BOT, _NOW)
    assert last_seen_is_stale(fresh, PurchaseChannel.CABINET, _NOW)
    assert last_seen_is_stale(fresh, PurchaseChannel.BOT, _NOW + timedelta(seconds=30))
    assert last_seen_is_stale(UserDto(id=1, name="n"), PurchaseChannel.BOT, _NOW)


async def test_bot_message_records_activity_at_most_once_a_minute(
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    uow: UnitOfWork,
    session: AsyncSession,
    referral_invitations: ReferralInvitations,
) -> None:
    use_case = RegisterTelegramUserUseCase(
        user_repository, blacklist_repository, uow, RecordingEventPublisher(), referral_invitations
    )
    message = RegisterTelegramUserDto(
        telegram_id=7801, name="Bob", language=Locale.EN, seen_in_bot=True
    )

    user = await use_case.system(message)  # registration
    first_at, channel = await _seen(session, user.id)
    assert first_at is not None and channel is PurchaseChannel.BOT

    await use_case.system(message)
    assert (await _seen(session, user.id))[0] == first_at

    await session.execute(
        update(User)
        .where(User.id == user.id)
        .values(last_seen_at=datetime_now() - timedelta(minutes=2))
    )
    returned = await use_case.system(message)
    later_at, _ = await _seen(session, user.id)
    assert later_at is not None and later_at > first_at  # type: ignore[operator]
    assert returned.last_seen_at == later_at


async def test_cabinet_request_records_activity_dashboard_does_not(
    user_repository: UserRepository,
    session_repository: SessionRepository,
    api_token_repository: ApiTokenRepository,
    uow: UnitOfWork,
    config: AppConfig,
    session: AsyncSession,
) -> None:
    async with uow:
        user = await user_repository.create(
            CreateUserDto(name="c", telegram_id=7802, role=Role.USER, language=Locale.EN)
        )
    for audience in (SessionAudience.DASHBOARD, SessionAudience.CABINET):
        db_session = await session_repository.create(
            CreateSessionDto(
                user_id=user.id,
                refresh_token_hash=hash_refresh_token(f"t-{audience}"),
                ip_address="203.0.113.1",
                user_agent=None,
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                audience=audience,
            )
        )
        token = create_access_token(user.id, db_session.id, config.jwt_secret.get_secret_value())
        await get_auth_context.__dishka_orig_func__(
            _fake_request(),
            config,
            user_repository,
            session_repository,
            api_token_repository,
            uow,
            _credentials(token),
        )
        seen_at, channel = await _seen(session, user.id)
        if audience is SessionAudience.DASHBOARD:
            assert seen_at is None
        else:
            assert seen_at is not None and channel is PurchaseChannel.CABINET


async def test_sort_by_last_seen_puts_never_seen_users_last(
    user_repository: UserRepository, uow: UnitOfWork
) -> None:
    old = await user_repository.create(CreateUserDto(name="old", telegram_id=7811))
    new = await user_repository.create(CreateUserDto(name="new", telegram_id=7812))
    never = await user_repository.create(CreateUserDto(name="never", telegram_id=7813))
    await user_repository.touch_last_seen(old.id, PurchaseChannel.BOT, _NOW - timedelta(hours=1))
    await user_repository.touch_last_seen(new.id, PurchaseChannel.CABINET, _NOW)

    for descending, expected in ((True, [new.id, old.id]), (False, [old.id, new.id])):
        items, _ = await user_repository.list_filtered(
            roles=[Role.USER], sort="last_seen", descending=descending, page_size=500
        )
        ids = [item.id for item in items if item.id in (old.id, new.id, never.id)]
        assert ids == [*expected, never.id]


async def test_anonymize_clears_last_seen(
    user_repository: UserRepository, uow: UnitOfWork, session: AsyncSession
) -> None:
    user = await user_repository.create(CreateUserDto(name="c", telegram_id=7821))
    await user_repository.touch_last_seen(user.id, PurchaseChannel.BOT, _NOW)

    await user_repository.anonymize(user.id)

    assert await _seen(session, user.id) == (None, None)


def test_merge_keeps_the_later_activity() -> None:
    earlier = UserDto(
        id=1,
        name="a",
        last_seen_at=_NOW - timedelta(days=1),
        last_seen_channel=PurchaseChannel.CABINET,
    )
    later = UserDto(id=2, name="b", last_seen_at=_NOW, last_seen_channel=PurchaseChannel.BOT)
    never = UserDto(id=3, name="c")

    for source, target in ((earlier, later), (later, earlier), (later, never), (never, later)):
        merged = merged_user_fields(source, target, {})
        assert (merged.last_seen_at, merged.last_seen_channel) == (_NOW, PurchaseChannel.BOT)


async def test_cabinet_telegram_sign_in_is_not_bot_activity(
    user_repository: UserRepository,
    blacklist_repository: BlacklistRepository,
    uow: UnitOfWork,
    session: AsyncSession,
    referral_invitations: ReferralInvitations,
) -> None:
    use_case = RegisterTelegramUserUseCase(
        user_repository, blacklist_repository, uow, RecordingEventPublisher(), referral_invitations
    )
    message = RegisterTelegramUserDto(telegram_id=7831, name="Bob", language=Locale.EN)

    user = await use_case.system(message)
    await use_case.system(message)

    assert await _seen(session, user.id) == (None, None)


async def test_concurrent_touches_write_once(
    user_repository: UserRepository, uow: UnitOfWork, session: AsyncSession
) -> None:
    user = await user_repository.create(CreateUserDto(name="c", telegram_id=7841))
    await user_repository.touch_last_seen(user.id, PurchaseChannel.CABINET, _NOW)

    await user_repository.touch_last_seen(
        user.id, PurchaseChannel.CABINET, _NOW + timedelta(seconds=5)
    )
    assert await _seen(session, user.id) == (_NOW, PurchaseChannel.CABINET)

    await user_repository.touch_last_seen(user.id, PurchaseChannel.BOT, _NOW + timedelta(seconds=5))
    assert await _seen(session, user.id) == (_NOW + timedelta(seconds=5), PurchaseChannel.BOT)
