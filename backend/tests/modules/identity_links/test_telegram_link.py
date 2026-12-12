import httpx
import pytest
from redis.asyncio import Redis

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.uow import UnitOfWork
from app.modules.auth.repository import SessionRepository
from app.modules.cabinet_auth.deeplink_store import DeeplinkStore
from app.modules.cabinet_auth.dto import BotSignInGrantDto, InviteCodesDto, TelegramProfileDto
from app.modules.cabinet_auth.usecases import IssueBotSignInLinkUseCase
from app.modules.identity_links.usecases.describe_telegram_link import DescribeTelegramLinkUseCase
from app.modules.settings.dto import UpdateBotSettingsDto, UpdateCabinetAuthSettingsDto
from app.modules.settings.repository import SettingsRepository
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository
from tests.modules.identity_links.conftest import bearer

LINK_DEEPLINK = f"{API_V1}/users/me/identities/telegram/deeplink"
LINK_SIGNIN = f"{API_V1}/users/me/identities/telegram/signin"
_PROFILE = TelegramProfileDto(telegram_id=8118, name="Ann", username="ann", language="en")


@pytest.fixture
def store(redis: Redis) -> DeeplinkStore:
    return DeeplinkStore(redis)


@pytest.fixture
async def telegram_enabled(settings_repository: SettingsRepository, uow: UnitOfWork) -> None:
    async with uow:
        await settings_repository.update_cabinet_auth_settings(
            UpdateCabinetAuthSettingsDto(telegram_enabled=True)
        )
        await settings_repository.update_bot_settings(UpdateBotSettingsDto(token="1:abc"))


@pytest.fixture
async def me(user_repository: UserRepository) -> UserDto:
    return await user_repository.create(CreateUserDto(name="me", email="me@gmail.com"))


@pytest.fixture
async def headers(
    me: UserDto, session_repository: SessionRepository, config: AppConfig
) -> dict[str, str]:
    return await bearer(me.id, session_repository, config)


@pytest.mark.usefixtures("telegram_enabled")
async def test_link_free_telegram(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    config: AppConfig,
    store: DeeplinkStore,
    user_repository: UserRepository,
    me: UserDto,
    headers: dict[str, str],
) -> None:
    async def _username(token: str, proxy: object) -> str:
        return "shop_bot"

    monkeypatch.setattr("app.modules.settings.telegram_status.fetch_bot_username", _username)
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")

    response = await client.post(LINK_DEEPLINK, headers=headers)
    assert response.status_code == 200
    start = response.json()["bot_url"].rsplit("webauth_", 1)[1]
    ticket = await store.peek(start)
    assert ticket is not None and ticket.link_user_id == me.id

    link = await IssueBotSignInLinkUseCase(store, config).execute(start, _PROFILE)
    assert link is not None and link.url.startswith("https://cabinet.example.com/link/bot#token=")

    done = await client.post(
        LINK_SIGNIN, json={"token": link.url.split("token=", 1)[1]}, headers=headers
    )
    assert done.status_code == 200
    assert done.json()["status"] == "linked"
    linked = await user_repository.find_by_id(me.id)
    assert linked is not None and linked.telegram_id == _PROFILE.telegram_id


@pytest.mark.usefixtures("telegram_enabled")
async def test_link_signin_rejects_login_grant(
    client: httpx.AsyncClient, store: DeeplinkStore, headers: dict[str, str]
) -> None:
    token = await store.issue_signin(BotSignInGrantDto(profile=_PROFILE, codes=InviteCodesDto()))
    response = await client.post(LINK_SIGNIN, json={"token": token}, headers=headers)
    assert response.status_code == 400
    assert response.json()["code"] == "DEEPLINK_EXPIRED"


@pytest.mark.usefixtures("telegram_enabled")
async def test_link_signin_other_user_rejected(
    client: httpx.AsyncClient, store: DeeplinkStore, me: UserDto, headers: dict[str, str]
) -> None:
    token = await store.issue_signin(
        BotSignInGrantDto(profile=_PROFILE, codes=InviteCodesDto(), link_user_id=me.id + 1000)
    )
    response = await client.post(LINK_SIGNIN, json={"token": token}, headers=headers)
    assert response.status_code == 400
    assert response.json()["code"] == "DEEPLINK_EXPIRED"
    # the wrong account's attempt leaves the link for its own account
    assert await store.peek_signin(token) is not None


async def test_link_routes_need_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.post(LINK_DEEPLINK)).status_code == 401
    assert (await client.post(LINK_SIGNIN, json={"token": "x" * 43})).status_code == 401


LINK_CHECK = f"{API_V1}/users/me/identities/telegram/actions/check"


@pytest.fixture
def shop_bot(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _username(token: str, proxy: object) -> str:
        return "shop_bot"

    monkeypatch.setattr("app.modules.settings.telegram_status.fetch_bot_username", _username)


async def _confirm_request(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    response = await client.post(LINK_DEEPLINK, json={"confirm_in_bot": True}, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["bot_url"].endswith(f"webauth_{body['token']}")
    return str(body["token"])


@pytest.mark.usefixtures("telegram_enabled", "shop_bot")
async def test_link_confirmed_in_bot_finishes_in_the_asking_tab(
    client: httpx.AsyncClient,
    store: DeeplinkStore,
    user_repository: UserRepository,
    me: UserDto,
    headers: dict[str, str],
) -> None:
    start = await _confirm_request(client, headers)

    pending = await client.post(LINK_CHECK, json={"token": start}, headers=headers)
    assert pending.status_code == 200
    assert pending.json() == {"result": None}

    assert await store.answer(start, _PROFILE, link=True) is True
    done = await client.post(LINK_CHECK, json={"token": start}, headers=headers)
    assert done.status_code == 200
    assert done.json()["result"]["status"] == "linked"
    linked = await user_repository.find_by_id(me.id)
    assert linked is not None and linked.telegram_id == _PROFILE.telegram_id

    # spent: a second poll links nothing
    again = await client.post(LINK_CHECK, json={"token": start}, headers=headers)
    assert again.status_code == 400
    assert again.json()["code"] == "DEEPLINK_EXPIRED"


@pytest.mark.usefixtures("telegram_enabled", "shop_bot")
async def test_link_declined_in_bot(
    client: httpx.AsyncClient,
    store: DeeplinkStore,
    user_repository: UserRepository,
    me: UserDto,
    headers: dict[str, str],
) -> None:
    start = await _confirm_request(client, headers)

    assert await store.answer(start, None, link=True) is True
    # the first answer stands: a later confirm can't overturn it
    assert await store.answer(start, _PROFILE, link=True) is False
    response = await client.post(LINK_CHECK, json={"token": start}, headers=headers)
    assert response.status_code == 400
    assert response.json()["code"] == "DEEPLINK_DECLINED"
    unlinked = await user_repository.find_by_id(me.id)
    assert unlinked is not None and unlinked.telegram_id is None


@pytest.mark.usefixtures("telegram_enabled")
async def test_link_check_by_another_account_is_refused(
    client: httpx.AsyncClient,
    store: DeeplinkStore,
    me: UserDto,
    headers: dict[str, str],
) -> None:
    start = await store.create(InviteCodesDto(), me.id + 1000, confirm_in_bot=True)
    waiting = await client.post(LINK_CHECK, json={"token": start}, headers=headers)
    assert waiting.json()["code"] == "DEEPLINK_EXPIRED"

    assert await store.answer(start, _PROFILE, link=True) is True
    answered = await client.post(LINK_CHECK, json={"token": start}, headers=headers)
    assert answered.json()["code"] == "DEEPLINK_EXPIRED"
    # left for the account that asked
    assert await store.peek_answer(start) is not None


@pytest.mark.usefixtures("telegram_enabled")
async def test_link_check_ignores_an_old_style_ticket(
    client: httpx.AsyncClient, store: DeeplinkStore, me: UserDto, headers: dict[str, str]
) -> None:
    start = await store.create(InviteCodesDto(), me.id)
    # the bot answers only a ticket asked to confirm in the bot
    assert await store.answer(start, _PROFILE, link=True) is False
    response = await client.post(LINK_CHECK, json={"token": start}, headers=headers)
    assert response.json()["code"] == "DEEPLINK_EXPIRED"


async def test_confirm_ticket_never_becomes_a_link_url(
    store: DeeplinkStore, config: AppConfig, monkeypatch: pytest.MonkeyPatch, me: UserDto
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    start = await store.create(InviteCodesDto(), me.id, confirm_in_bot=True)
    assert await IssueBotSignInLinkUseCase(store, config).execute(start, _PROFILE) is None


async def test_describe_shows_a_masked_email(
    store: DeeplinkStore, user_repository: UserRepository, uow: UnitOfWork, me: UserDto
) -> None:
    start = await store.create(InviteCodesDto(), me.id, confirm_in_bot=True)
    request = await DescribeTelegramLinkUseCase(store, user_repository, uow).execute(start)
    assert request is not None
    assert request.user_id == me.id
    assert request.account == "m***@gmail.com"
    # a sign-in ticket or an old-style link isn't described
    plain = await store.create(InviteCodesDto(), me.id)
    assert await DescribeTelegramLinkUseCase(store, user_repository, uow).execute(plain) is None


async def test_check_route_needs_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.post(LINK_CHECK, json={"token": "x" * 43})).status_code == 401
