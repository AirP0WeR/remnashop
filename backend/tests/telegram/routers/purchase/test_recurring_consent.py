from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from aiogram_dialog.widgets.kbd import Button
from aiogram_dialog.widgets.text import Format

import app.telegram.routers.menu.section_links as section_links
from app.core.enums import Currency, Locale, PurchaseChannel, PurchaseType
from app.modules.recurring_payments.dto import CheckoutRecurringTermsDto
from app.modules.recurring_payments.policy import recurring_policy
from app.modules.recurring_payments.terms import build_recurring_terms
from app.telegram.routers.purchase.dialog import confirm
from app.telegram.routers.purchase.getters import confirm_getter
from app.telegram.routers.purchase.handlers import (
    PAYMENT_URL_KEY,
    RECURRING_ACCEPTED_KEY,
    RECURRING_TERMS_KEY,
    _store_method,
    checkout_data,
    on_recurring_choice,
)
from tests.fakes.recurring import ShippedRecurringTermsTexts
from tests.telegram.routers.purchase.test_getters import _CATALOG, _PRICED, _i18n, _manager


async def _terms(config, *, amount="500"):
    return await build_recurring_terms(
        texts=ShippedRecurringTermsTexts(),
        policy=recurring_policy({}),
        user_id=1,
        plan_id=10,
        target_subscription_id=None,
        purchase_type=PurchaseType.NEW,
        initial_amount=Decimal("199"),
        amount_limit=Decimal(amount),
        currency=Currency.RUB,
        duration_days=30,
        locale=Locale.RU,
        channel=PurchaseChannel.BOT,
    )


def _checkout_manager():
    manager = _manager(
        {
            **_PRICED,
            "prices": dict(_PRICED["prices"]),
            "plan_name": "Plan 10",
            "currency": "RUB",
            "gateway_type": "YOOKASSA",
            "price_key": "YOOKASSA",
            "recurring_available": True,
        }
    )
    manager.start_data = {}
    return manager


async def _render(manager, terms, *, prechecked=False):
    return await confirm_getter.__dishka_orig_func__(
        manager,
        list_active_plans=AsyncMock(return_value=_CATALOG),
        list_own_subscriptions=AsyncMock(return_value=[]),
        list_visible_legal_documents=MagicMock(execute=AsyncMock(return_value=[])),
        bot=MagicMock(me=AsyncMock(return_value=MagicMock(username="shop_bot"))),
        get_recurring_terms=AsyncMock(
            return_value=CheckoutRecurringTermsDto(terms=terms, prechecked=prechecked)
        ),
        i18n=_i18n(),
    )


async def _choice(manager, enabled=True):
    manager.item_id = manager.dialog_data[RECURRING_TERMS_KEY]["terms_id"][:16]
    await on_recurring_choice(
        AsyncMock(id="consent-click"),
        Button(Format("x"), id="recurring_on" if enabled else "recurring_off"),
        manager,
    )


async def test_confirmation_starts_unchecked_and_shows_terms_before_consent(config):
    manager = _checkout_manager()
    terms = await _terms(config)
    before = await _render(manager, terms)
    assert before["recurring_on"] and not before["recurring_off"]
    # the pitch until it's taken; the terms are linked once it is
    assert terms.summary.split(" ")[0] in before["window_text"]
    assert _TERMS_LINK not in before["window_text"]
    assert not checkout_data(manager).recurring_consent
    manager.is_preview.return_value = False
    manager.current_context.return_value.stack_id = ""
    manager.current_context.return_value.id = "test"
    keyboard = await confirm.render_kbd(before, manager)
    labels = [button.text for row in keyboard.inline_keyboard for button in row]
    # the switch sits in a ListGroup: it must still read the window's data
    assert any("btn-recurring.consent-off" in label for label in labels)
    assert not any("btn-recurring.consent-on" in label for label in labels)
    await _choice(manager)
    after = await _render(manager, terms)
    assert not after["recurring_on"] and after["recurring_off"]
    # once taken, the pitch goes; the terms are linked in the last line beside the offer
    assert terms.summary.split(" ")[0] not in after["window_text"]
    assert "'documents': 'recurring'" in after["window_text"]
    assert _TERMS_LINK in after["window_text"]
    keyboard = await confirm.render_kbd(after, manager)
    labels = [button.text for row in keyboard.inline_keyboard for button in row]
    assert any("btn-recurring.consent-on" in label for label in labels)
    assert all(
        len(button.callback_data.encode()) <= 64
        for row in keyboard.inline_keyboard
        for button in row
    )
    checkout = checkout_data(manager)
    assert checkout.recurring_consent and checkout.recurring_terms_id == terms.terms_id
    assert checkout.consent_event_id == "consent-click"


async def test_repeated_disable_clicks_do_not_restore_consent(config):
    manager = _checkout_manager()
    await _render(manager, await _terms(config))
    await _choice(manager)
    await _choice(manager, False)
    await _choice(manager, False)
    await _render(manager, await _terms(config))
    assert not checkout_data(manager).recurring_consent


async def test_changed_terms_clear_the_previous_checkbox(config):
    manager = _checkout_manager()
    await _render(manager, await _terms(config))
    await _choice(manager)
    result = await _render(manager, await _terms(config, amount="600"))
    assert not checkout_data(manager).recurring_consent
    assert "600" in result["window_text"]


async def test_method_selection_resets_consent_and_the_old_payment_link(config):
    manager = _checkout_manager()
    await _render(manager, await _terms(config))
    await _choice(manager)
    manager.dialog_data[PAYMENT_URL_KEY] = "https://old-payment"
    _store_method(
        manager.dialog_data,
        {"gateway_type": "YOOKASSA", "currency": "RUB", "recurring_available": True},
    )
    assert RECURRING_ACCEPTED_KEY not in manager.dialog_data
    assert RECURRING_TERMS_KEY not in manager.dialog_data
    assert PAYMENT_URL_KEY not in manager.dialog_data


_TERMS_LINK = "terms-recurring"


async def _open_terms(manager, monkeypatch):
    # the link in the window: Telegram sends "/start terms-recurring" into the same chat
    sent = AsyncMock()
    monkeypatch.setattr(section_links, "send_recurring_terms", sent)
    manager.has_context.return_value = True
    manager.current_context.return_value.dialog_data = manager.dialog_data
    message = AsyncMock()
    await section_links.on_recurring_terms_link(
        message,
        manager.middleware_data["user"],
        manager,
        list_visible_legal_documents=None,
        i18n=_i18n(),
        redis=None,
    )
    message.delete.assert_awaited_once()
    return sent.await_args.args[5] if sent.await_args else None


async def test_terms_link_sends_the_same_text_without_clearing_consent(config, monkeypatch):
    manager = _checkout_manager()
    terms = await _terms(config)
    await _render(manager, terms)
    await _choice(manager)
    assert await _open_terms(manager, monkeypatch) == terms.text
    assert manager.dialog_data[RECURRING_ACCEPTED_KEY] == terms.terms_id


async def test_unavailable_recurring_payments_hide_both_buttons_and_clear_consent(config):
    manager = _checkout_manager()
    await _render(manager, await _terms(config))
    await _choice(manager)
    result = await _render(manager, None)
    assert not any(result[key] for key in ("recurring_on", "recurring_off"))
    assert "terms-recurring" not in result["window_text"]
    assert not checkout_data(manager).recurring_consent


async def test_a_stale_checkbox_cannot_accept_replacement_terms(config):
    manager = _checkout_manager()
    old = await _terms(config)
    await _render(manager, old)
    await _render(manager, await _terms(config, amount="600"))
    manager.item_id = old.terms_id[:16]
    await on_recurring_choice(
        AsyncMock(id="stale-click"), Button(Format("x"), id="recurring_on"), manager
    )
    assert RECURRING_ACCEPTED_KEY not in manager.dialog_data
    assert not checkout_data(manager).recurring_consent


async def test_recurring_only_hides_pay_until_the_customer_consents(config):
    manager = _checkout_manager()
    manager.dialog_data["recurring_required"] = True
    before = await _render(manager, await _terms(config))
    assert not before["can_pay"]
    manager.is_preview.return_value = False
    manager.current_context.return_value.stack_id = ""
    manager.current_context.return_value.id = "test"
    keyboard = await confirm.render_kbd(before, manager)
    assert before["pay_text"].text not in [
        button.text for row in keyboard.inline_keyboard for button in row
    ]
    await _choice(manager)
    after = await _render(manager, await _terms(config))
    assert after["can_pay"]
    keyboard = await confirm.render_kbd(after, manager)
    assert after["pay_text"].text in [
        button.text for row in keyboard.inline_keyboard for button in row
    ]


async def test_terms_can_be_read_without_giving_consent(config, monkeypatch):
    manager = _checkout_manager()
    terms = await _terms(config)
    await _render(manager, terms)
    assert await _open_terms(manager, monkeypatch) == terms.text
    assert RECURRING_ACCEPTED_KEY not in manager.dialog_data


async def test_a_box_the_shop_starts_ticked_follows_the_terms_until_unticked(config):
    manager = _checkout_manager()
    terms = await _terms(config)
    shown = await _render(manager, terms, prechecked=True)
    assert shown["recurring_off"] and checkout_data(manager).recurring_terms_id == terms.terms_id
    changed = await _terms(config, amount="600")
    await _render(manager, changed, prechecked=True)
    assert checkout_data(manager).recurring_terms_id == changed.terms_id
    await _choice(manager, False)
    result = await _render(manager, await _terms(config, amount="700"), prechecked=True)
    assert result["recurring_on"] and not checkout_data(manager).recurring_consent
    # another method: the shop's starting state again
    _store_method(
        manager.dialog_data,
        {"gateway_type": "YOOKASSA", "currency": "RUB", "recurring_available": True},
    )
    again = await _render(manager, await _terms(config, amount="800"), prechecked=True)
    assert again["recurring_off"] and checkout_data(manager).recurring_consent
