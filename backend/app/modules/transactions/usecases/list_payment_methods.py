from dataclasses import replace
from typing import Final, Optional

from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, PaymentGatewayType, PaymentMethodKind
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.core.utils.telegram_text import PREMIUM_EMOJI_RE
from app.modules.gateways import (
    REQUIRE_PAID_PURCHASE_FIELD_KEY,
    YOOKASSA_ALL_METHODS,
    GatewayRepository,
    gateway_flags,
    yookassa_checkout_settings,
    yookassa_payment_methods,
    yookassa_recurring_enabled,
    yookassa_recurring_required,
)
from app.modules.settings import SettingsRepository, review_recurring_consent
from app.modules.transactions.dto import ListPaymentMethodsDto, PaymentMethodDto
from app.modules.transactions.gateways.registry import GATEWAY_REGISTRY, gateway_currency
from app.modules.transactions.repository import TransactionRepository
from app.modules.translations import TranslationRepository
from app.modules.users import UserDto

# edited in the translations editor, so the shop can say "Card / SBP" instead of a brand
_GATEWAY_NAME_MESSAGE: Final[str] = "gateway-name"
_METHOD_NAME_MESSAGE: Final[str] = "gateway-method-name"


class ListPaymentMethodsUseCase(UseCase[ListPaymentMethodsDto, list[PaymentMethodDto], UserDto]):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        gateway_repository: GatewayRepository,
        transaction_repository: TransactionRepository,
        settings_repository: SettingsRepository,
        translation_repository: TranslationRepository,
        uow: UnitOfWork,
    ) -> None:
        self._gateway_repository = gateway_repository
        self._transaction_repository = transaction_repository
        self._settings_repository = settings_repository
        self._translation_repository = translation_repository
        self._uow = uow

    async def _execute(self, actor: UserDto, data: ListPaymentMethodsDto) -> list[PaymentMethodDto]:
        methods: list[PaymentMethodDto] = []
        async with self._uow:
            shop_settings = await self._settings_repository.get_shop_settings()
            review_recurring = await review_recurring_consent(self._settings_repository, actor)
            names = await self._names(_GATEWAY_NAME_MESSAGE, actor.language)
            method_names: Optional[dict[str, str]] = None
            for gateway in await self._gateway_repository.get_all():
                if (
                    not gateway.is_active
                    or not gateway.is_configured
                    or not gateway.offered_in(in_telegram=data.in_telegram)
                ):
                    continue
                gateway_class = GATEWAY_REGISTRY.get(gateway.type)
                if gateway_class is None:
                    continue
                settings = await self._gateway_repository.get_raw_settings(gateway.type)
                if gateway_flags(gateway.type, settings).get(
                    REQUIRE_PAID_PURCHASE_FIELD_KEY, False
                ) and not await self._transaction_repository.has_paid_order_outside_stars(actor.id):
                    continue
                row = PaymentMethodDto(
                    gateway_type=gateway.type,
                    currency=gateway_currency(gateway.type, settings),
                    name=names.get(gateway.type, gateway.type.value),
                    # the client decides: ask for an email or hide the method
                    requires_email=shop_settings.payment_email is None
                    and gateway_class.requires_customer_email(settings),
                    asks_email=shop_settings.payment_email is None,
                    recurring_available=gateway.type is PaymentGatewayType.YOOKASSA
                    and yookassa_recurring_enabled(
                        yookassa_checkout_settings(
                            settings,
                            review_recurring=review_recurring,
                            in_telegram=data.in_telegram,
                        )
                    ),
                    recurring_required=gateway.type is PaymentGatewayType.YOOKASSA
                    and yookassa_recurring_required(gateway.values),
                    is_recommended=gateway.is_recommended,
                )
                kinds = (
                    yookassa_payment_methods(settings)
                    if gateway.type is PaymentGatewayType.YOOKASSA and data.split_methods
                    else []
                )
                # the full page alone is the gateway's one row, named as the gateway
                if not any(kinds):
                    methods.append(row)
                    continue
                if method_names is None:
                    method_names = await self._names(_METHOD_NAME_MESSAGE, actor.language)
                methods.extend(
                    replace(
                        row,
                        method=kind,
                        name=_method_name(method_names, kind),
                        is_recommended=gateway.is_recommended
                        and kind == gateway.recommended_method,
                    )
                    for kind in kinds
                )
        # the recommended one leads; the rest keep the shop's gateway order
        return sorted(methods, key=lambda method: not method.is_recommended)

    async def _names(self, message: str, language: Locale) -> dict[str, str]:
        default_locale = await self._translation_repository.get_default_locale()
        entries = await self._translation_repository.list_message(
            message, [language, default_locale]
        )
        names: dict[str, str] = {}
        # the customer's language wins; the default fills what it leaves blank
        for locale in (default_locale, language):
            for entry in entries:
                # a premium emoji is the bot's icon: the cabinet shows the method's logo
                name = PREMIUM_EMOJI_RE.sub("", entry.value).strip()
                if entry.locale is locale and name:
                    names[entry.attribute_id] = name
        return names


def _method_name(names: dict[str, str], kind: Optional[PaymentMethodKind]) -> str:
    key = kind.value if kind is not None else YOOKASSA_ALL_METHODS
    return names.get(key, key)
