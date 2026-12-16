import httpx
import pytest

from app.core.config import AppConfig
from app.core.constants import API_V1
from app.core.enums import AccessMode
from app.core.error_codes import ErrorCode
from app.core.exceptions import PermissionDeniedError
from app.modules.auth.repository import SessionRepository
from app.modules.identity_links.dto import IdentityClaimDto, IdentityKind
from app.modules.identity_links.linker import IdentityLinker
from app.modules.settings.dto import UpdateAccessSettingsDto
from app.modules.settings.repository import SettingsRepository
from app.modules.users.dto import CreateUserDto
from app.modules.users.repository import UserRepository
from tests.modules.identity_links.conftest import bearer


@pytest.mark.parametrize(
    ("step", "body"),
    [
        ("code", {"email": "a@gmail.com"}),
        ("verify", {"email": "a@gmail.com", "code": "123456"}),
    ],
)
async def test_review_account_cannot_link_an_email(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
    step: str,
    body: dict[str, str],
) -> None:
    user = await user_repository.create(CreateUserDto(name="review", is_review_account=True))
    headers = await bearer(user.id, session_repository, config)

    response = await client.post(
        f"{API_V1}/users/me/identities/email/{step}", json=body, headers=headers
    )

    assert (response.status_code, response.json()["code"]) == (403, "REVIEW_ACCOUNT_RESTRICTED")


async def test_current_user_reports_the_review_account(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
) -> None:
    review = await user_repository.create(CreateUserDto(name="review", is_review_account=True))
    customer = await user_repository.create(CreateUserDto(name="customer"))

    flags = [
        (
            await client.get(
                f"{API_V1}/users/me", headers=await bearer(u.id, session_repository, config)
            )
        ).json()["is_review_account"]
        for u in (review, customer)
    ]

    assert flags == [True, False]


async def test_review_account_cannot_start_an_oauth_link(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    config: AppConfig,
) -> None:
    user = await user_repository.create(CreateUserDto(name="review", is_review_account=True))
    headers = await bearer(user.id, session_repository, config)

    response = await client.post(
        f"{API_V1}/users/me/identities/oauth/google/authorize", json={}, headers=headers
    )

    assert (response.status_code, response.json()["code"]) == (403, "REVIEW_ACCOUNT_RESTRICTED")


async def test_linker_refuses_the_review_account(
    linker: IdentityLinker, user_repository: UserRepository
) -> None:
    user = await user_repository.create(CreateUserDto(name="review", is_review_account=True))

    with pytest.raises(PermissionDeniedError) as error:
        await linker.link(
            user, IdentityClaimDto(kind=IdentityKind.EMAIL, email="me@gmail.com"), "127.0.0.1"
        )

    assert error.value.code is ErrorCode.REVIEW_ACCOUNT_RESTRICTED


async def test_review_account_reaches_the_cabinet_while_the_service_is_closed(
    client: httpx.AsyncClient,
    user_repository: UserRepository,
    session_repository: SessionRepository,
    settings_repository: SettingsRepository,
    config: AppConfig,
) -> None:
    await settings_repository.update_access_settings(
        UpdateAccessSettingsDto(mode=AccessMode.RESTRICTED)
    )
    review = await user_repository.create(CreateUserDto(name="review", is_review_account=True))
    customer = await user_repository.create(CreateUserDto(name="customer"))

    as_review = await client.get(
        f"{API_V1}/users/me", headers=await bearer(review.id, session_repository, config)
    )
    as_customer = await client.get(
        f"{API_V1}/users/me", headers=await bearer(customer.id, session_repository, config)
    )

    assert as_review.status_code == 200
    assert (as_customer.status_code, as_customer.json()["code"]) == (403, "ACCESS_RESTRICTED")
