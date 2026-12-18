from dishka import FromDishka
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Depends, Request, status

from app.api.dependencies.public import get_current_user
from app.api.errors import error_responses
from app.core.enums import PurchaseChannel
from app.core.utils.http import resolve_client_ip
from app.modules.saved_methods.api.schemas import SavedMethodListResponse, SavedMethodResponse
from app.modules.saved_methods.dto import RemoveSavedMethodDto
from app.modules.saved_methods.usecases import (
    ListOwnSavedMethodsUseCase,
    RemoveOwnSavedMethodUseCase,
)
from app.modules.users import UserDto

router = APIRouter(prefix="/saved-methods", tags=["saved-methods"])


@router.get("/me", response_model=SavedMethodListResponse)
@inject
async def list_own_saved_methods(
    use_case: FromDishka[ListOwnSavedMethodsUseCase],
    actor: UserDto = Depends(get_current_user),
) -> SavedMethodListResponse:
    methods = await use_case(actor)
    items = [SavedMethodResponse.model_validate(m, from_attributes=True) for m in methods]
    return SavedMethodListResponse(items=items, total=len(items))


@router.delete(
    "/me/{method_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(404, 409),
)
@inject
async def remove_own_saved_method(
    method_id: int,
    request: Request,
    use_case: FromDishka[RemoveOwnSavedMethodUseCase],
    actor: UserDto = Depends(get_current_user),
) -> None:
    await use_case(
        actor,
        RemoveSavedMethodDto(
            method_id=method_id,
            channel=PurchaseChannel.CABINET,
            client_ip=resolve_client_ip(request),
        ),
    )
