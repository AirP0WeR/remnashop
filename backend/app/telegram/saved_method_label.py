from typing import Optional

from fluentogram import TranslatorRunner

from app.core.enums import PaymentGatewayType, PaymentMethodKind


def _method_name(runner: TranslatorRunner, kind: Optional[PaymentMethodKind]) -> str:
    return runner.get(
        f"gateway-method-name.{kind.value}"
        if kind is not None
        else f"gateway-name.{PaymentGatewayType.YOOKASSA.value}"
    )


def saved_method_label(
    runner: TranslatorRunner, kind: Optional[PaymentMethodKind], last4: Optional[str]
) -> str:
    name = _method_name(runner, kind)
    # without digits it would read like the ordinary row of the same method
    return f"{name} •• {last4}" if last4 else runner.get("saved-method.unnumbered", name=name)


def saved_offer_label(
    runner: TranslatorRunner, kind: Optional[PaymentMethodKind], last4: Optional[str]
) -> str:
    """The saved method among the ways to pay, set apart from paying with a new card."""
    if last4:
        return runner.get("saved-method.card", last4=last4)
    return saved_method_label(runner, kind, last4)


def saved_method_to_unlink(
    runner: TranslatorRunner, kind: Optional[PaymentMethodKind], last4: Optional[str]
) -> str:
    """The method as the object of "unlink": "card •• 4444", or the method by name."""
    if last4:
        return runner.get("saved-method.unlink-card", last4=last4)
    return runner.get("saved-method.unlink-method", name=_method_name(runner, kind))
