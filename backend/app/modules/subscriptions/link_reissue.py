from typing import Annotated

from loguru import logger
from rapid_api_client import Path, PydanticBody
from remnapy import RemnawaveSDK
from remnapy.models import (
    DeleteUserAllHwidDeviceRequestDto,
    RevokeUserRequestDto,
    RevokeUserSubscriptionResponseDto,
)
from remnapy.rapid import BaseController, post

from app.core.db.uow import UnitOfWork
from app.modules.subscriptions.dto import SubscriptionDto
from app.modules.subscriptions.panel import drop_connections
from app.modules.subscriptions.repository import SubscriptionRepository


class _RevokeController(BaseController):
    # remnapy 3.4.11 drops the body of its own revoke_user_subscription (the annotation sits
    # inside Optional), and a revoke without a body changes the link. Goes once remnapy sends it.
    @post(  # type: ignore[arg-type]
        "/users/{userId}/actions/revoke", response_class=RevokeUserSubscriptionResponseDto
    )
    async def revoke(  # type: ignore[empty-body]
        self,
        user_id: Annotated[int, Path(alias="userId")],
        body: Annotated[RevokeUserRequestDto, PydanticBody()],
    ) -> RevokeUserSubscriptionResponseDto: ...


async def reissue_link(
    remnawave_sdk: RemnawaveSDK,
    subscription_repository: SubscriptionRepository,
    uow: UnitOfWork,
    subscription: SubscriptionDto,
    *,
    keep_link: bool = False,
) -> SubscriptionDto:
    # Nodes know only the user's shared credentials, never a HWID: rotating them is the only
    # way to cut off a device that already holds a config.
    if keep_link:
        panel_user = await _RevokeController(remnawave_sdk.users.client).revoke(
            subscription.remnawave_user_id, RevokeUserRequestDto(revoke_only_passwords=True)
        )
    else:
        panel_user = await remnawave_sdk.users.revoke_user_subscription(
            subscription.remnawave_user_id
        )
    async with uow:
        updated = await subscription_repository.set_url(
            subscription.id, panel_user.subscription_url
        )

    # the new credentials already work, so a failure here only leaves stale slots taken
    try:
        await remnawave_sdk.hwid.delete_all_hwid_user(
            DeleteUserAllHwidDeviceRequestDto(user_id=subscription.remnawave_user_id)
        )
    except Exception:
        logger.exception(f"Failed to clear devices of reissued subscription '{subscription.id}'")
    await drop_connections(remnawave_sdk, subscription.remnawave_user_id)
    return updated
