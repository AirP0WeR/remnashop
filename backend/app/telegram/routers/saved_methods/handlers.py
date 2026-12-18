from typing import Final

from aiogram.types import CallbackQuery
from aiogram_dialog import DialogManager
from aiogram_dialog.widgets.kbd import Button
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject
from fluentogram import TranslatorHub

from app.core.constants import USER_KEY
from app.core.enums import PurchaseChannel
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.saved_methods import RemoveOwnSavedMethodUseCase, RemoveSavedMethodDto
from app.modules.users import UserDto
from app.telegram.i18n import get_translator
from app.telegram.notice import answer_notice
from app.telegram.states import SavedMethods

SAVED_METHOD_ID_KEY: Final[str] = "saved_method_id"


async def on_card_selected(
    callback: CallbackQuery, widget: Button, dialog_manager: DialogManager
) -> None:
    dialog_manager.dialog_data[SAVED_METHOD_ID_KEY] = int(dialog_manager.item_id)  # type: ignore[attr-defined]
    await dialog_manager.switch_to(SavedMethods.CONFIRM_REMOVE)


@inject
async def on_remove(
    callback: CallbackQuery,
    widget: Button,
    dialog_manager: DialogManager,
    remove_own_saved_method: FromDishka[RemoveOwnSavedMethodUseCase],
    i18n: FromDishka[TranslatorHub],
) -> None:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    key = "ntf-saved-method.removed"
    try:
        await remove_own_saved_method(
            user,
            RemoveSavedMethodDto(
                method_id=dialog_manager.dialog_data[SAVED_METHOD_ID_KEY],
                channel=PurchaseChannel.BOT,
            ),
        )
    except NotFoundError:
        # a second tap, or removed in the cabinet
        key = "ntf-saved-method.gone"
    except ConflictError:
        key = "ntf-saved-method.charging"
    await answer_notice(
        callback,
        get_translator(i18n, user).get(key),
        important=key == "ntf-saved-method.charging",
    )
    await dialog_manager.switch_to(SavedMethods.LIST)
