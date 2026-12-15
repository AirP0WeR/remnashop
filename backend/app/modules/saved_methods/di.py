from dishka import Provider, Scope, alias, provide

from app.modules.saved_methods.repository import SavedMethodRepository
from app.modules.users import SavedMethodEraser


class SavedMethodsProvider(Provider):
    scope = Scope.REQUEST

    saved_method_repository = provide(SavedMethodRepository)
    saved_method_eraser = alias(source=SavedMethodRepository, provides=SavedMethodEraser)


def get_saved_methods_providers() -> list[Provider]:
    return [SavedMethodsProvider()]
