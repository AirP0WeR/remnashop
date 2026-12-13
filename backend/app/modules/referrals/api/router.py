from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Depends, Path

from app.api.dependencies.rate_limit import rate_limit
from app.core.constants import TIME_1M
from app.modules.referrals.api.schemas import ReferralLinkStatusResponse
from app.modules.referrals.usecases import IsDeadReferralLinkUseCase

router = APIRouter(prefix="/referrals", tags=["referrals"])


# the cabinet asks before sign-in, so a newcomer on a spent one-time link is told
@router.get(
    "/links/{code}",
    response_model=ReferralLinkStatusResponse,
    dependencies=[Depends(rate_limit(key="referral_link", limit=30, window_seconds=TIME_1M))],
)
@inject
async def get_referral_link_status(
    use_case: FromDishka[IsDeadReferralLinkUseCase],
    code: str = Path(max_length=16, pattern="^[A-Za-z0-9]+$"),
) -> ReferralLinkStatusResponse:
    return ReferralLinkStatusResponse(valid=not await use_case.system(code))
