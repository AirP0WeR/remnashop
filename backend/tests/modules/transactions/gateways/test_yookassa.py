import base64
import hashlib
import hmac
import json
import time
from decimal import Decimal
from typing import Final, Optional

import httpx
import pytest

from app.core.enums import PaymentGatewayType, PaymentMethodKind, TransactionStatus
from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError, PaymentGatewayError, ValidationError
from app.modules.gateways import is_gateway_configured
from app.modules.gateways.field_catalog import (
    GATEWAY_FIELD_CATALOG,
    gateway_settings_error,
    gateway_splits_channels,
    validate_gateway_field_values,
)
from app.modules.saved_methods import CardLabelDto
from app.modules.transactions.gateways.base import PaymentHttpClient, WebhookSignal
from app.modules.transactions.gateways.yookassa import RELAY_ACCOUNT, YooKassaGateway
from tests.modules.transactions.gateways.support import (
    NO_HTTP,
    ORDER_REF,
    PAYMENT_TEXT,
    RETURN_URL,
    WEBHOOK_URL,
    HttpRecorder,
    json_response,
    make_order,
    webhook,
)

_SETTINGS = {"shop_id": "1000", "api_key": "test_key"}


def _gateway(*, http: PaymentHttpClient = NO_HTTP) -> YooKassaGateway:
    return YooKassaGateway(
        settings=_SETTINGS, webhook_url=WEBHOOK_URL, return_url=RETURN_URL, http=http
    )


def _payment(**overrides: object) -> dict[str, object]:
    payment: dict[str, object] = {
        "id": "yk-1",
        "status": "succeeded",
        "paid": True,
        "amount": {"value": "500.00", "currency": "RUB"},
        "metadata": {"order_ref": ORDER_REF},
    }
    payment.update(overrides)
    return payment


async def test_create_payment_sends_idempotence_key_and_order_ref() -> None:
    http = HttpRecorder(
        json_response({"id": "yk-1", "confirmation": {"confirmation_url": "https://pay/1"}}),
    )

    intent = await _gateway(http=http.client).create_payment(make_order(), PAYMENT_TEXT)

    assert intent.provider_payment_id == "yk-1"
    assert intent.confirmation_url == "https://pay/1"
    assert http.last.headers["Idempotence-Key"] == ORDER_REF
    assert http.last_json()["metadata"] == {"order_ref": ORDER_REF}


async def test_create_payment_receipt_item_carries_subject_and_mode() -> None:
    http = HttpRecorder(
        json_response({"id": "yk-1", "confirmation": {"confirmation_url": "https://pay/1"}}),
    )
    gateway = YooKassaGateway(
        settings={**_SETTINGS, "vat_code": "1"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=http.client,
    )

    await gateway.create_payment(make_order(customer_email="a@b.ru"), PAYMENT_TEXT)

    body = http.last_json()
    item = body["receipt"]["items"][0]
    assert body["description"] == item["description"] == PAYMENT_TEXT.description
    assert item["payment_subject"] == "service"
    assert item["payment_mode"] == "full_payment"


async def test_parse_webhook_flags_only_payment_succeeded() -> None:
    paid = await _gateway().parse_webhook(
        webhook({"event": "payment.succeeded", "object": _payment()})
    )
    refund = await _gateway().parse_webhook(
        webhook({"event": "refund.succeeded", "object": {"id": "rf-1", "status": "succeeded"}})
    )

    assert paid is not None and paid.claims_paid is True
    assert paid.reference == ORDER_REF
    assert paid.provider_payment_id == "yk-1"
    assert refund is not None and refund.claims_paid is False


async def test_parse_webhook_payment_canceled_reports_canceled() -> None:
    signal = await _gateway().parse_webhook(
        webhook({"event": "payment.canceled", "object": _payment(status="canceled")})
    )
    assert signal is not None and signal.claims_paid is False
    assert signal.reported_status is TransactionStatus.CANCELED


async def test_parse_webhook_rejects_malformed_body() -> None:
    with pytest.raises(PaymentGatewayError):
        await _gateway().parse_webhook(webhook(b"not json"))


async def test_fetch_payment_reads_the_payment_with_the_api_timeout() -> None:
    http = HttpRecorder(json_response(_payment()))
    order = make_order(external_payment_id="yk-1")
    signal = await _gateway(http=http.client).parse_webhook(
        webhook({"event": "payment.succeeded", "object": _payment()})
    )
    assert signal is not None

    confirmed = await _gateway(http=http.client).confirm(order, signal)

    assert confirmed is not None
    assert confirmed.provider_payment_id == "yk-1"
    assert http.last.url.path == "/v3/payments/yk-1"
    assert http.last.extensions["timeout"]["read"] == 8.0


async def test_confirm_rejects_when_the_api_reports_pending() -> None:
    http = HttpRecorder(json_response(_payment(status="pending", paid=False)))
    signal = await _gateway(http=http.client).parse_webhook(
        webhook({"event": "payment.succeeded", "object": _payment()})
    )
    assert signal is not None

    assert (
        await _gateway(http=http.client).confirm(make_order(external_payment_id="yk-1"), signal)
        is None
    )


async def test_fetch_payment_uses_and_verifies_callback_id_when_create_response_was_lost() -> None:
    http = HttpRecorder(json_response(_payment()))
    signal = await _gateway().parse_webhook(
        webhook({"event": "payment.succeeded", "object": _payment()})
    )
    assert signal is not None
    payment = await _gateway(http=http.client).confirm(make_order(), signal)
    assert payment is not None
    assert http.last.url.path == "/v3/payments/yk-1"


async def test_callback_id_cannot_credit_a_payment_for_another_order() -> None:
    http = HttpRecorder(json_response(_payment(metadata={"order_ref": "another-order"})))
    signal = WebhookSignal(reference=ORDER_REF, claims_paid=True, provider_payment_id="yk-1")
    assert await _gateway(http=http.client).confirm(make_order(), signal) is None


async def test_fetch_payment_propagates_http_errors() -> None:
    http = HttpRecorder(lambda request: httpx.Response(500))
    signal = await _gateway(http=http.client).parse_webhook(
        webhook({"event": "payment.succeeded", "object": _payment()})
    )
    assert signal is not None
    with pytest.raises(httpx.HTTPStatusError):
        await _gateway(http=http.client).confirm(make_order(external_payment_id="yk-1"), signal)


async def test_parse_webhook_refund_reports_refunded_against_the_payment() -> None:
    signal = await _gateway().parse_webhook(
        webhook(
            {
                "event": "refund.succeeded",
                "object": {"id": "rf-1", "payment_id": "yk-1", "status": "succeeded"},
            }
        )
    )
    assert signal is not None and signal.claims_paid is False
    assert signal.reported_status is TransactionStatus.REFUNDED
    assert signal.provider_payment_id == "yk-1"


async def test_parse_webhook_refund_carries_the_refund_amount() -> None:
    signal = await _gateway().parse_webhook(
        webhook(
            {
                "event": "refund.succeeded",
                "object": {
                    "id": "rf-1",
                    "payment_id": "yk-1",
                    "amount": {"value": "50.00", "currency": "RUB"},
                },
            }
        )
    )
    assert signal is not None
    assert signal.refund_amount == Decimal("50.00") and signal.refund_currency == "RUB"


def _refund_signal() -> WebhookSignal:
    return WebhookSignal(
        reference="",
        claims_paid=False,
        provider_payment_id="yk-1",
        reported_status=TransactionStatus.REFUNDED,
        refund_amount=Decimal("500.00"),
        refund_currency="RUB",
    )


def _canceled_signal() -> WebhookSignal:
    return WebhookSignal(
        reference="",
        claims_paid=False,
        provider_payment_id="yk-1",
        reported_status=TransactionStatus.CANCELED,
    )


async def test_confirm_reported_ignores_a_refund_the_api_does_not_show() -> None:
    http = HttpRecorder(json_response(_payment()))
    order = make_order(external_payment_id="yk-1")

    assert await _gateway(http=http.client).confirm_reported(order, _refund_signal()) is None
    assert http.last.url.path == "/v3/payments/yk-1"


async def test_confirm_reported_takes_the_refund_amount_from_the_api() -> None:
    http = HttpRecorder(
        json_response(_payment(refunded_amount={"value": "100.00", "currency": "RUB"}))
    )
    order = make_order(external_payment_id="yk-1")

    confirmed = await _gateway(http=http.client).confirm_reported(order, _refund_signal())

    assert confirmed is not None
    assert confirmed.refund_amount == Decimal("100.00") and confirmed.refund_currency == "RUB"


@pytest.mark.parametrize(("api_status", "confirmed"), [("succeeded", False), ("canceled", True)])
async def test_confirm_reported_checks_a_cancel_against_the_api(
    api_status: str, confirmed: bool
) -> None:
    http = HttpRecorder(json_response(_payment(status=api_status, paid=api_status == "succeeded")))
    order = make_order(external_payment_id="yk-1")

    result = await _gateway(http=http.client).confirm_reported(order, _canceled_signal())

    assert (result is not None) is confirmed


async def test_confirm_reported_without_a_stored_payment_id_is_ignored() -> None:
    assert await _gateway().confirm_reported(make_order(), _refund_signal()) is None


async def test_check_payment_finds_the_payment_by_its_stored_id() -> None:
    http = HttpRecorder(json_response(_payment()))

    payment = await _gateway(http=http.client).check_payment(make_order(external_payment_id="yk-1"))

    assert payment is not None and payment.provider_payment_id == "yk-1"
    assert http.last.url.path == "/v3/payments/yk-1"


@pytest.mark.parametrize(
    ("enabled", "consent", "is_test", "saved"),
    [
        (False, True, False, False),
        (True, True, False, True),
        (True, False, False, False),
        (True, True, True, False),
    ],
)
async def test_saving_a_method_requires_the_shop_flag_and_a_real_recurring_order(
    enabled: bool, consent: bool, is_test: bool, saved: bool
) -> None:
    http = HttpRecorder(
        json_response({"id": "yk-1", "confirmation": {"confirmation_url": "https://pay/1"}})
    )
    gateway = YooKassaGateway(
        settings={**_SETTINGS, "payment_mode": "both" if enabled else "single"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=http.client,
    )
    await gateway.create_payment(
        make_order(recurring_consent_id=1 if consent else None, is_test=is_test), PAYMENT_TEXT
    )
    assert http.last_json()["save_payment_method"] is saved


async def test_recurring_charge_uses_saved_id_without_redirect_and_keeps_receipt() -> None:
    http = HttpRecorder(json_response({"id": "yk-recurring", "status": "pending"}))
    gateway = YooKassaGateway(
        settings={**_SETTINGS, "payment_mode": "both", "vat_code": "1"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=http.client,
    )
    order = make_order(
        is_recurring=True, customer_email="buyer@example.com", yookassa_receipt_vat_code=1
    )
    first = await gateway.create_recurring_payment(order, PAYMENT_TEXT, "saved-method")
    await gateway.create_recurring_payment(order, PAYMENT_TEXT, "saved-method")
    body = http.last_json()
    assert first.confirmation_url is None
    assert first.provider_payment_id == "yk-recurring"
    assert body["payment_method_id"] == "saved-method"
    assert "confirmation" not in body and "save_payment_method" not in body
    assert body["capture"] is True
    assert body["receipt"]["customer"]["email"] == "buyer@example.com"
    assert {r.headers["Idempotence-Key"] for r in http.requests} == {ORDER_REF}


@pytest.mark.parametrize("saved", [True, False, "true", None])
async def test_saved_method_is_taken_only_from_verified_api_data(saved: object) -> None:
    http = HttpRecorder(json_response(_payment(payment_method={"id": "token", "saved": saved})))
    payment = await _gateway(http=http.client).check_payment(make_order(external_payment_id="yk-1"))
    assert payment is not None
    assert payment.saved_payment_method_id == ("token" if saved is True else None)
    assert "token" not in repr(payment)


@pytest.mark.parametrize(
    ("card", "expected"),
    [
        (
            {"last4": "4444", "expiry_month": "08", "expiry_year": "2028"},
            CardLabelDto(last4="4444", expiry_month=8, expiry_year=2028),
        ),
        ({"last4": "4444"}, CardLabelDto(last4="4444")),
        (
            {"last4": "44 <b>", "expiry_month": "13", "expiry_year": "abc"},
            CardLabelDto(),
        ),
        ("not a card", None),
        (None, None),
    ],
)
async def test_card_label_takes_only_well_formed_values(
    card: object, expected: Optional[CardLabelDto]
) -> None:
    method = {"id": "token", "type": "bank_card", "saved": True, "card": card}
    http = HttpRecorder(json_response(_payment(payment_method=method)))
    payment = await _gateway(http=http.client).check_payment(make_order(external_payment_id="yk-1"))
    assert payment is not None
    assert payment.card == expected


@pytest.mark.parametrize("amount", [{}, {"value": "NaN", "currency": "RUB"}, {"value": "500"}])
async def test_recurring_verification_rejects_missing_or_invalid_amount(amount: dict) -> None:
    http = HttpRecorder(json_response(_payment(amount=amount)))
    with pytest.raises(PaymentGatewayError):
        await _gateway(http=http.client).check_payment(make_order(external_payment_id="yk-1"))


async def test_recurring_verification_rejects_a_different_payment_id() -> None:
    http = HttpRecorder(json_response(_payment(id="some-other-payment")))
    with pytest.raises(PaymentGatewayError):
        await _gateway(http=http.client).check_payment(make_order(external_payment_id="yk-1"))


@pytest.mark.parametrize("stored", [False, True])
@pytest.mark.parametrize("mismatch", ["reference", "amount", "currency", "id"])
async def test_cancellation_confirmation_rejects_payment_for_another_order(stored, mismatch):
    values = {"status": "canceled", "paid": False}
    values.update(
        {
            "reference": {"metadata": {"order_ref": "other"}},
            "amount": {"amount": {"value": "499.00", "currency": "RUB"}},
            "currency": {"amount": {"value": "500.00", "currency": "USD"}},
            "id": {"id": "different-payment"},
        }[mismatch]
    )
    http = HttpRecorder(json_response(_payment(**values)))
    signal = WebhookSignal(
        reference=ORDER_REF,
        claims_paid=False,
        provider_payment_id="yk-1",
        reported_status=TransactionStatus.CANCELED,
    )
    order = make_order(external_payment_id="yk-1" if stored else None)
    if mismatch == "id":
        with pytest.raises(PaymentGatewayError):
            await _gateway(http=http.client).confirm_reported(order, signal)
    else:
        assert await _gateway(http=http.client).confirm_reported(order, signal) is None


_CABINET_SETTINGS: Final[dict[str, str]] = {
    **_SETTINGS,
    "cabinet_shop_enabled": "true",
    "cabinet_shop_id": "2000",
    "cabinet_api_key": "cabinet_key",
}
_RELAY_SETTINGS: Final[dict[str, str]] = {
    "relay_enabled": "true",
    "relay_url": "https://agg.example/",
    "relay_ingress_secret": "ingress",
    "relay_forward_secret": "forward",
}


def _basic_auth(shop_id: str, key: str) -> str:
    return "Basic " + base64.b64encode(f"{shop_id}:{key}".encode()).decode()


@pytest.mark.parametrize(
    ("settings", "in_telegram", "account"),
    [
        (_SETTINGS, False, "1000"),
        (_CABINET_SETTINGS, True, "1000"),
        (_CABINET_SETTINGS, False, "2000"),
        ({**_CABINET_SETTINGS, **_RELAY_SETTINGS}, False, RELAY_ACCOUNT),
    ],
)
def test_account_for_picks_the_channels_shop(
    settings: dict[str, str], in_telegram: bool, account: Optional[str]
) -> None:
    assert YooKassaGateway.account_for(settings, in_telegram=in_telegram) == account


@pytest.mark.parametrize(
    ("account", "auth"),
    [
        ("2000", _basic_auth("2000", "cabinet_key")),
        ("1000", _basic_auth("1000", "test_key")),
        # an order from before the shops were split
        (None, _basic_auth("1000", "test_key")),
    ],
)
async def test_confirm_asks_the_shop_the_order_was_paid_into(
    account: Optional[str], auth: str
) -> None:
    http = HttpRecorder(json_response(_payment()))
    gateway = YooKassaGateway(
        settings=_CABINET_SETTINGS, webhook_url=WEBHOOK_URL, return_url=RETURN_URL, http=http.client
    )
    order = make_order(external_payment_id="yk-1", gateway_account=account)

    assert await gateway.check_payment(order) is not None
    assert http.last.headers["Authorization"] == auth


async def test_a_cabinet_order_is_still_checked_after_its_shop_is_switched_off() -> None:
    http = HttpRecorder(json_response(_payment()))
    gateway = YooKassaGateway(
        settings={**_CABINET_SETTINGS, "cabinet_shop_enabled": "false"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=http.client,
    )

    await gateway.check_payment(make_order(external_payment_id="yk-1", gateway_account="2000"))

    assert http.last.headers["Authorization"] == _basic_auth("2000", "cabinet_key")


async def test_an_order_of_a_shop_no_longer_configured_is_refused() -> None:
    order = make_order(external_payment_id="yk-1", gateway_account="2000")

    with pytest.raises(PaymentGatewayError):
        await _gateway().check_payment(order)


def test_settings_require_the_fields_of_the_active_mode() -> None:
    assert is_gateway_configured(PaymentGatewayType.YOOKASSA, _SETTINGS)
    assert is_gateway_configured(PaymentGatewayType.YOOKASSA, _RELAY_SETTINGS)
    assert not is_gateway_configured(
        PaymentGatewayType.YOOKASSA, {**_SETTINGS, "cabinet_shop_enabled": "true"}
    )
    assert not is_gateway_configured(
        PaymentGatewayType.YOOKASSA, {**_RELAY_SETTINGS, "relay_forward_secret": ""}
    )


@pytest.mark.parametrize("url", ["http://agg.example", "https://", "agg.example"])
def test_a_relay_url_other_than_https_is_refused_on_save(url: str) -> None:
    with pytest.raises(ValidationError):
        validate_gateway_field_values(PaymentGatewayType.YOOKASSA, {"relay_url": url})


def _relay_gateway(http: PaymentHttpClient = NO_HTTP) -> YooKassaGateway:
    return YooKassaGateway(
        settings={**_SETTINGS, **_RELAY_SETTINGS},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=http,
    )


async def test_relay_request_is_signed_over_the_bytes_sent_and_carries_no_shop_key() -> None:
    http = HttpRecorder(
        json_response({"id": "yk-1", "confirmation": {"confirmation_url": "https://agg/go"}}),
    )

    await _relay_gateway(http.client).create_payment(
        make_order(gateway_account=RELAY_ACCOUNT), PAYMENT_TEXT
    )

    request = http.last
    assert str(request.url) == "https://agg.example/agg/v1/payments"
    assert "Authorization" not in request.headers
    assert request.headers["Idempotence-Key"] == ORDER_REF
    timestamp = request.headers["X-Timestamp"]
    expected = hmac.new(b"ingress", f"{timestamp}.".encode() + request.content, hashlib.sha256)
    assert request.headers["X-Signature"] == expected.hexdigest()


async def test_relay_status_request_signs_an_empty_body() -> None:
    http = HttpRecorder(json_response(_payment()))

    await _relay_gateway(http.client).check_payment(
        make_order(external_payment_id="yk-1", gateway_account=RELAY_ACCOUNT)
    )

    request = http.last
    assert request.url.path == "/agg/v1/payments/yk-1"
    timestamp = request.headers["X-Timestamp"]
    expected = hmac.new(b"ingress", f"{timestamp}.".encode(), hashlib.sha256)
    assert request.headers["X-Signature"] == expected.hexdigest()


def _relayed(body: bytes, *, secret: bytes = b"forward", age_s: int = 0) -> dict[str, str]:
    timestamp = str(int(time.time()) - age_s)
    signature = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return {"X-Paygate-Timestamp": timestamp, "X-Paygate-Signature": signature}


async def test_relay_webhook_with_a_valid_signature_is_parsed() -> None:
    body = json.dumps({"event": "payment.succeeded", "object": _payment()}).encode()

    signal = await _relay_gateway().parse_webhook(webhook(body, _relayed(body)))

    assert signal is not None and signal.claims_paid is True
    assert signal.reference == ORDER_REF


_PAID_BODY: Final[bytes] = json.dumps({"event": "payment.succeeded", "object": _payment()}).encode()


@pytest.mark.parametrize(
    "headers",
    [
        _relayed(b"another body"),
        _relayed(_PAID_BODY, secret=b"wrong"),
        _relayed(_PAID_BODY, age_s=301),
        {**_relayed(_PAID_BODY), "X-Paygate-Timestamp": "\u00b2"},
    ],
    ids=["other-body", "wrong-secret", "stale", "non-ascii-digit"],
)
async def test_relay_webhook_without_a_valid_signature_is_refused(
    headers: dict[str, str],
) -> None:
    with pytest.raises(PaymentGatewayError):
        await _relay_gateway().parse_webhook(webhook(_PAID_BODY, headers))


@pytest.mark.parametrize(
    ("settings", "account", "url"),
    [
        # relay switched off: its orders still go through it
        ({**_SETTINGS, **_RELAY_SETTINGS, "relay_enabled": "false"}, RELAY_ACCOUNT, "agg.example"),
        # relay switched on: orders paid directly are still checked directly
        ({**_SETTINGS, **_RELAY_SETTINGS}, "1000", "api.yookassa.ru"),
    ],
)
async def test_an_order_is_checked_the_way_it_was_paid(
    settings: dict[str, str], account: str, url: str
) -> None:
    http = HttpRecorder(json_response(_payment()))
    gateway = YooKassaGateway(
        settings=settings, webhook_url=WEBHOOK_URL, return_url=RETURN_URL, http=http.client
    )

    await gateway.check_payment(make_order(external_payment_id="yk-1", gateway_account=account))

    assert http.last.url.host == url


async def test_a_relay_order_without_the_relay_configured_is_refused() -> None:
    order = make_order(external_payment_id="yk-1", gateway_account=RELAY_ACCOUNT)

    with pytest.raises(PaymentGatewayError):
        await _gateway().check_payment(order)


def test_a_relay_signed_notification_is_told_apart_by_its_header() -> None:
    relay_off = YooKassaGateway(
        settings={**_SETTINGS, **_RELAY_SETTINGS, "relay_enabled": "false"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=NO_HTTP,
    )
    assert relay_off.is_signed_notification(webhook(_PAID_BODY, _relayed(_PAID_BODY)))
    assert not _relay_gateway().is_signed_notification(webhook(_PAID_BODY))


async def test_a_relay_signed_notification_is_checked_even_with_the_relay_off() -> None:
    gateway = YooKassaGateway(
        settings={**_SETTINGS, **_RELAY_SETTINGS, "relay_enabled": "false"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=NO_HTTP,
    )

    with pytest.raises(PaymentGatewayError):
        await gateway.parse_webhook(webhook(_PAID_BODY, _relayed(_PAID_BODY, secret=b"wrong")))


async def test_an_order_from_before_the_split_never_falls_through_to_the_cabinet_shop() -> None:
    gateway = YooKassaGateway(
        settings={
            **_RELAY_SETTINGS,
            "cabinet_shop_id": "2000",
            "cabinet_api_key": "cabinet_key",
        },
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=NO_HTTP,
    )

    with pytest.raises(PaymentGatewayError):
        await gateway.check_payment(make_order(external_payment_id="yk-1", gateway_account=None))


def test_a_paygate_header_without_a_forward_secret_keeps_the_ip_check() -> None:
    assert not _gateway().is_signed_notification(webhook(_PAID_BODY, _relayed(_PAID_BODY)))


@pytest.mark.parametrize(
    "url", ["https://[abc", "https://agg.example/?x=1", "https://agg.example/#top"]
)
def test_a_relay_url_that_isnt_a_base_address_is_refused_on_save(url: str) -> None:
    with pytest.raises(ValidationError):
        validate_gateway_field_values(PaymentGatewayType.YOOKASSA, {"relay_url": url})


def test_the_cabinet_shop_cannot_repeat_the_main_one() -> None:
    assert (
        gateway_settings_error(
            PaymentGatewayType.YOOKASSA, {**_CABINET_SETTINGS, "cabinet_shop_id": "1000"}
        )
        is ErrorCode.GATEWAY_SHOP_DUPLICATE
    )


def test_the_relay_needs_no_shop_ids_even_with_the_cabinet_switch_on() -> None:
    values = {**_RELAY_SETTINGS, "cabinet_shop_enabled": "true"}

    assert gateway_settings_error(PaymentGatewayType.YOOKASSA, values) is None


def test_the_dashboard_asks_for_the_shops_unless_the_relay_is_on() -> None:
    catalog = GATEWAY_FIELD_CATALOG[PaymentGatewayType.YOOKASSA]
    waived_by = {spec.key: spec.required_unless for spec in catalog}

    assert {key for key, switch in waived_by.items() if switch == "relay_enabled"} == {
        "shop_id",
        "api_key",
        "cabinet_shop_id",
        "cabinet_api_key",
    }


@pytest.mark.parametrize(
    ("settings", "splits"),
    [
        (_SETTINGS, False),
        (_CABINET_SETTINGS, True),
        ({**_CABINET_SETTINGS, **_RELAY_SETTINGS}, False),
        ({"shop_id": "1000"}, False),
    ],
)
def test_the_channels_split_only_into_a_cabinet_shop_of_their_own(
    settings: dict[str, str], splits: bool
) -> None:
    assert gateway_splits_channels(PaymentGatewayType.YOOKASSA, settings) is splits


@pytest.mark.parametrize(
    ("account", "shop"),
    [("2000", "2000"), (None, "1000"), (RELAY_ACCOUNT, RELAY_ACCOUNT)],
    ids=["cabinet", "before-the-split", "relay"],
)
async def test_a_saved_card_belongs_to_the_shop_the_order_was_paid_into(
    account: Optional[str], shop: str
) -> None:
    http = HttpRecorder(json_response(_payment(payment_method={"id": "token", "saved": True})))
    gateway = YooKassaGateway(
        settings={**_CABINET_SETTINGS, **_RELAY_SETTINGS, "relay_enabled": "false"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=http.client,
    )
    if account == RELAY_ACCOUNT:
        gateway = _relay_gateway(http.client)

    payment = await gateway.check_payment(
        make_order(external_payment_id="yk-1", gateway_account=account)
    )

    assert payment is not None and payment.payment_method_shop_id == shop


@pytest.mark.parametrize(
    ("settings", "account", "takes"),
    [
        (_SETTINGS, "1000", True),
        (_SETTINGS, "2000", False),
        (_CABINET_SETTINGS, "2000", True),
        ({**_CABINET_SETTINGS, "cabinet_shop_enabled": "false"}, "2000", False),
        ({**_SETTINGS, **_RELAY_SETTINGS}, RELAY_ACCOUNT, True),
        ({**_SETTINGS, **_RELAY_SETTINGS}, "1000", False),
    ],
)
def test_a_saved_card_is_charged_only_while_its_shop_takes_payments(
    settings: dict[str, str], account: str, takes: bool
) -> None:
    assert YooKassaGateway.shop_takes_payments(settings, account) is takes


def _refund(**overrides: object) -> dict[str, object]:
    refund: dict[str, object] = {
        "id": "rf-1",
        "status": "succeeded",
        "payment_id": "yk-1",
        "amount": {"value": "500.00", "currency": "RUB"},
    }
    refund.update(overrides)
    return refund


def _refund_api(
    refund: dict[str, object],
    *,
    canceled: int = 0,
    listed: Optional[list[dict[str, object]]] = None,
    status_code: int = 200,
) -> HttpRecorder:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            items = [_refund(id=f"rf-c{n}", status="canceled") for n in range(canceled)]
            return httpx.Response(200, json={"type": "list", "items": items + (listed or [])})
        return httpx.Response(status_code, json=refund)

    return HttpRecorder(respond)


async def test_refund_returns_the_whole_payment_under_a_key_of_the_order() -> None:
    http = _refund_api(_refund())

    done = await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1"))

    assert done is True
    listed, created = http.requests
    assert listed.url.path == "/v3/refunds"
    assert listed.url.params["payment_id"] == "yk-1"
    assert created.url == "https://api.yookassa.ru/v3/refunds"
    assert created.headers["Idempotence-Key"] == f"refund-{ORDER_REF}-0"
    assert http.last_json() == {
        "payment_id": "yk-1",
        "amount": {"value": "500.00", "currency": "RUB"},
    }


async def test_a_refund_after_declined_ones_takes_a_new_key() -> None:
    http = _refund_api(_refund(), canceled=2)

    await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1"))

    assert http.last.headers["Idempotence-Key"] == f"refund-{ORDER_REF}-2"


async def test_refund_still_processing_is_not_done() -> None:
    http = _refund_api(_refund(status="pending"))

    assert await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1")) is False


async def test_a_declined_refund_is_a_conflict() -> None:
    http = _refund_api(
        _refund(
            status="canceled",
            cancellation_details={"party": "yoo_money", "reason": "insufficient_funds"},
        )
    )

    with pytest.raises(ConflictError) as error:
        await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1"))

    assert error.value.code is ErrorCode.TRANSACTION_REFUND_DECLINED
    assert "insufficient_funds" in str(error.value)


@pytest.mark.parametrize(("status_code", "outcome"), [(400, "refused"), (500, "outcome unknown")])
async def test_a_failed_refund_request_keeps_the_body_out(status_code: int, outcome: str) -> None:
    http = _refund_api({"description": "secret detail"}, status_code=status_code)

    with pytest.raises(PaymentGatewayError) as error:
        await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1"))

    assert str(error.value) == f"YooKassa refund {outcome}: HTTP {status_code}"


async def test_refund_of_another_payment_is_refused() -> None:
    http = _refund_api(_refund(payment_id="yk-2"))

    with pytest.raises(PaymentGatewayError):
        await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1"))


async def test_refund_through_the_relay_goes_to_its_mirror() -> None:
    http = _refund_api(_refund())
    gateway = YooKassaGateway(
        settings=_RELAY_SETTINGS, webhook_url=WEBHOOK_URL, return_url=RETURN_URL, http=http.client
    )

    await gateway.refund(make_order(external_payment_id="yk-1", gateway_account=RELAY_ACCOUNT))

    listed, created = http.requests
    assert listed.url.path == "/agg/v1/refunds"
    assert created.url == "https://agg.example/agg/v1/refunds"
    assert created.headers["Idempotence-Key"] == f"refund-{ORDER_REF}-0"


@pytest.mark.parametrize(("status", "done"), [("succeeded", True), ("pending", False)])
async def test_a_refund_already_at_yookassa_is_reported_without_a_new_one(
    status: str, done: bool
) -> None:
    http = _refund_api(_refund(), listed=[_refund(status=status)])

    result = await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1"))

    assert result is done
    assert [request.method for request in http.requests] == ["GET"]


async def test_a_partly_refunded_payment_is_not_refunded_again() -> None:
    http = _refund_api(_refund(), listed=[_refund(amount={"value": "100.00", "currency": "RUB"})])

    with pytest.raises(ConflictError) as error:
        await _gateway(http=http.client).refund(make_order(external_payment_id="yk-1"))

    assert error.value.code is ErrorCode.TRANSACTION_NOT_REFUNDABLE
    assert [request.method for request in http.requests] == ["GET"]


@pytest.mark.parametrize(
    ("method", "code"),
    [
        (PaymentMethodKind.SBP, "sbp"),
        (PaymentMethodKind.BANK_CARD, "bank_card"),
        (PaymentMethodKind.SBERPAY, "sberbank"),
        (PaymentMethodKind.TPAY, "tinkoff_bank"),
        (PaymentMethodKind.ALFA_PAY, "alfa_pay"),
        (PaymentMethodKind.YOO_MONEY, "yoo_money"),
    ],
)
async def test_create_payment_sends_the_chosen_method(method: PaymentMethodKind, code: str) -> None:
    http = HttpRecorder(
        json_response({"id": "yk-1", "confirmation": {"confirmation_url": "https://pay/1"}})
    )
    gateway = YooKassaGateway(
        settings={**_SETTINGS, "payment_mode": "both"},
        webhook_url=WEBHOOK_URL,
        return_url=RETURN_URL,
        http=http.client,
    )

    await gateway.create_payment(
        make_order(payment_method=method, recurring_consent_id=1), PAYMENT_TEXT
    )

    body = http.last_json()
    assert body["payment_method_data"] == {"type": code}
    assert body["save_payment_method"] is True


async def test_create_payment_without_a_method_leaves_the_choice_to_yookassa() -> None:
    http = HttpRecorder(
        json_response({"id": "yk-1", "confirmation": {"confirmation_url": "https://pay/1"}})
    )

    await _gateway(http=http.client).create_payment(make_order(), PAYMENT_TEXT)

    assert "payment_method_data" not in http.last_json()


@pytest.mark.parametrize(
    ("code", "method"),
    [("sbp", PaymentMethodKind.SBP), ("sberbank", PaymentMethodKind.SBERPAY), ("cash", None)],
)
async def test_confirm_reports_the_method_the_order_was_paid_with(
    code: str, method: Optional[PaymentMethodKind]
) -> None:
    paid = _payment(payment_method={"type": code, "id": "pm-1", "saved": False})
    http = HttpRecorder(json_response(paid))
    signal = await _gateway(http=http.client).parse_webhook(
        webhook({"event": "payment.succeeded", "object": paid})
    )
    assert signal is not None

    confirmed = await _gateway(http=http.client).confirm(
        make_order(external_payment_id="yk-1"), signal
    )

    assert confirmed is not None
    assert confirmed.payment_method is method
