from typing import Protocol


class PushAnnouncementDispatch(Protocol):
    async def kiq(self, *, announcement_id: str) -> object: ...
