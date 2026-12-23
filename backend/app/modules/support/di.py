from dishka import Provider, Scope, provide, provide_all

from app.modules.support.repository import SupportRepository
from app.modules.support.usecases import (
    CloseTicketUseCase,
    ListOwnTicketsUseCase,
    ListTicketsUseCase,
    OpenTicketUseCase,
    ReadOwnTicketUseCase,
    ReadTicketUseCase,
    ReplyToOwnTicketUseCase,
    ReplyToTicketUseCase,
)


class SupportProvider(Provider):
    scope = Scope.REQUEST
    support_repository = provide(SupportRepository)
    use_cases = provide_all(
        ListOwnTicketsUseCase,
        ListTicketsUseCase,
        ReadOwnTicketUseCase,
        ReadTicketUseCase,
        ReplyToOwnTicketUseCase,
        ReplyToTicketUseCase,
        OpenTicketUseCase,
        CloseTicketUseCase,
    )


def get_support_providers() -> list[Provider]:
    return [SupportProvider()]
