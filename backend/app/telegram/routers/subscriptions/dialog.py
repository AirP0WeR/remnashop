from aiogram.enums import ParseMode
from aiogram_dialog import Dialog, Window
from aiogram_dialog.widgets.input import MessageInput
from aiogram_dialog.widgets.kbd import Button, ListGroup, Start, Url
from aiogram_dialog.widgets.media import DynamicMedia
from aiogram_dialog.widgets.text import Format
from magic_filter import F

from app.telegram.banners import with_window_banner
from app.telegram.dialogs.keyboard import ConfigKeyboard
from app.telegram.dialogs.rendering import LabelIcon
from app.telegram.routers.subscriptions.catalog import register_subscriptions_catalog
from app.telegram.routers.subscriptions.getters import (
    connect_getter,
    device_confirm_delete_all_getter,
    device_confirm_delete_getter,
    device_confirm_reissue_getter,
    device_getter,
    device_rename_getter,
    devices_getter,
    subscription_card_getter,
    subscriptions_list_getter,
)
from app.telegram.routers.subscriptions.handlers import (
    on_auto_renew,
    on_auto_renew_off_step,
    on_auto_renew_terms,
    on_device_name_input,
    on_device_selected,
    on_subscription_selected,
)
from app.telegram.states import SavedMethods, Subscriptions

register_subscriptions_catalog()

subscriptions_list = Window(
    DynamicMedia("banner", when="banner"),
    Format("{window_text}"),
    ListGroup(
        Button(
            text=Format("{item[label]}"),
            id="subscription",
            on_click=on_subscription_selected,
            style=LabelIcon("item", "label"),
        ),
        id="subscriptions",
        item_id_getter=lambda item: item["id"],
        items="subscriptions",
    ),
    ConfigKeyboard(window_key="subscriptions.list"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.LIST,
    getter=subscriptions_list_getter,
)

connect = Window(
    DynamicMedia("banner", when="banner"),
    Format("{window_text}"),
    ListGroup(
        Url(
            text=Format("{item[label]}"),
            url=Format("{item[url]}"),
            id="connect_url",
            style=LabelIcon("item", "label"),
        ),
        id="connect",
        item_id_getter=lambda item: item["id"],
        items="subscriptions",
    ),
    ConfigKeyboard(window_key="subscriptions.connect"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.CONNECT,
    getter=connect_getter,
)

subscription_card = Window(
    DynamicMedia("banner", when="banner"),
    Format("{window_text}"),
    Button(
        Format("{auto_renew_text}"),
        style=LabelIcon("auto_renew_text"),
        id="auto_renew_off",
        on_click=on_auto_renew_off_step,
        when="auto_renew_off",
    ),
    Button(
        Format("{auto_renew_keep_text}"),
        style=LabelIcon("auto_renew_keep_text"),
        id="auto_renew_keep",
        on_click=on_auto_renew_off_step,
        when="auto_renew_confirm_off",
    ),
    Button(
        Format("{auto_renew_off_confirm_text}"),
        style=LabelIcon("auto_renew_off_confirm_text"),
        id="auto_renew_off_confirm",
        on_click=on_auto_renew,
        when="auto_renew_confirm_off",
    ),
    # a ListGroup hands its buttons {"data": <window data>, "item": ...}
    ListGroup(
        Button(
            Format("{data[auto_renew_text]}"),
            style=LabelIcon("data", "auto_renew_text"),
            id="auto_renew_on",
            on_click=on_auto_renew,
        ),
        id="renew_consent",
        item_id_getter=lambda item: item["id"],
        items="auto_renew_choices",
        when="auto_renew_on",
    ),
    Button(
        Format("{auto_renew_terms_text}"),
        style=LabelIcon("auto_renew_terms_text"),
        id="auto_renew_terms",
        on_click=on_auto_renew_terms,
        when="auto_renew_terms",
    ),
    Start(
        Format("{saved_methods_text}"),
        style=LabelIcon("saved_methods_text"),
        id="saved_methods",
        state=SavedMethods.LIST,
        when="has_saved_methods",
    ),
    ConfigKeyboard(window_key="subscriptions.card"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.CARD,
    getter=subscription_card_getter,
)

devices = Window(
    DynamicMedia("banner"),
    Format("{window_text}"),
    ListGroup(
        Button(
            text=Format("{item[label]}"),
            id="device_item",
            on_click=on_device_selected,
            style=LabelIcon("item", "label"),
        ),
        id="devices_list",
        item_id_getter=lambda item: item["index"],
        items="devices",
        when=F["has_devices"],
    ),
    ConfigKeyboard(window_key="menu.devices"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.DEVICES,
    getter=with_window_banner("menu.devices", devices_getter),
)

device = Window(
    DynamicMedia("banner"),
    Format("{window_text}"),
    ConfigKeyboard(window_key="menu.device"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.DEVICE,
    getter=with_window_banner("menu.device", device_getter),
)

device_rename = Window(
    DynamicMedia("banner"),
    Format("{window_text}"),
    MessageInput(on_device_name_input),
    ConfigKeyboard(window_key="menu.device_rename"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.DEVICE_RENAME,
    getter=with_window_banner("menu.device_rename", device_rename_getter),
)

device_confirm_delete = Window(
    DynamicMedia("banner"),
    Format("{window_text}"),
    ConfigKeyboard(window_key="menu.device_confirm_delete"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.DEVICE_CONFIRM_DELETE,
    getter=with_window_banner("menu.device_confirm_delete", device_confirm_delete_getter),
)

device_confirm_delete_all = Window(
    DynamicMedia("banner"),
    Format("{window_text}"),
    ConfigKeyboard(window_key="menu.device_confirm_delete_all"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.DEVICE_CONFIRM_DELETE_ALL,
    getter=with_window_banner("menu.device_confirm_delete_all", device_confirm_delete_all_getter),
)

device_confirm_reissue = Window(
    DynamicMedia("banner"),
    Format("{window_text}"),
    ConfigKeyboard(window_key="menu.device_confirm_reissue"),
    parse_mode=ParseMode.HTML,
    state=Subscriptions.DEVICE_CONFIRM_REISSUE,
    getter=with_window_banner("menu.device_confirm_reissue", device_confirm_reissue_getter),
)

router = Dialog(
    subscriptions_list,
    connect,
    subscription_card,
    devices,
    device,
    device_rename,
    device_confirm_delete,
    device_confirm_delete_all,
    device_confirm_reissue,
)
