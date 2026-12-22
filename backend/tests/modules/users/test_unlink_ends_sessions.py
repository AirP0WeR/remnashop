from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from dishka import AsyncContainer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.enums import OAuthProvider, Role, SessionAudience
from app.core.utils.time import datetime_now
from app.modules.auth.dto import CreateSessionDto
from app.modules.auth.repository import SessionRepository
from app.modules.oauth.dto import OAuthCallbackDto, OAuthDisconnectDto
from app.modules.oauth.providers.state_store import OAuthFlowPurpose, OAuthStateStore
from app.modules.oauth.usecases import (
    OAuthConnectCallbackUseCase,
    OAuthDisconnectUseCase,
    oauth_connect_callback,
)
from app.modules.users.dto import BindTelegramDto, CreateUserDto, UnbindTelegramDto, UserDto
from app.modules.users.repository import UserRepository
from app.modules.users.usecases import BindTelegramIdUseCase, UnbindTelegramIdUseCase
from tests.fakes.container import make_test_container
from tests.modules.oauth.test_telegram_identity import _FakeClient

IP = "127.0.0.1"


@pytest.fixture
async def request_container(
    session: AsyncSession, config: AppConfig
) -> AsyncIterator[AsyncContainer]:
    container = make_test_container(session, config)
    async with container() as request:
        yield request
    await container.close()


@pytest.fixture
async def owner(user_repository: UserRepository) -> UserDto:
    owner = await user_repository.create(
        CreateUserDto(name="owner", login="unlinkowner", role=Role.OWNER, telegram_id=91_000)
    )
    # a password left to sign in with
    return owner.model_copy(update={"password_hash": "hash"})


async def _sign_in(sessions: SessionRepository, user: UserDto, device: str = "thief") -> int:
    """A dashboard and a cabinet session; returns the dashboard one."""
    ids = {}
    for audience in SessionAudience:
        row = await sessions.create(
            CreateSessionDto(
                user_id=user.id,
                refresh_token_hash=f"unlink-{user.id}-{audience}-{device}",
                ip_address=IP,
                user_agent=None,
                expires_at=datetime_now() + timedelta(days=1),
                audience=audience,
            )
        )
        ids[audience] = row.id
    return ids[SessionAudience.DASHBOARD]


async def _left(sessions: SessionRepository, user: UserDto) -> list[int]:
    return [row.id for row in await sessions.list_active_by_user(user.id)]


@pytest.mark.parametrize("role", [Role.USER, Role.ADMIN])
async def test_unbinding_anothers_telegram_ends_all_their_sessions(
    request_container, user_repository, session_repository, owner, role
) -> None:
    target = await user_repository.create(
        CreateUserDto(
            name="t", login="unlinktarget", role=role, password_hash="h", telegram_id=91_001
        )
    )
    await _sign_in(session_repository, target)
    own = await _sign_in(session_repository, owner)

    use_case = await request_container.get(UnbindTelegramIdUseCase)
    await use_case(
        owner, UnbindTelegramDto(user_id=target.id, client_ip=IP, current_session_id=own)
    )

    assert await _left(session_repository, target) == []
    assert own in await _left(session_repository, owner)


async def test_replacing_a_telegram_ends_the_customers_sessions(
    request_container, user_repository, session_repository, owner
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", telegram_id=91_002))
    await _sign_in(session_repository, customer)

    use_case = await request_container.get(BindTelegramIdUseCase)
    await use_case(owner, BindTelegramDto(user_id=customer.id, telegram_id=91_003, client_ip=IP))

    assert await _left(session_repository, customer) == []


async def test_binding_a_first_telegram_keeps_the_sessions(
    request_container, user_repository, session_repository, owner
) -> None:
    customer = await user_repository.create(CreateUserDto(name="c", email="c@x.io"))
    await _sign_in(session_repository, customer)

    use_case = await request_container.get(BindTelegramIdUseCase)
    await use_case(owner, BindTelegramDto(user_id=customer.id, telegram_id=91_004, client_ip=IP))

    assert len(await _left(session_repository, customer)) == len(SessionAudience)


async def test_disconnecting_ones_own_provider_keeps_the_current_session_only(
    request_container, session_repository, owner
) -> None:
    await _sign_in(session_repository, owner)
    own = await _sign_in(session_repository, owner, device="own")

    use_case = await request_container.get(OAuthDisconnectUseCase)
    await use_case(
        owner,
        OAuthDisconnectDto(provider=OAuthProvider.TELEGRAM, client_ip=IP, current_session_id=own),
    )

    assert await _left(session_repository, owner) == [own]


async def test_connecting_another_telegram_keeps_the_current_session_only(
    request_container, session_repository, owner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oauth_connect_callback, "get_oauth_client", lambda *_: _FakeClient())
    await _sign_in(session_repository, owner)
    own = await _sign_in(session_repository, owner, device="own")
    states = await request_container.get(OAuthStateStore)
    state = await states.create(
        provider=OAuthProvider.TELEGRAM,
        purpose=OAuthFlowPurpose.CONNECT,
        user_id=owner.id,
        code_verifier=None,
    )

    use_case = await request_container.get(OAuthConnectCallbackUseCase)
    await use_case(
        owner,
        OAuthCallbackDto(
            provider=OAuthProvider.TELEGRAM,
            code="c",
            state=state,
            client_ip=IP,
            current_session_id=own,
        ),
    )

    assert await _left(session_repository, owner) == [own]
