from typing import Optional, Protocol

from app.core.enums import PurchaseChannel


class SavedMethodUsage(Protocol):
    """What renews automatically from the customer's cards."""

    async def auto_renewed_subscriptions(self, method_ids: list[int]) -> dict[int, list[int]]: ...

    async def release(
        self, method_ids: list[int], *, channel: PurchaseChannel, ip_address: Optional[str]
    ) -> None: ...
