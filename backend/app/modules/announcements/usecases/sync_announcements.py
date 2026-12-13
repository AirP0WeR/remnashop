from datetime import timedelta
from functools import partial
from typing import Final

import httpx
from loguru import logger

from app.core.actor import Actor
from app.core.db.uow import UnitOfWork
from app.core.usecase import UseCase
from app.core.utils.time import datetime_now
from app.modules.announcements.dispatch import PushAnnouncementDispatch
from app.modules.announcements.feed import FeedError, parse_feed
from app.modules.announcements.fetch import fetch_feed
from app.modules.announcements.repository import AnnouncementRepository

# older items are history by the time a shop first syncs them: no push burst after an update
PUSH_WINDOW: Final[timedelta] = timedelta(hours=24)


class SyncAnnouncementsUseCase(UseCase[None, None]):
    required_permission = None

    def __init__(
        self,
        announcement_repository: AnnouncementRepository,
        uow: UnitOfWork,
        push_dispatch: PushAnnouncementDispatch,
    ) -> None:
        self._announcement_repository = announcement_repository
        self._uow = uow
        self._push_dispatch = push_dispatch

    async def _execute(self, actor: Actor, data: None) -> None:
        try:
            items = parse_feed(await fetch_feed())
        except (httpx.HTTPError, FeedError) as error:
            # an unreachable or broken feed must not wipe what admins already have
            logger.warning(f"Announcements feed sync failed, keeping the current set: {error}")
            return
        now = datetime_now()
        async with self._uow:
            await self._announcement_repository.replace_all(items)
            due = await self._announcement_repository.claim_due_pushes(
                now=now, since=now - PUSH_WINDOW
            )
            for announcement_id in due:
                await self._uow.after_commit(
                    partial(self._push_dispatch.kiq, announcement_id=announcement_id)
                )
        logger.info(f"Announcements feed synced: {len(items)} items, {len(due)} to push")
