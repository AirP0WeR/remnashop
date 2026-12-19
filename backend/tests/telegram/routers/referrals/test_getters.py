import html
from datetime import timedelta
from decimal import Decimal
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.constants import USER_KEY
from app.core.enums import (
    Locale,
    ReferralAccrualStrategy,
    ReferralLinkMode,
    ReferralRewardStrategy,
    ReferralRewardType,
)
from app.core.error_codes import ErrorCode
from app.core.utils.telegram_text import validate_telegram_html
from app.core.utils.time import datetime_now
from app.modules.dialogs import catalog, register_all_flow_metadata
from app.modules.referrals import ReferralSettingsDto
from app.telegram.dialogs.rendering import render_window_text
from app.telegram.i18n import build_translator_hub
from app.telegram.routers.referrals.getters import (
    referral_url,
    referrals_getter,
    reward_about_values,
)
from tests.seeded_translations import seeded_fluent_source, seeded_hub


@pytest.fixture(autouse=True)
def _catalog():
    catalog._reset_for_tests()
    register_all_flow_metadata()
    yield
    catalog._reset_for_tests()


def test_referral_url() -> None:
    assert referral_url("shop_bot", "ABC") == "https://t.me/shop_bot?start=ref_ABC"


def _system(value: MagicMock) -> MagicMock:
    usecase = MagicMock()
    usecase.system = AsyncMock(return_value=value)
    return usecase


async def _render(
    code: Optional[str],
    points: Decimal,
    bonus_days: int,
    i18n: Optional[object] = None,
    cabinet_url: str = "",
    browser_sign_in: bool = True,
    mode: ReferralLinkMode = ReferralLinkMode.PERMANENT,
    links: Optional[list[Any]] = None,
    created: Optional[Any] = None,
) -> dict:
    user = MagicMock(
        id=1,
        telegram_id=42,
        points=points,
        bonus_days=bonus_days,
        language=Locale.EN,
        personal_discount=0,
        purchase_discount=0,
        loyalty_discount=0,
    )
    manager = MagicMock()
    manager.middleware_data = {USER_KEY: user}
    stats = MagicMock(
        referral_code=code,
        points=points,
        bonus_days=bonus_days,
        counts_by_level={1: 3},
        program=MagicMock(link_mode=mode),
    )
    if i18n is None:
        i18n = MagicMock()
        i18n.get_translator_by_locale.return_value = MagicMock(get=lambda key, **kwargs: key)
    cache = MagicMock()
    cache.get_window = AsyncMock(return_value=MagicMock(banner_name=None, buttons=[]))
    bot = MagicMock()
    bot.me = AsyncMock(return_value=MagicMock(username="shop_bot"))

    return await referrals_getter.__dishka_orig_func__(
        manager,
        config=MagicMock(cabinet=MagicMock(url=cabinet_url)),
        get_banner=AsyncMock(),
        list_own_active_subscriptions=AsyncMock(return_value=[]),
        list_own_subscriptions=AsyncMock(return_value=[]),
        get_available_trial=AsyncMock(return_value=MagicMock(is_trial_available=False)),
        get_cabinet_auth_settings=MagicMock(
            system=AsyncMock(
                return_value=MagicMock(telegram_enabled=True, has_browser_sign_in=browser_sign_in)
            )
        ),
        get_shop_settings=_system(MagicMock(max_active_subscriptions=None)),
        get_referral_settings=_system(MagicMock(enabled=True, invite_max_active=3)),
        get_own_referral_stats=AsyncMock(return_value=stats),
        list_own_referral_invites=AsyncMock(return_value=links or []),
        create_own_referral_invite=AsyncMock(return_value=created),
        bot=bot,
        i18n=i18n,
        dialog_config_cache=cache,
    )


async def test_getter_builds_the_link_and_flags() -> None:
    data = await _render("ABC", Decimal("5"), 0)

    assert data["referral_url"] == "https://t.me/shop_bot?start=ref_ABC"
    assert data["has_points"] is True
    assert data["can_withdraw_points"] is True
    assert data["has_bonus_days"] is False
    assert data["window_text"] == "msg-referrals"


async def test_getter_builds_the_cabinet_link_only_with_a_cabinet() -> None:
    assert (await _render("ABC", Decimal("0"), 0))["cabinet_referral_url"] == ""
    data = await _render("ABC", Decimal("0"), 0, cabinet_url="https://my.shop")
    assert data["cabinet_referral_url"] == "https://my.shop/?ref=ABC"


async def test_getter_has_no_cabinet_link_without_browser_sign_in() -> None:
    data = await _render(
        "ABC", Decimal("0"), 0, cabinet_url="https://my.shop", browser_sign_in=False
    )
    assert data["cabinet_referral_url"] == ""


async def test_getter_without_a_code_has_no_link() -> None:
    data = await _render(None, Decimal("0"), 2, cabinet_url="https://my.shop")

    assert data["referral_url"] == ""
    assert data["cabinet_referral_url"] == ""
    assert data["has_points"] is False
    assert data["has_bonus_days"] is True


async def test_window_text_drops_zero_stats() -> None:
    hub = build_translator_hub(
        [Locale.EN], {Locale.EN: seeded_fluent_source(Locale.EN, "menu.ftl")}, Locale.EN
    )

    text = (await _render("ABC", Decimal("0"), 0, i18n=hub))["window_text"]

    assert "<b>Invited by you</b>: 3" in text
    assert "Invited by your friends" not in text
    assert "Points" not in text
    assert "Bonus days" not in text
    assert text.endswith("</blockquote>")

    text = (await _render("ABC", Decimal("5"), 2, i18n=hub))["window_text"]
    assert "<b>Points</b>: 5" in text
    assert "<b>Bonus days</b>: 2" in text


async def test_window_text_shows_the_cabinet_link_only_with_a_cabinet() -> None:
    hub = build_translator_hub(
        [Locale.EN], {Locale.EN: seeded_fluent_source(Locale.EN, "menu.ftl")}, Locale.EN
    )

    text = (await _render("ABC", Decimal("0"), 0, i18n=hub))["window_text"]
    assert "<b>Telegram</b>: <code>https://t.me/shop_bot?start=ref_ABC</code>" in text
    assert "Browser" not in text

    text = (await _render("ABC", Decimal("0"), 0, i18n=hub, cabinet_url="https://my.shop"))[
        "window_text"
    ]
    assert "<b>Browser</b>: <code>https://my.shop/?ref=ABC</code>" in text


def _about(locale: Locale, **settings: Any) -> str:
    hub = seeded_hub(locale, "menu.ftl")
    runner = hub.get_translator_by_locale(locale.value)
    values = reward_about_values(runner, ReferralSettingsDto(**settings))
    return render_window_text(runner, "msg-referrals-about", **values)


def test_about_describes_the_program_terms() -> None:
    text = _about(
        Locale.RU,
        max_level=2,
        reward_type=ReferralRewardType.EXTRA_DAYS,
        reward_strategy=ReferralRewardStrategy.AMOUNT,
        reward_amounts={1: Decimal("5"), 2: Decimal("2")},
        accrual_strategy=ReferralAccrualStrategy.EVERY_PAYMENT,
        invitee_reward_type=ReferralRewardType.EXTRA_DAYS,
        invitee_reward_amount=3,
    )

    assert "Вы получаете +5 дней за оплату друга. За каждую его оплату" in text
    assert "И сразу получает +3 бонусных дня." in text
    assert "Друзья ваших друзей тоже приносят награду:\n2 уровень — +2 дня за оплату друга" in text
    assert "Применяйте бонусные дни" in text
    validate_telegram_html(text, code=ErrorCode.TRANSLATION_HTML_INVALID)


def test_about_without_invitee_gift_or_deeper_levels() -> None:
    text = _about(
        Locale.EN,
        max_level=1,
        reward_type=ReferralRewardType.POINTS,
        reward_strategy=ReferralRewardStrategy.PERCENT,
        reward_amounts={1: Decimal("12.50")},
    )

    shown = html.unescape(text)
    assert "You get 12.5% of a friend's payment as points. For their first payment only." in shown
    assert "And becomes your referral." in text
    assert "Friends of your friends" not in text
    assert "Exchange your points" in text
    validate_telegram_html(text, code=ErrorCode.TRANSLATION_HTML_INVALID)


async def test_a_fraction_of_a_point_is_neither_shown_nor_withdrawable() -> None:
    i18n = MagicMock()
    seen: dict = {}

    def _get(key: str, **kwargs: object) -> str:
        if key == "msg-referrals":
            seen.update(kwargs)
        return key

    i18n.get_translator_by_locale.return_value = MagicMock(get=_get)

    data = await _render("ABC", Decimal("0.5"), 0, i18n)

    assert data["can_withdraw_points"] is False
    assert "0.5" not in str(seen["points"])


def _link(token: str, hours: int = 5) -> MagicMock:
    return MagicMock(token=token, expires_at=datetime_now() + timedelta(hours=hours))


async def test_one_time_mode_shares_the_newest_link_and_hides_the_reset() -> None:
    data = await _render(
        None,
        Decimal("0"),
        0,
        cabinet_url="https://my.shop",
        mode=ReferralLinkMode.ONE_TIME,
        links=[_link("OLDTOKEN0001"), _link("NEWTOKEN0001")],
    )

    assert data["referral_url"] == "https://t.me/shop_bot?start=ref_NEWTOKEN0001"
    assert data["cabinet_referral_url"] == "https://my.shop/?ref=NEWTOKEN0001"
    assert data["referral_reset_enabled"] is False
    assert data["can_add_referral_link"] is True
    assert data["referral_link_note"] == "frg-referral-one-time-link"


async def test_one_time_mode_makes_a_link_when_none_is_left_and_stops_at_the_limit() -> None:
    made = await _render(
        None, Decimal("0"), 0, mode=ReferralLinkMode.ONE_TIME, created=_link("FRESHTOKEN01")
    )
    full = await _render(
        None,
        Decimal("0"),
        0,
        mode=ReferralLinkMode.ONE_TIME,
        links=[_link("A00000000001"), _link("A00000000002"), _link("A00000000003")],
    )

    assert made["referral_url"].endswith("ref_FRESHTOKEN01")
    assert full["can_add_referral_link"] is False


async def test_one_time_note_renders_in_the_window_text() -> None:
    hub = build_translator_hub(
        [Locale.EN], {Locale.EN: seeded_fluent_source(Locale.EN, "menu.ftl")}, Locale.EN
    )

    text = (
        await _render(
            None, Decimal("0"), 0, i18n=hub, mode=ReferralLinkMode.ONE_TIME, links=[_link("T1")]
        )
    )["window_text"]
    permanent = (await _render("ABC", Decimal("0"), 0, i18n=hub))["window_text"]

    assert "get rewards! This is a one-time link" in text
    assert "Active links" not in text
    assert "get rewards!\n" in permanent
    assert "one-time" not in permanent
    validate_telegram_html(text, code=ErrorCode.TRANSLATION_HTML_INVALID)
