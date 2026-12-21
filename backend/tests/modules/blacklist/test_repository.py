from sqlalchemy import text

from app.core.db.uow import UnitOfWork
from app.modules.blacklist.dto import AddBlacklistSourceDto, BlacklistKind, ParsedSourceList
from app.modules.blacklist.repository import BlacklistRepository
from tests.statements import record_statements


async def test_add_entry_normalises_and_dedupes(blacklist_repository: BlacklistRepository) -> None:
    assert await blacklist_repository.add_entry(BlacklistKind.TELEGRAM_ID, "0123")
    # already there
    assert not await blacklist_repository.add_entry(BlacklistKind.TELEGRAM_ID, "123")
    assert not await blacklist_repository.add_entry(BlacklistKind.TELEGRAM_ID, "garbage")  # invalid
    bl = await blacklist_repository.get_blacklist()
    assert bl.telegram_ids == [123]


async def test_is_blacklisted_checks_manual_and_enabled_sources(
    blacklist_repository: BlacklistRepository,
) -> None:
    await blacklist_repository.add_entry(BlacklistKind.EMAIL, "Bad@Example.com")
    src = await blacklist_repository.add_source(
        AddBlacklistSourceDto(url="https://x.example/l.txt")
    )
    await blacklist_repository.replace_source_lists(
        src.id, ParsedSourceList(telegram_ids=[999], emails=["src@example.org"]), error=None
    )

    assert await blacklist_repository.is_blacklisted_email("bad@example.com")
    assert await blacklist_repository.is_blacklisted_email("src+1@example.org")
    assert not await blacklist_repository.is_blacklisted_email("src@example.com")
    assert await blacklist_repository.is_blacklisted_telegram_id(999)
    assert not await blacklist_repository.is_blacklisted_telegram_id(111)

    await blacklist_repository.set_source_enabled(src.id, False)
    assert not await blacklist_repository.is_blacklisted_telegram_id(999)  # disabled source ignored
    assert not await blacklist_repository.is_blacklisted_email("src@example.org")


async def test_replace_source_lists_is_wholesale(blacklist_repository: BlacklistRepository) -> None:
    src = await blacklist_repository.add_source(
        AddBlacklistSourceDto(url="https://y.example/l.txt")
    )
    await blacklist_repository.replace_source_lists(
        src.id, ParsedSourceList(telegram_ids=[1, 2, 3], emails=["a@b.co"]), error=None
    )
    await blacklist_repository.replace_source_lists(
        src.id, ParsedSourceList(telegram_ids=[4], emails=[]), error=None
    )
    fetched = await blacklist_repository.find_source(src.id)
    assert fetched is not None and fetched.entries_count == 1
    assert not await blacklist_repository.is_blacklisted_telegram_id(1)
    assert await blacklist_repository.is_blacklisted_telegram_id(4)


async def test_all_blocked_identities_unions_manual_and_enabled(
    blacklist_repository: BlacklistRepository,
) -> None:
    await blacklist_repository.add_entry(BlacklistKind.TELEGRAM_ID, "10")
    await blacklist_repository.add_entry(BlacklistKind.EMAIL, "m@n.co")
    src = await blacklist_repository.add_source(
        AddBlacklistSourceDto(url="https://z.example/l.txt")
    )
    await blacklist_repository.replace_source_lists(
        src.id, ParsedSourceList(telegram_ids=[20], emails=["s@t.co"]), error=None
    )
    ids, emails = await blacklist_repository.all_blocked_identities()
    assert ids == {10, 20}
    assert emails == {"m@n.co", "s@t.co"}


async def test_alias_of_blocked_email_is_blacklisted(
    blacklist_repository: BlacklistRepository, uow: UnitOfWork
) -> None:
    async with uow:
        await blacklist_repository.add_entry(BlacklistKind.EMAIL, "Ivan.Petrov@gmail.com")
        assert await blacklist_repository.is_blacklisted_email("ivanpetrov+2@googlemail.com")
        assert not await blacklist_repository.is_blacklisted_email("other@gmail.com")


async def test_add_entries_appends_only_new_valid_values_in_order(
    blacklist_repository: BlacklistRepository,
) -> None:
    await blacklist_repository.add_entry(BlacklistKind.TELEGRAM_ID, "30")
    await blacklist_repository.add_entry(BlacklistKind.TELEGRAM_ID, "10")
    await blacklist_repository.add_entry(BlacklistKind.EMAIL, "z@example.com")

    assert await blacklist_repository.add_entries(
        {
            BlacklistKind.TELEGRAM_ID: ["25", "10", "020", "20", "garbage"],
            # an alias of a stored address is its own entry, as in add_entry
            BlacklistKind.EMAIL: ["I.Van+1@Gmail.com ", "Z@example.com", "i.van+1@gmail.com", "x"],
        }
    )

    blacklist = await blacklist_repository.get_blacklist()
    assert blacklist.telegram_ids == [30, 10, 25, 20]
    assert blacklist.emails == ["z@example.com", "i.van+1@gmail.com"]


async def test_remove_entries_keeps_the_rest_in_order(
    blacklist_repository: BlacklistRepository,
) -> None:
    await blacklist_repository.add_entries(
        {
            BlacklistKind.TELEGRAM_ID: ["5", "4", "3", "2", "1"],
            BlacklistKind.EMAIL: ["ivan@gmail.com", "i.van@gmail.com", "a@example.com"],
        }
    )

    assert await blacklist_repository.remove_entries(
        {
            BlacklistKind.TELEGRAM_ID: ["4", "04", "2", "99", "garbage"],
            BlacklistKind.EMAIL: [" I.Van@gmail.com", "i.van@gmail.com"],
        }
    )

    blacklist = await blacklist_repository.get_blacklist()
    assert blacklist.telegram_ids == [5, 3, 1]
    assert blacklist.emails == ["ivan@gmail.com", "a@example.com"]


async def test_entries_that_change_nothing_rewrite_nothing(
    blacklist_repository: BlacklistRepository,
) -> None:
    session = blacklist_repository.session
    stored = {BlacklistKind.TELEGRAM_ID: ["1"], BlacklistKind.EMAIL: ["a@example.com"]}
    absent = {BlacklistKind.TELEGRAM_ID: ["2"], BlacklistKind.EMAIL: ["b@example.com"]}
    await blacklist_repository.add_entries(stored)
    row_version = text("SELECT ctid::text FROM blacklist")
    before = await session.scalar(row_version)

    assert not await blacklist_repository.add_entries(stored)
    assert not await blacklist_repository.remove_entries(absent)
    assert await session.scalar(row_version) == before

    with record_statements(session) as statements:
        assert not await blacklist_repository.add_entries({BlacklistKind.TELEGRAM_ID: ["x"]})
        assert not await blacklist_repository.remove_entries({BlacklistKind.EMAIL: [" "]})
    assert statements == []
