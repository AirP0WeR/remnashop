from unittest.mock import AsyncMock, MagicMock

from app.core.config import AppConfig
from app.core.enums import Locale, PurchaseChannel
from app.modules.customer_notifications.recurring_terms_texts import RecurringTermsTextRenderer
from app.modules.notifications import NotificationRenderer

_ARGS = {
    "initial": "90",
    "has_initial": "yes",
    "amount": "100",
    "currency": "RUB",
    "currency_symbol": "₽",
    "days": 30,
    "lead_hours": 24,
    "notice_hours": 48,
    "retry_hours": "1, 3",
    "retry_minutes": 5,
    "overdue_hours": 96,
    "retention_days": 30,
}


def _factory(fluent: dict[Locale, str]) -> MagicMock:
    renderer = NotificationRenderer(fluent, default_locale=Locale.EN)
    return MagicMock(build=AsyncMock(return_value=renderer))


def _texts(fluent: dict[Locale, str], document: str = "document") -> RecurringTermsTextRenderer:
    return RecurringTermsTextRenderer(
        _factory(fluent), AppConfig.get(), MagicMock(body=AsyncMock(return_value=document))
    )


async def test_terms_use_the_shops_edited_translation() -> None:
    edited = "recurring-terms-summary = short { $amount }\nrecurring-terms-text = full { $days }\n"
    rendered = await _texts({Locale.RU: edited}).render(Locale.RU, PurchaseChannel.BOT, _ARGS)
    assert rendered.summary == "short 100" and rendered.text == "full 30\n\ndocument"


async def test_terms_never_come_out_empty_when_the_keys_are_missing() -> None:
    rendered = await _texts({Locale.RU: "other = x\n"}).render(
        Locale.RU, PurchaseChannel.BOT, _ARGS
    )
    assert "за 24 ч. до окончания подписки" in rendered.summary
    assert "Текущая оплата: 90 ₽" in rendered.text


async def test_terms_append_the_shops_terms_document_for_the_channel() -> None:
    legal = MagicMock(body=AsyncMock(return_value="## Rules"))
    texts = RecurringTermsTextRenderer(_factory({}), AppConfig.get(), legal)
    rendered = await texts.render(Locale.RU, PurchaseChannel.CABINET, _ARGS)
    assert rendered.text.endswith("\n\n## Rules")
    kind, channel, locale = legal.body.await_args.args
    assert kind.value == "RECURRING_TERMS" and channel is PurchaseChannel.CABINET
    assert locale is Locale.RU


async def test_terms_are_the_figures_alone_without_a_shown_document() -> None:
    edited = "recurring-terms-summary = short { $amount }\nrecurring-terms-text = full { $days }\n"
    texts = RecurringTermsTextRenderer(
        _factory({Locale.RU: edited}), AppConfig.get(), MagicMock(body=AsyncMock(return_value=None))
    )
    rendered = await texts.render(Locale.RU, PurchaseChannel.BOT, _ARGS)
    assert rendered.text == "full 30"


async def test_terms_say_the_card_is_saved_even_when_the_shop_rewrote_the_text() -> None:
    edited = "recurring-terms-summary = short\nrecurring-terms-text = full\n"
    texts = _texts({Locale.RU: edited}, document="## Rules")

    plain = await texts.render(Locale.RU, PurchaseChannel.BOT, {**_ARGS, "one_tap": "no"})
    saved = await texts.render(Locale.RU, PurchaseChannel.BOT, {**_ARGS, "one_tap": "yes"})

    assert plain.text == "full\n\n## Rules"
    figures, line, document = saved.text.replace("\n\n", "\n").split("\n")
    assert (figures, document) == ("full", "## Rules")
    assert "сохранится в вашем аккаунте" in line


async def test_terms_use_the_shops_own_saved_card_line() -> None:
    edited = (
        "recurring-terms-summary = short\nrecurring-terms-text = full\n"
        "recurring-terms-saved-card = - ours\n"
    )
    rendered = await _texts({Locale.RU: edited}).render(
        Locale.RU, PurchaseChannel.BOT, {**_ARGS, "one_tap": "yes"}
    )
    assert rendered.text == "full\n- ours\n\ndocument"
