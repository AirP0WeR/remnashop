from datetime import timedelta
from typing import Final, Optional

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppConfig
from app.core.constants import API_V1, REDIS_KEY_PREFIX
from app.core.db.models.event_outbox import EventOutboxEntry
from app.core.db.uow import UnitOfWork
from app.core.enums import SessionAudience
from app.core.utils.time import datetime_now
from app.modules.auth.session_cookies import SESSION_COOKIES
from app.modules.cabinet_auth.email_codes import email_key
from app.modules.cabinet_auth.email_device import (
    EMAIL_DEVICE_COOKIE,
    is_known_email_device,
    issue_email_device,
)
from app.modules.settings.dto import (
    UpdateAccessSettingsDto,
    UpdateCabinetAuthSettingsDto,
    UpdateEmailSettingsDto,
)
from app.modules.settings.repository import SettingsRepository
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository
from tests.fakes.dispatch import RecordingDispatch

_CODE_URL = f"{API_V1}/auth/email/code"
_VERIFY_URL = f"{API_V1}/auth/email/verify"
_DEVICE_COOKIE: Final[str] = EMAIL_DEVICE_COOKIE


@pytest.fixture(autouse=True)
async def _email_enabled(settings_repository: SettingsRepository, uow: UnitOfWork) -> None:
    async with uow:
        await settings_repository.update_cabinet_auth_settings(
            UpdateCabinetAuthSettingsDto(email_enabled=True)
        )
        await settings_repository.update_email_settings(
            UpdateEmailSettingsDto(host="smtp.example.com", from_address="shop@example.com")
        )


def _code_of(dispatch: RecordingDispatch) -> str:
    return next(c for c in dispatch.messages[-1]["text"].split() if c.isdigit() and len(c) == 6)


async def _request_code(client: httpx.AsyncClient, dispatch: RecordingDispatch, email: str) -> str:
    response = await client.post(_CODE_URL, json={"email": email})
    assert response.status_code == 204
    return _code_of(dispatch)


async def test_request_always_204_and_second_within_a_minute_is_silent(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    settings_repository: SettingsRepository,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await user_repository.create(
            CreateUserDto(name="Blocked", email="blocked@mail.ru", is_blocked=True)
        )
        await settings_repository.update_access_settings(
            UpdateAccessSettingsDto(registration_enabled=False)
        )

    for email in ("blocked@mail.ru", "new@mail.ru"):
        assert (await client.post(_CODE_URL, json={"email": email})).status_code == 204
    assert len(email_dispatch.messages) == 2

    assert (await client.post(_CODE_URL, json={"email": "NEW@Mail.ru"})).status_code == 204
    assert len(email_dispatch.messages) == 2


async def test_request_when_method_disabled(
    client: httpx.AsyncClient,
    settings_repository: SettingsRepository,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await settings_repository.update_cabinet_auth_settings(
            UpdateCabinetAuthSettingsDto(email_enabled=False)
        )
    response = await client.post(_CODE_URL, json={"email": "a@b.c"})
    assert response.status_code == 401
    assert response.json()["code"] == "CABINET_EMAIL_DISABLED"


async def test_verify_signs_in(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch
) -> None:
    code = await _request_code(client, email_dispatch, "ann@mail.ru")

    response = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": code})

    assert response.status_code == 200
    assert response.json()["access_token"]
    assert SESSION_COOKIES[SessionAudience.CABINET].refresh in response.cookies


async def test_verify_wrong_and_missing_code(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch
) -> None:
    missing = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": "123456"})
    assert (missing.status_code, missing.json()["code"]) == (401, "EMAIL_CODE_EXPIRED")

    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    wrong = "000000" if code != "000000" else "111111"
    response = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": wrong})
    assert (response.status_code, response.json()["code"]) == (401, "EMAIL_CODE_INVALID")


async def test_verify_blocked_user(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await user_repository.create(
            CreateUserDto(name="Blocked", email="blocked@mail.ru", is_blocked=True)
        )
    code = await _request_code(client, email_dispatch, "blocked@mail.ru")

    response = await client.post(_VERIFY_URL, json={"email": "blocked@mail.ru", "code": code})

    assert (response.status_code, response.json()["code"]) == (403, "USER_BLOCKED")


async def test_verify_closed_registration(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    settings_repository: SettingsRepository,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await settings_repository.update_access_settings(
            UpdateAccessSettingsDto(registration_enabled=False)
        )
    code = await _request_code(client, email_dispatch, "new@mail.ru")

    response = await client.post(_VERIFY_URL, json={"email": "new@mail.ru", "code": code})

    assert (response.status_code, response.json()["code"]) == (403, "REGISTRATION_CLOSED")


async def test_exhausted_attempts_are_logged(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch, session: AsyncSession
) -> None:
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": wrong})

    entries = list(
        await session.scalars(
            select(EventOutboxEntry).where(
                EventOutboxEntry.event_type == "EmailCodeAttemptsExhaustedEvent"
            )
        )
    )
    assert len(entries) == 1


async def test_daily_wrong_attempt_budget_blocks_verify_and_request(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch, redis: Redis
) -> None:
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    digest = email_key("ann@mail.ru")
    await redis.set(f"{REDIS_KEY_PREFIX}cabinet:email_code_fail:{digest}", 20)

    response = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": code})
    assert (response.status_code, response.json()["code"]) == (401, "EMAIL_CODE_EXPIRED")

    await redis.delete(f"{REDIS_KEY_PREFIX}cabinet:email_code_limit:min:{digest}")
    sent = len(email_dispatch.messages)
    assert (await client.post(_CODE_URL, json={"email": "ann@mail.ru"})).status_code == 204
    assert len(email_dispatch.messages) == sent


async def test_wrong_codes_count_against_the_daily_budget(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch, redis: Redis
) -> None:
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    wrong = "000000" if code != "000000" else "111111"
    await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": wrong})
    key = f"{REDIS_KEY_PREFIX}cabinet:email_code_fail:{email_key('ann@mail.ru')}"
    assert int(await redis.get(key)) == 1


async def test_verify_when_method_disabled(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    settings_repository: SettingsRepository,
    uow: UnitOfWork,
) -> None:
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    async with uow:
        await settings_repository.update_cabinet_auth_settings(
            UpdateCabinetAuthSettingsDto(email_enabled=False)
        )
    response = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": code})
    assert (response.status_code, response.json()["code"]) == (401, "CABINET_EMAIL_DISABLED")


@pytest.mark.parametrize(
    "email",
    ["a@b.c,evil@x.y", "a@b.c;x", "<a@b.c>", 'a"@b.c', "a@b.c:x", "=?utf-8?q?bad?=@gmail.com"],
)
async def test_email_with_header_steering_characters_is_rejected(
    client: httpx.AsyncClient, email: str
) -> None:
    assert (await client.post(_CODE_URL, json={"email": email})).status_code == 422
    verify = await client.post(_VERIFY_URL, json={"email": email, "code": "123456"})
    assert verify.status_code == 422


async def test_alias_shares_the_per_minute_limit(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch
) -> None:
    assert (
        await client.post(_CODE_URL, json={"email": "ivan.petrov@gmail.com"})
    ).status_code == 204
    assert (
        await client.post(_CODE_URL, json={"email": "ivanpetrov+x@gmail.com"})
    ).status_code == 204
    assert len(email_dispatch.messages) == 1


async def test_code_for_an_alias_goes_to_the_accounts_own_address(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await user_repository.create(CreateUserDto(name="Victim", email="victim@mail.ru"))
    assert (await client.post(_CODE_URL, json={"email": "victim+x@mail.ru"})).status_code == 204
    [message] = email_dispatch.messages
    assert message["to"] == "victim@mail.ru"


async def test_alias_code_does_not_reach_an_owner_registered_since(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    # no account yet: the code goes to the alias itself
    code = await _request_code(client, email_dispatch, "ivan+x@mail.ru")
    assert email_dispatch.messages[-1]["to"] == "ivan+x@mail.ru"
    async with uow:
        await user_repository.create(CreateUserDto(name="Ivan", email="ivan@mail.ru"))

    response = await client.post(_VERIFY_URL, json={"email": "ivan+x@mail.ru", "code": code})

    assert (response.status_code, response.json()["code"]) == (409, "EMAIL_TAKEN")


async def test_alias_code_signs_in_its_owner(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    async with uow:
        await user_repository.create(CreateUserDto(name="Ivan", email="ivan@mail.ru"))
    code = await _request_code(client, email_dispatch, "ivan+x@mail.ru")
    assert email_dispatch.messages[-1]["to"] == "ivan@mail.ru"

    response = await client.post(_VERIFY_URL, json={"email": "ivan+x@mail.ru", "code": code})

    assert response.status_code == 200


async def test_first_touch_reaches_the_registration_snapshot(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    user_repository: UserRepository,
    uow: UnitOfWork,
) -> None:
    first_touch = {
        "landing_url": "https://cabinet.example.com/?utm_source=vk",
        "referer": "javascript:alert(1)",
        "utm_source": "vk",
        "utm_campaign": "spring",
        "click_id": "yclid:42",
    }
    response = await client.post(
        _CODE_URL, json={"email": "touch@mail.ru", "first_touch": first_touch}
    )
    assert response.status_code == 204
    code = _code_of(email_dispatch)
    verified = await client.post(_VERIFY_URL, json={"email": "touch@mail.ru", "code": code})
    assert verified.status_code == 200

    async with uow:
        user = await user_repository.find_by_email("touch@mail.ru")
        assert user is not None
        registration = await user_repository.find_registration(user.id)
    assert registration is not None
    assert registration.landing_url == first_touch["landing_url"]
    assert registration.referer is None
    assert (registration.utm_source, registration.utm_campaign, registration.click_id) == (
        "vk",
        "spring",
        "yclid:42",
    )


async def test_strangers_wrong_codes_do_not_lock_out_a_known_browser(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch, redis: Redis
) -> None:
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    signed_in = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": code})
    assert signed_in.status_code == 200
    known = {_DEVICE_COOKIE: signed_in.cookies[_DEVICE_COOKIE]}
    client.cookies.clear()

    digest = email_key("ann@mail.ru")
    await redis.set(f"{REDIS_KEY_PREFIX}cabinet:email_code_fail:{digest}", 20)
    await redis.set(f"{REDIS_KEY_PREFIX}cabinet:email_code_limit:hour:{digest}", 10)
    sent = len(email_dispatch.messages)

    # a browser that never signed in by this address is still held back
    await client.post(_CODE_URL, json={"email": "ann@mail.ru"})
    assert len(email_dispatch.messages) == sent

    client.cookies.update(known)
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    assert len(email_dispatch.messages) == sent + 1
    client.cookies.clear()
    # guesses from elsewhere don't burn the code this browser asked for
    for _ in range(6):
        await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": "000000"})
    client.cookies.update(known)
    response = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": code})
    assert response.status_code == 200


async def test_known_browsers_of_a_mailbox_share_one_daily_budget(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch, redis: Redis, config: AppConfig
) -> None:
    # hoarding cookies must not multiply the guesses
    secret = config.jwt_secret.get_secret_value()
    client.cookies.set(_DEVICE_COOKIE, issue_email_device("ann@mail.ru", secret))
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    wrong = "000000" if code != "000000" else "111111"
    await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": wrong})
    counters = [key async for key in redis.scan_iter("*cabinet:email_code_fail:*")]
    assert len(counters) == 1
    await redis.set(counters[0], 20)
    await redis.delete(*[key async for key in redis.scan_iter("*cabinet:email_code_limit:*")])
    sent = len(email_dispatch.messages)

    client.cookies.clear()
    later = datetime_now() + timedelta(days=1)
    client.cookies.set(_DEVICE_COOKIE, issue_email_device("ann@mail.ru", secret, now=later))
    await client.post(_CODE_URL, json={"email": "ann@mail.ru"})
    assert len(email_dispatch.messages) == sent


def test_a_device_cookie_expires_on_the_server() -> None:
    now = datetime_now()
    token = issue_email_device("ann@mail.ru", "s" * 32, now=now)
    for days, known in ((179, True), (181, False)):
        at = now + timedelta(days=days)
        assert is_known_email_device(token, "ann@mail.ru", "s" * 32, now=at) is known
    expires, _, signature = token.partition(".")
    extended = f"{int(expires) + 10**7}.{signature}"
    assert not is_known_email_device(extended, "ann@mail.ru", "s" * 32, now=now)


@pytest.mark.parametrize("token", ["forged", "forged.signature", "f\u00e9.x", None])
async def test_a_forged_or_foreign_device_cookie_gives_nothing(
    client: httpx.AsyncClient,
    email_dispatch: RecordingDispatch,
    redis: Redis,
    config: AppConfig,
    token: Optional[str],
) -> None:
    # None: a genuine cookie, but of another mailbox
    token = token or issue_email_device("eve@mail.ru", config.jwt_secret.get_secret_value())
    digest = email_key("ann@mail.ru")
    await redis.set(f"{REDIS_KEY_PREFIX}cabinet:email_code_fail:{digest}", 20)

    response = await client.post(
        _CODE_URL,
        json={"email": "ann@mail.ru"},
        headers={"cookie": f"{_DEVICE_COOKIE}={token}".encode()},
    )
    assert response.status_code == 204
    assert email_dispatch.messages == []


async def test_a_failed_sign_in_gives_no_device_cookie(
    client: httpx.AsyncClient, email_dispatch: RecordingDispatch
) -> None:
    code = await _request_code(client, email_dispatch, "ann@mail.ru")
    wrong = "000000" if code != "000000" else "111111"
    response = await client.post(_VERIFY_URL, json={"email": "ann@mail.ru", "code": wrong})
    assert _DEVICE_COOKIE not in response.cookies
