import httpx
import pytest
from redis.asyncio import Redis

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.db.uow import UnitOfWork
from app.core.enums import Role, SessionAudience
from app.modules.auth.repository import SessionRepository
from app.modules.cabinet_auth.deeplink_store import DeeplinkStore
from app.modules.cabinet_auth.dto import TelegramProfileDto
from app.modules.settings.dto import (
    UpdateBotSettingsDto,
    UpdateCabinetAuthSettingsDto,
    UpdateEmailSettingsDto,
    UpdateOAuthSettingsDto,
)
from app.modules.settings.repository import SettingsRepository
from app.modules.users.dto import CreateUserDto, UserDto
from app.modules.users.repository import UserRepository
from tests.fakes.dispatch import RecordingDispatch
from tests.modules.identity_links.conftest import bearer

IDENTITIES = f"{API_V1}/auth/identities"
CABINET_IDENTITIES = f"{API_V1}/users/me/identities"
_PROFILE = TelegramProfileDto(telegram_id=9119, name="Boss", username="boss", language="en")


@pytest.fixture
def store(redis: Redis) -> DeeplinkStore:
    return DeeplinkStore(redis)


@pytest.fixture
async def boss(user_repository: UserRepository) -> UserDto:
    return await user_repository.create(CreateUserDto(name="boss", login="boss", role=Role.ADMIN))


@pytest.fixture
async def headers(
    boss: UserDto, session_repository: SessionRepository, config: AppConfig
) -> dict[str, str]:
    return await bearer(boss.id, session_repository, config, SessionAudience.DASHBOARD)


@pytest.fixture
async def bot_configured(
    settings_repository: SettingsRepository, uow: UnitOfWork, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _username(token: str, proxy: object) -> str:
        return "shop_bot"

    monkeypatch.setattr("app.modules.settings.telegram_status.fetch_bot_username", _username)
    async with uow:
        # every Telegram sign-in is off: the link is for the bot and notifications
        await settings_repository.update_cabinet_auth_settings(
            UpdateCabinetAuthSettingsDto(telegram_enabled=False)
        )
        await settings_repository.update_bot_settings(
            UpdateBotSettingsDto(token="1:abc", secret_token="secret")
        )


@pytest.fixture
async def email_enabled(settings_repository: SettingsRepository, uow: UnitOfWork) -> None:
    async with uow:
        await settings_repository.update_cabinet_auth_settings(
            UpdateCabinetAuthSettingsDto(email_enabled=True)
        )
        await settings_repository.update_email_settings(
            UpdateEmailSettingsDto(host="smtp.example.com", from_address="shop@example.com")
        )


async def _start(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    response = await client.post(f"{IDENTITIES}/telegram/deeplink", headers=headers)
    assert response.status_code == 200
    return str(response.json()["token"])


async def test_nothing_set_up_lists_nothing(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    config: AppConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", None)
    response = await client.get(IDENTITIES, headers=headers)

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "cabinet_profile_url": None}


@pytest.mark.usefixtures("bot_configured", "email_enabled")
async def test_lists_what_can_be_connected(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    settings_repository: SettingsRepository,
    uow: UnitOfWork,
    config: AppConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    async with uow:
        # Yandex is switched on without credentials: it can't be connected
        await settings_repository.update_cabinet_auth_settings(
            UpdateCabinetAuthSettingsDto(google_enabled=True, yandex_enabled=True)
        )
        await settings_repository.update_oauth_settings(
            UpdateOAuthSettingsDto(google_client_id="id", google_client_secret="secret")
        )

    body = (await client.get(IDENTITIES, headers=headers)).json()

    assert [(item["kind"], item["link_flow"]) for item in body["items"]] == [
        ("TELEGRAM", "BOT"),
        ("EMAIL", "CODE"),
        ("GOOGLE", "CABINET"),
    ]
    assert not any(item["linked"] or item["dashboard_sign_in"] for item in body["items"])
    assert body["cabinet_profile_url"] == "https://cabinet.example.com/profile"


async def test_a_linked_method_stays_listed_once_switched_off(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
) -> None:
    staff = await user_repository.create(
        CreateUserDto(name="b", login="b", role=Role.ADMIN, email="b@gmail.com", telegram_id=9120)
    )
    own = await bearer(staff.id, session_repository, config, SessionAudience.DASHBOARD)

    body = (await client.get(IDENTITIES, headers=own)).json()

    assert body["items"] == [
        {
            "kind": "TELEGRAM",
            "linked": True,
            "label": "9120",
            "link_flow": None,
            "dashboard_sign_in": False,
        },
        {
            "kind": "EMAIL",
            "linked": True,
            "label": "b@gmail.com",
            "link_flow": None,
            "dashboard_sign_in": False,
        },
    ]


@pytest.mark.usefixtures("bot_configured")
async def test_telegram_linked_through_the_bot(
    client: httpx.AsyncClient,
    store: DeeplinkStore,
    user_repository: UserRepository,
    boss: UserDto,
    headers: dict[str, str],
) -> None:
    start = await _start(client, headers)
    check = f"{IDENTITIES}/telegram/actions/check"
    waiting = await client.post(check, json={"token": start}, headers=headers)
    assert waiting.json() == {"result": None}

    assert await store.answer(start, _PROFILE, link=True) is True
    done = await client.post(check, json={"token": start}, headers=headers)

    assert (done.status_code, done.json()["result"]["status"]) == (200, "linked")
    fresh = await user_repository.find_by_id(boss.id)
    assert fresh is not None and fresh.telegram_id == _PROFILE.telegram_id


@pytest.mark.usefixtures("bot_configured")
async def test_telegram_signing_into_the_dashboard_links_by_its_own_sign_in(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    settings_repository: SettingsRepository,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await settings_repository.update_oauth_settings(
            UpdateOAuthSettingsDto(
                telegram_client_id="1", telegram_client_secret="s", telegram_enabled=True
            )
        )

    items = (await client.get(IDENTITIES, headers=headers)).json()["items"]

    assert items[0] | {"label": None} == {
        "kind": "TELEGRAM",
        "linked": False,
        "label": None,
        "link_flow": "OAUTH",
        "dashboard_sign_in": True,
    }


@pytest.mark.usefixtures("bot_configured")
async def test_the_bot_refusing_a_taken_telegram_ends_the_wait(
    client: httpx.AsyncClient, store: DeeplinkStore, headers: dict[str, str]
) -> None:
    start = await _start(client, headers)
    assert await store.answer(start, None, link=True, taken=True) is True

    response = await client.post(
        f"{IDENTITIES}/telegram/actions/check", json={"token": start}, headers=headers
    )

    assert (response.status_code, response.json()["code"]) == (409, "MERGE_ACCOUNT_PRIVILEGED")


@pytest.mark.usefixtures("bot_configured")
async def test_a_customers_telegram_is_refused(
    client: httpx.AsyncClient,
    store: DeeplinkStore,
    user_repository: UserRepository,
    boss: UserDto,
    headers: dict[str, str],
) -> None:
    customer = await user_repository.create(
        CreateUserDto(name="client", telegram_id=_PROFILE.telegram_id)
    )
    start = await _start(client, headers)
    await store.answer(start, _PROFILE, link=True)

    response = await client.post(
        f"{IDENTITIES}/telegram/actions/check", json={"token": start}, headers=headers
    )

    assert (response.status_code, response.json()["code"]) == (409, "MERGE_ACCOUNT_PRIVILEGED")
    fresh = await user_repository.find_by_id(boss.id)
    kept = await user_repository.find_by_id(customer.id)
    assert fresh is not None and fresh.telegram_id is None
    assert kept is not None and kept.telegram_id == _PROFILE.telegram_id


@pytest.mark.usefixtures("bot_configured")
async def test_a_cabinet_session_cannot_finish_a_dashboard_link(
    client: httpx.AsyncClient,
    store: DeeplinkStore,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    boss: UserDto,
    headers: dict[str, str],
    config: AppConfig,
) -> None:
    # a Telegram signs into the dashboard, so a mailbox must not be enough to set one
    cabinet = await bearer(boss.id, session_repository, config)
    start = await _start(client, headers)
    await store.answer(start, _PROFILE, link=True)

    for url in (
        f"{IDENTITIES}/telegram/actions/check",
        f"{CABINET_IDENTITIES}/telegram/actions/check",
    ):
        response = await client.post(url, json={"token": start}, headers=cabinet)
        assert response.status_code == 403
    fresh = await user_repository.find_by_id(boss.id)
    assert fresh is not None and fresh.telegram_id is None


@pytest.mark.usefixtures("email_enabled")
async def test_email_linked_and_unlinked(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    boss: UserDto,
    headers: dict[str, str],
) -> None:
    sent = await client.post(
        f"{IDENTITIES}/email/code", json={"email": "boss@gmail.com"}, headers=headers
    )
    assert sent.status_code == 204
    code = next(
        c for c in email_dispatch.messages[-1]["text"].split() if c.isdigit() and len(c) == 6
    )
    linked = await client.post(
        f"{IDENTITIES}/email/verify",
        json={"email": "boss@gmail.com", "code": code},
        headers=headers,
    )
    assert (linked.status_code, linked.json()["status"]) == (200, "linked")

    # the only cabinet method: the dashboard is signed into another way
    assert (await client.delete(f"{IDENTITIES}/email", headers=headers)).status_code == 204
    fresh = await user_repository.find_by_id(boss.id)
    assert fresh is not None and fresh.email is None


async def test_unlinking_the_email_ends_cabinet_sessions_only(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
    boss: UserDto,
    headers: dict[str, str],
) -> None:
    await user_repository.set_email(boss.id, "boss@gmail.com")
    cabinet = await bearer(boss.id, session_repository, config)
    assert (await client.get(CABINET_IDENTITIES, headers=cabinet)).status_code == 200

    assert (await client.delete(f"{IDENTITIES}/email", headers=headers)).status_code == 204

    assert (await client.get(CABINET_IDENTITIES, headers=cabinet)).status_code == 401
    assert (await client.get(IDENTITIES, headers=headers)).status_code == 200


@pytest.mark.usefixtures("email_enabled")
async def test_staff_email_skips_the_sign_up_domain_allowlist(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    boss: UserDto,
    headers: dict[str, str],
) -> None:
    # example.org is outside the default allowlist, which only screens new customers
    await client.post(
        f"{IDENTITIES}/email/code", json={"email": "boss@example.org"}, headers=headers
    )
    code = next(
        c for c in email_dispatch.messages[-1]["text"].split() if c.isdigit() and len(c) == 6
    )
    response = await client.post(
        f"{IDENTITIES}/email/verify",
        json={"email": "boss@example.org", "code": code},
        headers=headers,
    )

    assert (response.status_code, response.json()["status"]) == (200, "linked")
    fresh = await user_repository.find_by_id(boss.id)
    assert fresh is not None and fresh.email == "boss@example.org"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "", None),
        ("POST", "/email/code", {"email": "a@gmail.com"}),
        ("POST", "/email/verify", {"email": "a@gmail.com", "code": "123456"}),
        ("DELETE", "/email", None),
        ("POST", "/telegram/deeplink", None),
        ("POST", "/telegram/actions/check", {"token": "x"}),
    ],
)
async def test_only_a_dashboard_session_gets_in(
    client: httpx.AsyncClient,
    session_repository: SessionRepository,
    boss: UserDto,
    config: AppConfig,
    method: str,
    path: str,
    body: object,
) -> None:
    cabinet = await bearer(boss.id, session_repository, config)

    assert (await client.request(method, IDENTITIES + path, json=body)).status_code == 401
    refused = await client.request(method, IDENTITIES + path, json=body, headers=cabinet)
    assert (refused.status_code, refused.json()["code"]) == (403, "SESSION_AUDIENCE_MISMATCH")


@pytest.mark.parametrize("route", ["own", "card", "replace"])
async def test_changing_ones_own_telegram_keeps_the_request_session(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
    route: str,
) -> None:
    owner = await user_repository.create(
        CreateUserDto(
            name="o", login="tgowner", role=Role.OWNER, password_hash="h", telegram_id=8_811
        )
    )
    dashboard = SessionAudience.DASHBOARD
    other = await bearer(owner.id, session_repository, config, dashboard, device="other")
    own = await bearer(owner.id, session_repository, config, dashboard)

    if route == "own":
        response = await client.delete(f"{API_V1}/auth/oauth/telegram", headers=own)
    elif route == "card":
        response = await client.delete(f"{API_V1}/users/{owner.id}/telegram", headers=own)
    else:
        response = await client.put(
            f"{API_V1}/users/{owner.id}/telegram", json={"telegram_id": 8_812}, headers=own
        )

    assert response.is_success
    assert (await client.get(f"{API_V1}/users/me", headers=other)).status_code == 401
    assert (await client.get(f"{API_V1}/users/me", headers=own)).status_code == 200
