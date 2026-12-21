from typing import Any, Optional, Protocol


class PurchaseSubscriptionDispatch(Protocol):
    async def kiq(
        self,
        *,
        user_id: int,
        plan_snapshot: dict[str, Any],
        duration_days: int,
        price_paid: str,
        currency: str,
        purchase_type: str,
        target_subscription_id: Optional[int] = None,
        base_price: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        change_credit: Optional[str] = None,
        renew_other_plan: bool = False,
    ) -> object: ...


class GrantAddOnDispatch(Protocol):
    async def kiq(
        self, *, subscription_id: int, addon_id: int, idempotency_key: Optional[str] = None
    ) -> object: ...


class PanelSyncDispatch(Protocol):
    async def kiq(self, *, direction: str, **options: object) -> object: ...


class ProcessRemnawaveWebhookDispatch(Protocol):
    async def kiq(self, *, body: str) -> object: ...


class ApplyBlacklistSubscriptionActionDispatch(Protocol):
    async def kiq(self, *, user_ids: list[int]) -> object: ...


class LiftBlacklistSwitchOffsDispatch(Protocol):
    async def kiq(self, *, user_id: int) -> object: ...


class SubscriptionBulkLaneDispatch(Protocol):
    async def kiq(self, *, job_id: str, lane: int) -> object: ...
