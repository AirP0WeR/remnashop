from typing import Optional

from app.core.db.uow import UnitOfWork
from app.core.enums import Currency, PaymentGatewayType, PurchaseType
from app.core.security.permissions import Permission
from app.core.usecase import UseCase
from app.modules.gateways import (
    GatewayRepository,
    yookassa_checkout_settings,
    yookassa_recurring_enabled,
)
from app.modules.recurring_payments.checkout import RecurringCheckoutConsent
from app.modules.recurring_payments.dto import CheckoutRecurringTermsDto, RecurringTerms
from app.modules.recurring_payments.policy import recurring_policy
from app.modules.recurring_payments.ports import RecurringTermsTexts
from app.modules.recurring_payments.terms import build_recurring_terms
from app.modules.settings import SettingsRepository, review_recurring_consent
from app.modules.transactions import CheckoutPricer, CreateCheckoutDto
from app.modules.users import UserDto


class GetCheckoutRecurringTermsUseCase(
    UseCase[CreateCheckoutDto, CheckoutRecurringTermsDto, UserDto]
):
    required_permission = Permission.PUBLIC

    def __init__(
        self,
        pricer: CheckoutPricer,
        gateway_repository: GatewayRepository,
        uow: UnitOfWork,
        recurring_terms_texts: RecurringTermsTexts,
        recurring_checkout_consent: RecurringCheckoutConsent,
        settings_repository: SettingsRepository,
    ) -> None:
        self._pricer = pricer
        self._gateways = gateway_repository
        self._uow = uow
        self._recurring_terms_texts = recurring_terms_texts
        self._recurring_checkout_consent = recurring_checkout_consent
        self._settings_repository = settings_repository

    async def _execute(self, actor: UserDto, data: CreateCheckoutDto) -> CheckoutRecurringTermsDto:
        terms = await self._terms(actor, data)
        if terms is None:
            return CheckoutRecurringTermsDto(terms=None)
        async with self._uow:
            prechecked = await self._recurring_checkout_consent.starts_ticked(
                actor.id, data, await self._yookassa_settings(actor, data)
            )
        return CheckoutRecurringTermsDto(terms=terms, prechecked=prechecked)

    async def _terms(self, actor: UserDto, data: CreateCheckoutDto) -> Optional[RecurringTerms]:
        if (
            data.gateway_type is not PaymentGatewayType.YOOKASSA
            or data.currency is not Currency.RUB
        ):
            return None
        known_squads = await self._pricer.known_squads()
        async with self._uow:
            gateway = await self._gateways.get_by_type(data.gateway_type)
            settings = await self._yookassa_settings(actor, data)
            if not (
                gateway.is_active and gateway.is_configured and yookassa_recurring_enabled(settings)
            ):
                return None
            plan, user = await self._pricer.load_purchasable_plan(
                actor.id,
                data.plan_id,
                data.plan_code,
                data.target_subscription_id if data.purchase_type is PurchaseType.RENEW else None,
                known_squads=known_squads,
            )
        user = await self._pricer.drop_dead_promocode_discounts(user)
        quote = await self._pricer.quote(
            plan,
            data.duration_days,
            data.currency,
            user,
            method_markup_percent=await self._pricer.method_markup(
                data.gateway_type, data.payment_method
            ),
            gateway_min_amount=await self._pricer.gateway_min_amount(
                data.gateway_type, data.currency
            ),
        )
        if plan.is_trial or data.duration_days <= 0 or quote.final_price <= 0:
            return None
        return await build_recurring_terms(
            texts=self._recurring_terms_texts,
            policy=recurring_policy(settings),
            user_id=actor.id,
            plan_id=plan.id,
            target_subscription_id=data.target_subscription_id,
            purchase_type=data.purchase_type,
            initial_amount=quote.final_price,
            amount_limit=quote.method_base_price,
            currency=data.currency,
            duration_days=data.duration_days,
            locale=data.legal_locale or user.language,
            channel=data.channel,
            method_markup_percent=quote.method_markup_percent,
            gateway_min_amount=quote.gateway_min_amount,
        )

    async def _yookassa_settings(self, actor: UserDto, data: CreateCheckoutDto) -> dict[str, str]:
        return yookassa_checkout_settings(
            await self._gateways.get_raw_settings(PaymentGatewayType.YOOKASSA),
            review_recurring=await review_recurring_consent(self._settings_repository, actor),
            in_telegram=data.in_telegram,
        )
