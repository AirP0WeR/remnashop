from app.core.exceptions import AppError, AuthenticationError, ValidationError


def as_input_error(error: AppError) -> AppError:
    # the session is live here: a 401 would make the client refresh, replay a
    # spent code or state, then sign the user out
    if isinstance(error, AuthenticationError):
        return ValidationError(str(error), code=error.code)
    return error
