from typing import Any

from aiogram_dialog import DialogManager
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject
from fluentogram import TranslatorHub

from app.core.constants import USER_KEY
from app.core.utils.telegram_text import plain_to_html
from app.modules.saved_methods import ListOwnSavedMethodsUseCase
from app.modules.subscriptions import ListOwnSubscriptionsUseCase
from app.modules.users import UserDto
from app.telegram.dialogs.rendering import TrustedHtml, label_with_icon, render_window_text
from app.telegram.i18n import get_translator
from app.telegram.routers.saved_methods.handlers import SAVED_METHOD_ID_KEY
from app.telegram.saved_method_label import saved_method_label, saved_method_to_unlink


@inject
async def list_getter(
    dialog_manager: DialogManager,
    list_own_saved_methods: FromDishka[ListOwnSavedMethodsUseCase],
    i18n: FromDishka[TranslatorHub],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    cards = await list_own_saved_methods(user)
    return {
        "window_text": render_window_text(runner, "msg-saved-methods", count=len(cards)),
        "methods": [
            {
                "id": card.id,
                "label": label_with_icon(
                    runner,
                    "btn-saved-method.item",
                    card=saved_method_label(runner, card.kind, card.last4),
                ),
            }
            for card in cards
        ],
        "back_text": label_with_icon(runner, "btn-back.general"),
    }


@inject
async def confirm_remove_getter(
    dialog_manager: DialogManager,
    list_own_saved_methods: FromDishka[ListOwnSavedMethodsUseCase],
    list_own_subscriptions: FromDishka[ListOwnSubscriptionsUseCase],
    i18n: FromDishka[TranslatorHub],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    method_id = dialog_manager.dialog_data[SAVED_METHOD_ID_KEY]
    card = next((c for c in await list_own_saved_methods(user) if c.id == method_id), None)
    back_text = label_with_icon(runner, "btn-back.general")
    if card is None:
        return {
            "window_text": render_window_text(runner, "msg-window-gone"),
            "can_remove": False,
            "remove_text": "",
            "back_text": back_text,
        }
    renewed = [
        s.plan_snapshot.display_name(user.language)
        for s in await list_own_subscriptions(user)
        if s.id in card.auto_renew_subscription_ids
    ]
    return {
        "window_text": render_window_text(
            runner,
            "msg-saved-method-remove",
            card=TrustedHtml(plain_to_html(saved_method_to_unlink(runner, card.kind, card.last4))),
            subscriptions=", ".join(renewed),
        ),
        "can_remove": True,
        "remove_text": label_with_icon(runner, "btn-saved-method.remove"),
        "back_text": back_text,
    }
