from typing import cast

from dishka import Provider, Scope, provide, provide_all

from app.modules.announcements.dispatch import PushAnnouncementDispatch
from app.modules.announcements.repository import AnnouncementRepository
from app.modules.announcements.tasks import push_announcement_task
from app.modules.announcements.usecases import (
    DismissAnnouncementsUseCase,
    ListAnnouncementsUseCase,
    MarkAnnouncementsSeenUseCase,
    PushAnnouncementUseCase,
    SyncAnnouncementsUseCase,
)


class AnnouncementsProvider(Provider):
    scope = Scope.REQUEST

    announcement_repository = provide(AnnouncementRepository)
    use_cases = provide_all(
        DismissAnnouncementsUseCase,
        ListAnnouncementsUseCase,
        MarkAnnouncementsSeenUseCase,
        PushAnnouncementUseCase,
        SyncAnnouncementsUseCase,
    )

    @provide(scope=Scope.APP)
    def push_announcement_dispatch(self) -> PushAnnouncementDispatch:
        return cast(PushAnnouncementDispatch, push_announcement_task)


def get_announcements_providers() -> list[Provider]:
    return [AnnouncementsProvider()]
