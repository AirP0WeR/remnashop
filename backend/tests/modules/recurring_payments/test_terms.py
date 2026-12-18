from decimal import Decimal
from typing import Union

from app.core.enums import Currency, Locale, PurchaseChannel, PurchaseType
from app.modules.recurring_payments.dto import RecurringTerms, RecurringTermsTextDto
from app.modules.recurring_payments.policy import RecurringPolicy, recurring_policy
from app.modules.recurring_payments.terms import build_recurring_terms
from tests.fakes.recurring import ShippedRecurringTermsTexts


class _EchoTexts:
    def __init__(self) -> None:
        self.calls: list[tuple[Locale, dict[str, Union[str, int]]]] = []

    async def render(
        self, locale: Locale, channel: PurchaseChannel, args: dict[str, Union[str, int]]
    ) -> RecurringTermsTextDto:
        self.calls.append((locale, args))
        return RecurringTermsTextDto(summary=f"summary:{args['amount']}", text=f"text:{args}")


async def _terms(texts: _EchoTexts, policy: RecurringPolicy, days: int = 30):  # type: ignore[no-untyped-def]
    return await build_recurring_terms(
        texts=texts,
        policy=policy,
        user_id=3,
        plan_id=1,
        target_subscription_id=None,
        purchase_type=PurchaseType.NEW,
        initial_amount=Decimal("90"),
        amount_limit=Decimal("100"),
        currency=Currency.RUB,
        duration_days=days,
        locale=Locale.RU,
        channel=PurchaseChannel.BOT,
    )


async def test_the_notice_is_promised_no_earlier_than_the_plan_allows() -> None:
    texts = _EchoTexts()
    await _terms(texts, recurring_policy({}))
    await _terms(texts, recurring_policy({}), days=1)
    assert [args["notice_hours"] for _, args in texts.calls] == [48, 24]


async def test_terms_text_comes_from_translation_keys() -> None:
    texts = _EchoTexts()
    terms = await _terms(texts, recurring_policy({}))
    assert terms.summary == "summary:100"
    assert terms.text.startswith("text:")
    locale, args = texts.calls[0]
    assert locale is Locale.RU
    assert args["retention_days"] == 30 and args["lead_hours"] == 24


async def test_terms_snapshot_the_policy_they_were_shown_with() -> None:
    texts = _EchoTexts()
    policy = recurring_policy(
        {"recurring_retry_minutes": "15", "recurring_max_overdue_hours": "48"}
    )
    terms = await _terms(texts, policy)
    assert terms.retry_minutes == 15 and terms.max_overdue_hours == 48
    assert texts.calls[0][1]["retry_minutes"] == 15


async def test_terms_id_changes_with_the_text() -> None:
    first = await _terms(_EchoTexts(), recurring_policy({}))

    class _Edited(_EchoTexts):
        async def render(self, locale, channel, args):  # type: ignore[no-untyped-def]
            return RecurringTermsTextDto(summary="edited", text="edited")

    second = await _terms(_Edited(), recurring_policy({}))
    assert first.terms_id != second.terms_id


def test_policy_reads_gateway_settings_and_falls_back_to_defaults() -> None:
    assert recurring_policy({"recurring_lead_hours": "1"}).lead_minutes == 60
    defaults = recurring_policy({"recurring_lead_hours": ""})
    assert defaults.lead_minutes == 1440 and defaults.retry_minutes == 5
    assert defaults.max_overdue_hours == 96 and defaults.notice_lead_minutes == 2880


def test_policy_clamps_a_stored_value_outside_its_bounds() -> None:
    assert recurring_policy({"recurring_lead_hours": "100"}).lead_minutes == 1440


async def test_terms_leave_out_the_current_payment_when_nothing_is_charged_now() -> None:
    async def build(initial: str) -> str:
        terms = await build_recurring_terms(
            texts=ShippedRecurringTermsTexts(),
            policy=recurring_policy({}),
            user_id=3,
            plan_id=1,
            target_subscription_id=7,
            purchase_type=PurchaseType.RENEW,
            initial_amount=Decimal(initial),
            amount_limit=Decimal("100"),
            currency=Currency.RUB,
            duration_days=30,
            locale=Locale.RU,
            channel=PurchaseChannel.CABINET,
        )
        return terms.text

    assert (await build("0")).startswith("- Продление: не более 100 ₽")
    assert (await build("90")).startswith("- Текущая оплата: 90 ₽\n- Продление")
    # kopecks in full, as the customer is charged
    assert (await build("134.1")).startswith("- Текущая оплата: 134,10 ₽\n")
    assert (await build("16915")).startswith("- Текущая оплата: 16\xa0915 ₽\n")


async def _card_terms(markup: Decimal):  # type: ignore[no-untyped-def]
    return await build_recurring_terms(
        texts=_EchoTexts(),
        policy=recurring_policy({}),
        user_id=3,
        plan_id=1,
        target_subscription_id=None,
        purchase_type=PurchaseType.NEW,
        initial_amount=Decimal("93.15"),
        amount_limit=Decimal("103.50"),
        currency=Currency.RUB,
        duration_days=30,
        locale=Locale.RU,
        channel=PurchaseChannel.BOT,
        method_markup_percent=markup,
    )


async def test_terms_carry_method_markup() -> None:
    terms = await _card_terms(Decimal("3.5"))
    plain = await _card_terms(Decimal("0"))

    assert terms.method_markup_percent == Decimal("3.5")
    assert terms.terms_id != plain.terms_id


async def test_terms_without_method_markup_read_as_zero() -> None:
    stored = (await _card_terms(Decimal("0"))).model_dump(mode="json")
    stored.pop("method_markup_percent")

    assert RecurringTerms.model_validate(stored).method_markup_percent == 0


async def test_terms_name_the_saved_card_only_where_one_tap_is_on() -> None:
    on = {"payment_mode": "both", "one_tap_enabled": "true"}
    plain_texts, card_texts = _EchoTexts(), _EchoTexts()
    plain = await _terms(plain_texts, recurring_policy({"payment_mode": "both"}))
    with_card = await _terms(card_texts, recurring_policy(on))
    assert (plain.one_tap, with_card.one_tap) == (False, True)
    assert plain_texts.calls[0][1]["one_tap"] == "no"
    assert card_texts.calls[0][1]["one_tap"] == "yes"
    assert plain.terms_id != with_card.terms_id
    # a shop without auto-renewal saves no cards
    assert not recurring_policy({**on, "payment_mode": "single"}).one_tap
