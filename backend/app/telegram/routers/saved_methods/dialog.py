from aiogram.enums import ParseMode
from aiogram_dialog import Dialog, Window
from aiogram_dialog.widgets.kbd import Button, Cancel, ListGroup, SwitchTo
from aiogram_dialog.widgets.text import Format

from app.telegram.dialogs.rendering import LabelIcon
from app.telegram.routers.saved_methods.getters import confirm_remove_getter, list_getter
from app.telegram.routers.saved_methods.handlers import on_card_selected, on_remove
from app.telegram.states import SavedMethods

saved_methods = Window(
    Format("{window_text}"),
    ListGroup(
        Button(
            text=Format("{item[label]}"),
            id="card",
            on_click=on_card_selected,
            style=LabelIcon("item", "label"),
        ),
        id="cards",
        item_id_getter=lambda item: item["id"],
        items="methods",
    ),
    Cancel(Format("{back_text}"), style=LabelIcon("back_text")),
    parse_mode=ParseMode.HTML,
    state=SavedMethods.LIST,
    getter=list_getter,
)

confirm_remove = Window(
    Format("{window_text}"),
    Button(
        Format("{remove_text}"),
        style=LabelIcon("remove_text"),
        id="remove",
        on_click=on_remove,
        when="can_remove",
    ),
    SwitchTo(
        Format("{back_text}"), style=LabelIcon("back_text"), id="back", state=SavedMethods.LIST
    ),
    parse_mode=ParseMode.HTML,
    state=SavedMethods.CONFIRM_REMOVE,
    getter=confirm_remove_getter,
)

router = Dialog(saved_methods, confirm_remove)
