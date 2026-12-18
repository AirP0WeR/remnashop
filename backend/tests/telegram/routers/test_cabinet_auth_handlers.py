from types import SimpleNamespace
from typing import Any, ClassVar, Optional

import pytest
from redis.asyncio import Redis

from app.core.config import AppConfig
from app.core.constants import (
    ICON_ID_KEY_SUFFIX,
    TELEGRAM_LINK_CONFIRM_PREFIX,
    TELEGRAM_LINK_DECLINE_PREFIX,
    TELEGRAM_SIGNIN_CONFIRM_PREFIX,
    TELEGRAM_SIGNIN_DECLINE_PREFIX,
    TTL_5M,
)
from app.core.enums import Locale
from app.modules.cabinet_auth import (
    AnswerBotSignInUseCase,
    DeeplinkStore,
    DescribeBotSignInUseCase,
    InviteCodesDto,
    IssueBotSignInLinkUseCase,
)
from app.modules.identity_links.dto import TelegramLinkRequestDto
from app.modules.identity_links.usecases import AnswerTelegramLinkUseCase
from app.telegram.routers.cabinet_auth import handlers
from app.telegram.routers.cabinet_auth.handlers import (
    on_link_answer,
    on_signin_answer,
    on_start_webauth,
)


class _Runner:
    def get(self, key: str, **kwargs: Any) -> str:
        # no premium icons: the glyph rides in the label
        return "" if key.endswith(ICON_ID_KEY_SUFFIX) else key


class _Hub:
    translators_map: ClassVar[dict[str, list[Any]]] = {"en": [], "ru": []}
    root_locale = "en"

    def __init__(self) -> None:
        self.locales: list[str] = []

    def get_translator_by_locale(self, locale: str) -> _Runner:
        self.locales.append(locale)
        return _Runner()


class _Message:
    def __init__(self, text: str, telegram_id: int = 9, language_code: str = "en") -> None:
        self.text = text
        self.from_user = SimpleNamespace(
            id=telegram_id, full_name="Ann", username="ann", language_code=language_code
        )
        self.sent: list[dict[str, Any]] = []

    async def answer(
        self,
        text: str,
        reply_markup: Optional[Any] = None,
        parse_mode: Optional[str] = None,
        important: bool = False,
    ) -> dict[str, Any]:
        sent = {"text": text, "markup": reply_markup}
        if important:
            sent["important"] = True
        self.sent.append(sent)
        return sent


_USER: Any = SimpleNamespace(id=7, language=Locale.EN)


class _Describe:
    def __init__(self, request: Optional[TelegramLinkRequestDto]) -> None:
        self._request = request

    async def execute(self, start_token: str) -> Optional[TelegramLinkRequestDto]:
        return self._request


_NO_REQUEST: Any = _Describe(None)
_NO_SIGNIN: Any = _Describe(None)


class _Answer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any, bool]] = []

    async def execute(self, start_token: str, profile: Any, *, taken: bool = False) -> bool:
        self.calls.append((start_token, profile, taken))
        return True


_NO_ANSWER: Any = _Answer()


@pytest.fixture(autouse=True)
def deletions(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, int]]:
    scheduled: list[tuple[Any, int]] = []
    monkeypatch.setattr(
        handlers, "delete_later", lambda sent, seconds: scheduled.append((sent, seconds))
    )
    return scheduled


async def test_start_sends_a_one_time_sign_in_button(
    redis: Redis, config: AppConfig, monkeypatch: Any, deletions: list[tuple[Any, int]]
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto())
    message = _Message(f"/start webauth_{start}")

    await on_start_webauth(
        message,
        IssueBotSignInLinkUseCase(store, config),
        _Hub(),
        _USER,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]

    assert message.sent[0]["text"] == "ntf-cabinet-login.link"
    button = message.sent[0]["markup"].inline_keyboard[0][0]
    assert button.text == "btn-cabinet-login.open-icon btn-cabinet-login.open"
    assert button.url.startswith("https://cabinet.example.com/login/bot#token=")
    signin = button.url.split("token=", 1)[1]
    grant = await store.take_signin(signin)
    assert grant is not None and grant.profile.telegram_id == 9
    # the button goes with the link's own lifetime
    assert deletions == [(message.sent[0], TTL_5M)]


async def test_second_start_with_the_same_link_says_expired(
    redis: Redis, config: AppConfig, monkeypatch: Any
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto())
    issue = IssueBotSignInLinkUseCase(store, config)

    await on_start_webauth(
        _Message(f"/start webauth_{start}"),
        issue,
        _Hub(),
        _USER,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]
    again = _Message(f"/start webauth_{start}")
    await on_start_webauth(
        again,
        issue,
        _Hub(),
        _USER,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]

    assert again.sent[0]["text"] == "ntf-cabinet-login.expired"
    assert again.sent[0]["markup"] is None


async def test_start_with_unknown_token_says_expired(
    redis: Redis, config: AppConfig, monkeypatch: Any
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    message = _Message("/start webauth_" + "x" * 43)

    await on_start_webauth(
        message,
        IssueBotSignInLinkUseCase(DeeplinkStore(redis), config),
        _Hub(),
        _USER,  # type: ignore[arg-type]
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )

    assert message.sent[0]["text"] == "ntf-cabinet-login.expired"


async def test_start_without_a_cabinet_url_sends_no_button(
    redis: Redis, config: AppConfig, monkeypatch: Any
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", None)
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto())
    message = _Message(f"/start webauth_{start}")

    await on_start_webauth(
        message,
        IssueBotSignInLinkUseCase(store, config),
        _Hub(),
        _USER,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]

    assert message.sent[0]["text"] == "ntf-cabinet-login.unavailable"
    assert message.sent[0]["important"]
    assert message.sent[0]["markup"] is None
    # the start link isn't spent by a misconfigured cabinet
    assert await store.peek(start) is not None


async def test_link_start_without_an_account_answers_in_the_telegram_language(
    redis: Redis, config: AppConfig, monkeypatch: Any
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    store = DeeplinkStore(redis)
    issue = IssueBotSignInLinkUseCase(store, config)

    hub = _Hub()
    message = _Message(
        f"/start webauth_{await store.create(InviteCodesDto(), link_user_id=1)}",
        language_code="ru-RU",
    )
    await on_start_webauth(
        message,
        issue,
        hub,
        None,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]
    assert hub.locales == ["ru"]
    button = message.sent[0]["markup"].inline_keyboard[0][0]
    assert button.url.startswith("https://cabinet.example.com/link/bot#token=")

    # a locale the bot doesn't serve falls back to the root one
    fallback = _Hub()
    other = _Message(
        f"/start webauth_{await store.create(InviteCodesDto(), link_user_id=1)}", language_code="de"
    )
    await on_start_webauth(
        other,
        issue,
        fallback,
        None,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]
    assert fallback.locales == ["en"]


async def test_link_start_sends_the_linking_wording(
    redis: Redis, config: AppConfig, monkeypatch: Any
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto(), link_user_id=42)
    message = _Message(f"/start webauth_{start}")

    await on_start_webauth(
        message,
        IssueBotSignInLinkUseCase(store, config),
        _Hub(),
        _USER,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]

    assert message.sent[0]["text"] == "ntf-cabinet-link.link"
    button = message.sent[0]["markup"].inline_keyboard[0][0]
    assert button.text == "btn-cabinet-link.open-icon btn-cabinet-link.open"
    assert button.url.startswith("https://cabinet.example.com/link/bot#token=")


@pytest.mark.parametrize(("user", "key"), [(None, "confirm"), (_USER, "confirm-merge")])
async def test_confirm_link_start_asks_in_the_bot(
    redis: Redis, config: AppConfig, monkeypatch: Any, user: Any, key: str
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto(), link_user_id=42, confirm_in_bot=True)
    message = _Message(f"/start webauth_{start}")
    describe = _Describe(
        TelegramLinkRequestDto(user_id=42, account="m***@gmail.com", is_staff=False)
    )

    await on_start_webauth(
        message,
        IssueBotSignInLinkUseCase(store, config),
        _Hub(),
        user,
        config=config,
        describe_link=describe,
        describe_signin=_NO_SIGNIN,
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]

    text = message.sent[0]["text"]
    assert text.startswith("<b>ntf-cabinet-link.confirm-title</b>")
    assert f"ntf-cabinet-link.{key}" in text
    assert "<b>ntf-cabinet-link.account</b>: m***@gmail.com" in text
    confirm, decline = message.sent[0]["markup"].inline_keyboard[0]
    assert confirm.callback_data == f"{TELEGRAM_LINK_CONFIRM_PREFIX}{start}"
    assert decline.callback_data == f"{TELEGRAM_LINK_DECLINE_PREFIX}{start}"
    assert len(confirm.callback_data.encode()) <= 64
    # nothing is spent until the Telegram account answers
    assert await store.peek(start) is not None


@pytest.mark.parametrize("user", [None, _USER])
async def test_staff_link_start_needs_no_cabinet_and_promises_no_merge(
    redis: Redis, config: AppConfig, monkeypatch: Any, user: Any
) -> None:
    answer = _Answer()
    monkeypatch.setattr(config.cabinet, "domain", None)
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto(), link_user_id=42, confirm_in_bot=True)
    message = _Message(f"/start webauth_{start}")

    await on_start_webauth(
        message,
        IssueBotSignInLinkUseCase(store, config),
        _Hub(),
        user,
        config=config,
        describe_link=_Describe(TelegramLinkRequestDto(user_id=42, account="boss", is_staff=True)),
        describe_signin=_NO_SIGNIN,
        answer_link=answer,
    )  # type: ignore[arg-type]

    if user is None:
        assert "ntf-cabinet-link.confirm-staff" in message.sent[0]["text"]
    else:
        # the Telegram has an account of its own: refused at once, never merged
        assert message.sent[0]["text"] == "ntf-cabinet-link.staff-taken"
        assert message.sent[0]["important"]
        assert answer.calls == [(start, None, True)]


class _Callback:
    def __init__(self, data: str) -> None:
        self.data = data
        self.from_user = SimpleNamespace(id=9, full_name="Ann", username="ann", language_code="en")
        self.message = _EditableMessage()
        self.answered = False

    async def answer(self) -> None:
        self.answered = True


class _EditableMessage:
    def __init__(self) -> None:
        self.edits: list[str] = []


@pytest.mark.parametrize(
    ("prefix", "key"),
    [(TELEGRAM_LINK_CONFIRM_PREFIX, "confirmed"), (TELEGRAM_LINK_DECLINE_PREFIX, "declined")],
)
async def test_link_answer_records_and_strips_the_buttons(
    redis: Redis, monkeypatch: Any, prefix: str, key: str
) -> None:
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto(), link_user_id=42, confirm_in_bot=True)
    callback = _Callback(f"{prefix}{start}")
    edits: list[str] = []

    async def _edit(self: Any, text: str, parse_mode: Optional[str] = None) -> None:
        edits.append(text)

    monkeypatch.setattr(handlers, "Message", _EditableMessage)
    monkeypatch.setattr(_EditableMessage, "edit_text", _edit, raising=False)

    await on_link_answer(callback, AnswerTelegramLinkUseCase(store), _Hub(), None)  # type: ignore[arg-type]

    title = "confirmed-title" if key == "confirmed" else "declined"
    assert edits[0].startswith(f"<b>ntf-cabinet-link.{title}</b>")
    assert callback.answered
    answer = await store.peek_answer(start)
    assert answer is not None and answer.link_user_id == 42
    assert (answer.profile is not None) is (key == "confirmed")
    if answer.profile is not None:
        assert answer.profile.telegram_id == 9

    # a second tap finds nothing to answer
    again = _Callback(f"{prefix}{start}")
    await on_link_answer(again, AnswerTelegramLinkUseCase(store), _Hub(), None)  # type: ignore[arg-type]
    assert edits[-1] == "ntf-cabinet-link.expired"


async def test_confirm_signin_start_asks_in_the_bot(
    redis: Redis, config: AppConfig, monkeypatch: Any
) -> None:
    monkeypatch.setattr(config.cabinet, "domain", "cabinet.example.com")
    store = DeeplinkStore(redis)
    start = await store.create(
        InviteCodesDto(),
        confirm_in_bot=True,
        requester_ip="203.0.113.5",
        requester_device="Safari, iOS",
    )
    message = _Message(f"/start webauth_{start}")

    await on_start_webauth(
        message,
        IssueBotSignInLinkUseCase(store, config),
        _Hub(),
        _USER,
        config=config,
        describe_link=_NO_REQUEST,
        describe_signin=DescribeBotSignInUseCase(store),
        answer_link=_NO_ANSWER,
    )  # type: ignore[arg-type]

    text = message.sent[0]["text"]
    assert text.startswith("<b>ntf-cabinet-login.confirm-title</b>")
    assert "<b>ntf-cabinet-login.device</b>: Safari, iOS" in text
    assert "<code>203.0.113.5</code>" in text
    confirm, decline = message.sent[0]["markup"].inline_keyboard[0]
    assert confirm.callback_data == f"{TELEGRAM_SIGNIN_CONFIRM_PREFIX}{start}"
    assert decline.callback_data == f"{TELEGRAM_SIGNIN_DECLINE_PREFIX}{start}"
    assert len(confirm.callback_data.encode()) <= 64
    # no URL anywhere, and nothing spent until the Telegram account answers
    assert await store.peek(start) is not None


@pytest.mark.parametrize(
    ("prefix", "key"),
    [(TELEGRAM_SIGNIN_CONFIRM_PREFIX, "confirmed"), (TELEGRAM_SIGNIN_DECLINE_PREFIX, "declined")],
)
async def test_signin_answer_records_and_strips_the_buttons(
    redis: Redis, monkeypatch: Any, prefix: str, key: str
) -> None:
    store = DeeplinkStore(redis)
    start = await store.create(InviteCodesDto(referral_code="abc"), confirm_in_bot=True)
    callback = _Callback(f"{prefix}{start}")
    edits: list[str] = []

    async def _edit(self: Any, text: str, parse_mode: Optional[str] = None) -> None:
        edits.append(text)

    monkeypatch.setattr(handlers, "Message", _EditableMessage)
    monkeypatch.setattr(_EditableMessage, "edit_text", _edit, raising=False)

    await on_signin_answer(callback, AnswerBotSignInUseCase(store), _Hub(), None)  # type: ignore[arg-type]

    title = "confirmed-title" if key == "confirmed" else "declined"
    assert edits[0].startswith(f"<b>ntf-cabinet-login.{title}</b>")
    answer = await store.peek_answer(start)
    assert answer is not None and answer.link_user_id is None
    assert answer.codes.referral_code == "abc"
    assert (answer.profile is not None) is (key == "confirmed")

    again = _Callback(f"{prefix}{start}")
    await on_signin_answer(again, AnswerBotSignInUseCase(store), _Hub(), None)  # type: ignore[arg-type]
    assert edits[-1] == "ntf-cabinet-login.expired"
