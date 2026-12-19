from datetime import datetime
from typing import Optional

from app.modules.subscriptions.dto import SubscriptionDto, SwitchOffDto


def expiry_with_paused_time(
    subscription: SubscriptionDto, hold: Optional[SwitchOffDto], lifted_at: datetime
) -> Optional[datetime]:
    """The expiry moved on by the time the admin's pause held, when it was to give it back;
    None when nothing is owed: no such pause, an unlimited term, or one already over when
    paused."""
    if hold is None or not hold.return_days or subscription.is_unlimited:
        return None
    if subscription.expire_at <= hold.created_at:
        return None
    return subscription.expire_at + (lifted_at - hold.created_at)
