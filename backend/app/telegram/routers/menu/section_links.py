from contextlib import suppress
from typing import Any, Optional

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import CommandStart
from aiogram.fsm.state import State
from aiogram.types import Message
from aiogram_dialog import DialogManager, ShowMode, StartMode
from dishka import FromDishka
from fluentogram import TranslatorHub
from redis.asyncio import Redis

from app.core.constants import (
    BUY_START_PAYLOAD,
    DEVICES_START_PAYLOAD,
    LEGAL_START_PAYLOAD,
    OFFER_START_PAYLOAD,
    PROMOCODE_INPUT_START_PAYLOAD,
    RECURRING_TERMS_START_PAYLOAD,
    REFERRALS_START_PAYLOAD,
    RENEW_START_PAYLOAD,
    SUBSCRIPTIONS_START_PAYLOAD,
)
from app.core.enums import LegalDocumentKind, PurchaseChannel, PurchaseType
from app.modules.legal import ListVisibleLegalDocumentsUseCase
from app.modules.referrals import GetReferralSettingsUseCase
from app.modules.settings import GetShopSettingsUseCase
from app.modules.subscriptions import (
    ListOwnActiveSubscriptionsUseCase,
    ListOwnSubscriptionsUseCase,
)
from app.modules.users import UserDto
from app.telegram.dialogs.context import SELECTED_SUBSCRIPTION_KEY, menu_flags
from app.telegram.i18n import get_translator
from app.telegram.notice import answer_notice
from app.telegram.routers.legal.handlers import (
    send_legal_document,
    send_legal_list,
    send_recurring_terms,
)
from app.telegram.routers.purchase.handlers import RECURRING_TERMS_KEY
from app.telegram.routers.subscriptions.handlers import open_devices, open_subscriptions
from app.telegram.states import MainMenu, Promocode, Purchase, Referrals

router = Router(name=__name__)


async def _open_over_menu(
    dialog_manager: DialogManager, state: State, data: Optional[dict[str, Any]] = None
) -> None:
    # over the menu, so "Back" lands there as from the menu's own button
    await dialog_manager.start(
        MainMenu.MAIN, mode=StartMode.RESET_STACK, show_mode=ShowMode.NO_UPDATE
    )
    await dialog_manager.start(state, data=data, show_mode=ShowMode.DELETE_AND_SEND)


async def _open_menu(dialog_manager: DialogManager) -> None:
    await dialog_manager.start(
        MainMenu.MAIN, mode=StartMode.RESET_STACK, show_mode=ShowMode.DELETE_AND_SEND
    )


@router.message(CommandStart(deep_link=True, magic=F.args == BUY_START_PAYLOAD))
async def on_buy_link(
    message: Message,
    user: UserDto,
    dialog_manager: DialogManager,
    list_own_subscriptions: FromDishka[ListOwnSubscriptionsUseCase],
    get_shop_settings: FromDishka[GetShopSettingsUseCase],
    get_referral_settings: FromDishka[GetReferralSettingsUseCase],
    i18n: FromDishka[TranslatorHub],
) -> None:
    owned = await list_own_subscriptions(user)
    can_purchase, _, _ = await menu_flags(owned, get_shop_settings, get_referral_settings)
    if not can_purchase:
        # at the cap a new one is refused at the last step: renewing or changing is what remains
        dialog_manager.show_mode = ShowMode.DELETE_AND_SEND
        await open_subscriptions(dialog_manager, owned)
        await answer_notice(message, get_translator(i18n, user).get("ntf-purchase.limit-reached"))
        return
    await _open_over_menu(dialog_manager, Purchase.PLAN, {"purchase_type": PurchaseType.NEW.value})


@router.message(CommandStart(deep_link=True, magic=F.args == RENEW_START_PAYLOAD))
async def on_renew_link(
    message: Message,
    user: UserDto,
    dialog_manager: DialogManager,
    list_own_subscriptions: FromDishka[ListOwnSubscriptionsUseCase],
    get_shop_settings: FromDishka[GetShopSettingsUseCase],
    get_referral_settings: FromDishka[GetReferralSettingsUseCase],
    i18n: FromDishka[TranslatorHub],
) -> None:
    owned = await list_own_subscriptions(user)
    # as the card's Renew button: a trial is bought anew, an unlimited one has nothing to renew
    renewable = [s for s in owned if not s.is_trial and not s.is_unlimited]
    if len(renewable) == 1:
        await _open_over_menu(
            dialog_manager,
            Purchase.PLAN,
            {"purchase_type": PurchaseType.RENEW.value, SELECTED_SUBSCRIPTION_KEY: renewable[0].id},
        )
    elif renewable:
        dialog_manager.show_mode = ShowMode.DELETE_AND_SEND
        await open_subscriptions(dialog_manager, owned)
    else:
        await on_buy_link(
            message,
            user,
            dialog_manager,
            list_own_subscriptions,
            get_shop_settings,
            get_referral_settings,
            i18n,
        )


@router.message(CommandStart(deep_link=True, magic=F.args == SUBSCRIPTIONS_START_PAYLOAD))
async def on_subscription_link(
    message: Message,
    user: UserDto,
    dialog_manager: DialogManager,
    list_own_subscriptions: FromDishka[ListOwnSubscriptionsUseCase],
) -> None:
    dialog_manager.show_mode = ShowMode.DELETE_AND_SEND
    await open_subscriptions(dialog_manager, await list_own_subscriptions(user))


@router.message(CommandStart(deep_link=True, magic=F.args == DEVICES_START_PAYLOAD))
async def on_devices_link(
    message: Message,
    user: UserDto,
    dialog_manager: DialogManager,
    list_own_active_subscriptions: FromDishka[ListOwnActiveSubscriptionsUseCase],
    list_own_subscriptions: FromDishka[ListOwnSubscriptionsUseCase],
    get_shop_settings: FromDishka[GetShopSettingsUseCase],
) -> None:
    dialog_manager.show_mode = ShowMode.DELETE_AND_SEND
    active = await list_own_active_subscriptions(user)
    single = (await get_shop_settings.system()).max_active_subscriptions == 1
    # where the menu has a "Devices" button: one subscription per customer, with a device limit;
    # otherwise each subscription's devices sit on its card
    if single and active and active[0].effective_device_limit != 0:
        await open_devices(dialog_manager, active)
    else:
        await open_subscriptions(dialog_manager, await list_own_subscriptions(user))


@router.message(CommandStart(deep_link=True, magic=F.args == REFERRALS_START_PAYLOAD))
async def on_referrals_link(
    message: Message,
    user: UserDto,
    dialog_manager: DialogManager,
    list_own_subscriptions: FromDishka[ListOwnSubscriptionsUseCase],
    get_shop_settings: FromDishka[GetShopSettingsUseCase],
    get_referral_settings: FromDishka[GetReferralSettingsUseCase],
) -> None:
    owned = await list_own_subscriptions(user)
    _, referral_enabled, _ = await menu_flags(owned, get_shop_settings, get_referral_settings)
    if referral_enabled:
        await _open_over_menu(dialog_manager, Referrals.MAIN)
    else:
        await _open_menu(dialog_manager)


@router.message(CommandStart(deep_link=True, magic=F.args == PROMOCODE_INPUT_START_PAYLOAD))
async def on_promocode_input_link(message: Message, dialog_manager: DialogManager) -> None:
    await _open_over_menu(dialog_manager, Promocode.INPUT)


@router.message(CommandStart(deep_link=True, magic=F.args == LEGAL_START_PAYLOAD))
async def on_legal_link(
    message: Message,
    user: UserDto,
    dialog_manager: DialogManager,
    list_visible_legal_documents: FromDishka[ListVisibleLegalDocumentsUseCase],
    i18n: FromDishka[TranslatorHub],
    redis: FromDishka[Redis],
) -> None:
    if not await send_legal_list(message, user, list_visible_legal_documents, i18n, redis):
        await _open_menu(dialog_manager)


@router.message(CommandStart(deep_link=True, magic=F.args == OFFER_START_PAYLOAD))
async def on_offer_link(
    message: Message,
    user: UserDto,
    list_visible_legal_documents: FromDishka[ListVisibleLegalDocumentsUseCase],
    i18n: FromDishka[TranslatorHub],
    redis: FromDishka[Redis],
) -> None:
    # the window it was tapped in stays: only the document comes, and the /start goes
    await _drop_command(message)
    documents = await list_visible_legal_documents.execute(PurchaseChannel.BOT, user.language)
    offer = next((d for d in documents if d.kind is LegalDocumentKind.OFFER), None)
    if offer is None:
        return
    runner = get_translator(i18n, user)
    await send_legal_document(message, redis, user, runner, f"# {offer.title}\n\n{offer.body}")


@router.message(CommandStart(deep_link=True, magic=F.args == RECURRING_TERMS_START_PAYLOAD))
async def on_recurring_terms_link(
    message: Message,
    user: UserDto,
    dialog_manager: DialogManager,
    list_visible_legal_documents: FromDishka[ListVisibleLegalDocumentsUseCase],
    i18n: FromDishka[TranslatorHub],
    redis: FromDishka[Redis],
) -> None:
    await _drop_command(message)
    runner = get_translator(i18n, user)
    # the terms of the purchase on screen, as its confirmation stored them
    terms: Any = (
        dialog_manager.current_context().dialog_data.get(RECURRING_TERMS_KEY)
        if dialog_manager.has_context()
        else None
    )
    if not isinstance(terms, dict) or not terms.get("text"):
        await answer_notice(message, runner.get("ntf-recurring.unavailable"), important=True)
        return
    await send_recurring_terms(
        message, redis, user, runner, list_visible_legal_documents, terms["text"]
    )


async def _drop_command(message: Message) -> None:
    with suppress(TelegramAPIError):
        await message.delete()
