from typing import Protocol


class UserBulkLaneDispatch(Protocol):
    async def kiq(self, *, job_id: str, lane: int) -> object: ...
