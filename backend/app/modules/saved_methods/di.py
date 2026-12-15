from dishka import Provider, Scope, provide

from app.modules.saved_methods.repository import SavedMethodRepository


class SavedMethodsProvider(Provider):
    scope = Scope.REQUEST

    saved_method_repository = provide(SavedMethodRepository)


def get_saved_methods_providers() -> list[Provider]:
    return [SavedMethodsProvider()]
