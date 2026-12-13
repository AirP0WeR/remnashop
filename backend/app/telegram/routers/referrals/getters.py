from decimal import Decimal
from typing import Any, Final, Optional, Union

from aiogram import Bot
from aiogram_dialog import DialogManager
from dishka import FromDishka
from dishka.integrations.aiogram_dialog import inject
from fluentogram import TranslatorHub, TranslatorRunner

from app.core.config import AppConfig
from app.core.constants import REFERRAL_START_PREFIX, USER_KEY
from app.core.enums import ReferralLinkMode
from app.core.exceptions import ConflictError
from app.modules.banners import GetBannerForDisplayUseCase
from app.modules.referrals import (
    MAX_BONUS_DAYS,
    CreateOwnReferralInviteUseCase,
    GetOwnReferralStatsUseCase,
    GetReferralSettingsUseCase,
    ListBonusDaysTargetsUseCase,
    ListOwnReferralInvitesUseCase,
    ReferralInviteDto,
    ReferralSettingsDto,
    ReferralStatsDto,
)
from app.modules.settings import GetCabinetAuthSettingsUseCase, GetShopSettingsUseCase
from app.modules.subscriptions import (
    GetAvailableTrialUseCase,
    ListOwnActiveSubscriptionsUseCase,
    ListOwnSubscriptionsUseCase,
)
from app.modules.translations import strip_serializer_escapes
from app.modules.users import UserDto
from app.telegram.banners import get_banner_media
from app.telegram.dialogs.config_cache import DialogConfigCache
from app.telegram.dialogs.context import build_condition_data, menu_flags
from app.telegram.dialogs.rendering import (
    UNAVAILABLE_BUTTONS_KEY,
    TrustedHtml,
    label_with_icon,
    render_dialog_buttons,
    render_window_text,
    resolve_variable_kwargs,
)
from app.telegram.i18n import format_datetime, format_expiry, get_translator

# days chosen in the amount window, read back by the target window
REDEEM_DAYS_KEY: Final[str] = "redeem_days"


def referral_url(bot_username: str, code: str) -> str:
    return f"https://t.me/{bot_username}?start={REFERRAL_START_PREFIX}{code}"


def cabinet_referral_url(cabinet_url: str, code: str) -> str:
    return f"{cabinet_url}/?ref={code}"


async def own_referral_links(
    user: UserDto,
    stats: ReferralStatsDto,
    list_own_referral_invites: ListOwnReferralInvitesUseCase,
    create_own_referral_invite: CreateOwnReferralInviteUseCase,
) -> list[ReferralInviteDto]:
    """The customer's live one-time links, oldest first; one is made when none is
    left, so there is always a link to share. Empty in the PERMANENT mode."""
    if stats.program.link_mode is not ReferralLinkMode.ONE_TIME:
        return []
    invites = await list_own_referral_invites(user)
    if invites:
        return invites
    try:
        return [await create_own_referral_invite(user)]
    except ConflictError:
        # the mode was switched back meanwhile
        return []


def shared_referral_code(stats: ReferralStatsDto, links: list[ReferralInviteDto]) -> Optional[str]:
    # the newest link, so the one "another link" just made is what gets copied
    return links[-1].token if links else stats.referral_code


@inject
async def referrals_getter(
    dialog_manager: DialogManager,
    config: FromDishka[AppConfig],
    get_banner: FromDishka[GetBannerForDisplayUseCase],
    list_own_active_subscriptions: FromDishka[ListOwnActiveSubscriptionsUseCase],
    list_own_subscriptions: FromDishka[ListOwnSubscriptionsUseCase],
    get_available_trial: FromDishka[GetAvailableTrialUseCase],
    get_cabinet_auth_settings: FromDishka[GetCabinetAuthSettingsUseCase],
    get_shop_settings: FromDishka[GetShopSettingsUseCase],
    get_referral_settings: FromDishka[GetReferralSettingsUseCase],
    get_own_referral_stats: FromDishka[GetOwnReferralStatsUseCase],
    list_own_referral_invites: FromDishka[ListOwnReferralInvitesUseCase],
    create_own_referral_invite: FromDishka[CreateOwnReferralInviteUseCase],
    bot: Bot,
    i18n: FromDishka[TranslatorHub],
    dialog_config_cache: FromDishka[DialogConfigCache],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    active = await list_own_active_subscriptions(user)
    # the purchase cap counts an expired subscription too, as checkout does
    owned = await list_own_subscriptions(user)
    can_purchase, referral_enabled, single_subscription = await menu_flags(
        owned, get_shop_settings, get_referral_settings
    )
    data: dict[str, Any] = await build_condition_data(
        user,
        active,
        get_available_trial,
        get_cabinet_auth_settings,
        cabinet_url=config.cabinet.url,
        can_purchase=can_purchase,
        referral_enabled=referral_enabled,
        single_subscription=single_subscription,
        owned_count=len(owned),
    )
    window = await dialog_config_cache.get_window("referrals.main")
    data["banner"] = (
        await get_banner_media(get_banner, config, user, window.banner_name)
        if window.banner_name
        else None
    )

    stats = await get_own_referral_stats(user)
    links = await own_referral_links(
        user, stats, list_own_referral_invites, create_own_referral_invite
    )
    code = shared_referral_code(stats, links)
    me = await bot.me()
    data["has_points"] = stats.points > 0
    data["has_bonus_days"] = stats.bonus_days > 0
    shop = await get_shop_settings.system()
    # a one-time link is never reset: it expires, and "another link" makes a fresh one
    one_time = stats.program.link_mode is ReferralLinkMode.ONE_TIME
    data["referral_reset_enabled"] = shop.referral_reset_enabled and not one_time
    max_links = (await get_referral_settings.system()).invite_max_active
    data["can_add_referral_link"] = one_time and len(links) < max_links
    unavailable: set[str] = set()
    if not data["referral_reset_enabled"]:
        unavailable |= {"referrals.confirm_reset_code", "reset_referral_code"}
    if not data["can_add_referral_link"]:
        unavailable.add("add_referral_link")
    # inline mode is switched on in BotFather; without it the picker opens to nothing
    if not me.supports_inline_queries or not code:
        unavailable.add("invite_friend")
    data[UNAVAILABLE_BUTTONS_KEY] = unavailable
    data["support_url"] = (
        f"https://t.me/{shop.support_telegram}" if shop.support_telegram else shop.support_url or ""
    )
    # withdrawing goes through support: a whole point to withdraw and somewhere to ask
    data["can_withdraw_points"] = stats.points >= 1 and bool(data["support_url"])
    data["referral_url"] = referral_url(me.username, code) if code and me.username else ""
    # a friend without Telegram signs up in the cabinet, so only with a browser sign-in
    data["cabinet_referral_url"] = (
        cabinet_referral_url(config.cabinet.url, code)
        if code
        and config.cabinet.url
        and (await get_cabinet_auth_settings.system()).has_browser_sign_in
        else ""
    )
    data["referral_link_note"] = TrustedHtml(
        render_window_text(
            runner,
            "frg-referral-one-time-link",
            expires_at=format_datetime(links[-1].expires_at),
        )
        if links
        else render_window_text(runner, "frg-referral-link")
    )
    # referral_url reaches the text through resolve_variable_kwargs
    data["window_text"] = render_window_text(
        runner,
        "msg-referrals",
        # a zero line is dropped; level 1 always shows
        referrals_level_1=stats.counts_by_level.get(1, 0),
        referrals_level_2=stats.counts_by_level.get(2) or "",
        # a fraction of a point can't be withdrawn, so it isn't shown either
        points=str(stats.points) if stats.points >= 1 else "",
        bonus_days=stats.bonus_days or "",
        referral_link_note=data["referral_link_note"],
        **resolve_variable_kwargs(data),
    )
    data["buttons"] = await render_dialog_buttons(
        "referrals.main", dialog_config_cache, runner, data
    )
    return data


@inject
async def redeem_target_getter(
    dialog_manager: DialogManager,
    list_bonus_days_targets: FromDishka[ListBonusDaysTargetsUseCase],
    i18n: FromDishka[TranslatorHub],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    return {
        "subscriptions": [
            {
                "id": s.id,
                "label": (
                    f"{s.plan_snapshot.display_name(user.language)} — "
                    f"{format_expiry(runner, s.expire_at)}"
                ),
            }
            for s in await list_bonus_days_targets(user)
        ],
        "window_text": render_window_text(
            runner,
            "msg-referrals-redeem-target",
            bonus_days=dialog_manager.dialog_data.get(REDEEM_DAYS_KEY, user.bonus_days),
        ),
        "back_text": label_with_icon(runner, "btn-back.general"),
    }


@inject
async def redeem_amount_getter(
    dialog_manager: DialogManager,
    i18n: FromDishka[TranslatorHub],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    max_days = min(user.bonus_days, MAX_BONUS_DAYS)
    return {
        "window_text": render_window_text(
            runner, "msg-referrals-redeem-amount", bonus_days=user.bonus_days, max_days=max_days
        ),
        "all_text": label_with_icon(runner, "btn-referrals.redeem-all", days=max_days),
        "back_text": label_with_icon(runner, "btn-back.general"),
    }


def _amount(value: Decimal) -> Union[int, Decimal]:
    # an int selects its plural form; a fraction is shown as typed, without trailing zeros
    return int(value) if value == value.to_integral_value() else value.normalize()


def reward_about_values(runner: TranslatorRunner, settings: ReferralSettingsDto) -> dict[str, Any]:
    def terms(level: int) -> str:
        return strip_serializer_escapes(
            runner.get(
                "frg-referral-terms",
                reward_strategy=settings.reward_strategy.value,
                reward_type=settings.reward_type.value,
                amount=_amount(settings.reward_amounts.get(level, Decimal(0))),
            )
        )

    deeper = [
        strip_serializer_escapes(runner.get("frg-referral-level", level=level, terms=terms(level)))
        for level in range(2, settings.max_level + 1)
        if settings.reward_amounts.get(level, Decimal(0)) > 0
    ]
    levels = (
        "\n".join([strip_serializer_escapes(runner.get("frg-referral-levels")), *deeper])
        if deeper
        else ""
    )
    return {
        "invitee_reward_amount": settings.invitee_reward_amount,
        "invitee_reward_type": settings.invitee_reward_type.value,
        "invitee_reward_trigger": settings.invitee_reward_trigger.value,
        "reward_terms": terms(1),
        "accrual_strategy": settings.accrual_strategy.value,
        "reward_levels": levels,
        "reward_type": settings.reward_type.value,
    }


@inject
async def referrals_about_getter(
    dialog_manager: DialogManager,
    config: FromDishka[AppConfig],
    get_banner: FromDishka[GetBannerForDisplayUseCase],
    get_referral_settings: FromDishka[GetReferralSettingsUseCase],
    i18n: FromDishka[TranslatorHub],
    dialog_config_cache: FromDishka[DialogConfigCache],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    window = await dialog_config_cache.get_window("referrals.about")
    data: dict[str, Any] = {
        "banner": (
            await get_banner_media(get_banner, config, user, window.banner_name)
            if window.banner_name
            else None
        )
    }
    values = reward_about_values(runner, await get_referral_settings.system())
    data["window_text"] = render_window_text(runner, "msg-referrals-about", **values)
    data["buttons"] = await render_dialog_buttons(
        "referrals.about", dialog_config_cache, runner, data
    )
    return data


@inject
async def confirm_reset_code_getter(
    dialog_manager: DialogManager,
    config: FromDishka[AppConfig],
    get_banner: FromDishka[GetBannerForDisplayUseCase],
    i18n: FromDishka[TranslatorHub],
    dialog_config_cache: FromDishka[DialogConfigCache],
    **kwargs: Any,
) -> dict[str, Any]:
    user: UserDto = dialog_manager.middleware_data[USER_KEY]
    runner = get_translator(i18n, user)
    window = await dialog_config_cache.get_window("referrals.confirm_reset_code")
    data: dict[str, Any] = {
        "banner": (
            await get_banner_media(get_banner, config, user, window.banner_name)
            if window.banner_name
            else None
        ),
        "window_text": render_window_text(
            runner, "msg-referrals-confirm-reset-code", **resolve_variable_kwargs({})
        ),
    }
    data["buttons"] = await render_dialog_buttons(
        "referrals.confirm_reset_code", dialog_config_cache, runner, data
    )
    return data
