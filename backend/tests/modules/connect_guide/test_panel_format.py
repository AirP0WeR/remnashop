import copy
import re
from typing import Any

import pytest

from app.core.enums import Locale
from app.modules.connect_guide.catalog import ConnectCatalog
from app.modules.connect_guide.defaults import DEFAULT_CATALOG
from app.modules.connect_guide.dto import ImportSkipReason, PanelBrandingDto, SkippedItemDto
from app.modules.connect_guide.panel_format import (
    PLATFORM_NAMES,
    from_panel_config,
    platforms_hash,
    to_panel_config,
)


def _panel_config() -> dict[str, Any]:
    return {
        "version": "1",
        "locales": ["en", "ru", "fa"],
        "svgLibrary": {"Foo": "<svg/>"},
        "brandingSettings": {"title": "T", "logoUrl": "", "supportUrl": ""},
        "baseTranslations": {"installApp": {"en": "a", "ru": "b", "fa": "c"}},
        "platforms": {
            "ios": {
                "displayName": {"en": "iPhone", "ru": "Айфон", "fa": "آیفون"},
                "svgIconKey": "Foo",
                "apps": [],
            },
            "windows": {
                "displayName": {"en": "W", "ru": "W", "fa": "W"},
                "svgIconKey": "Foo",
                "apps": [],
            },
        },
    }


def _catalog(platform: str = "ios", step: Any = None, buttons: Any = None) -> ConnectCatalog:
    step = step or {"title": {"en": "Step"}, "icon": "info", "buttons": buttons or []}
    return ConnectCatalog.model_validate(
        {"platforms": [{"id": platform, "apps": [{"id": "happ", "name": "Happ", "steps": [step]}]}]}
    )


def _first_block(config: dict[str, Any], key: str = "ios") -> dict[str, Any]:
    return config["platforms"][key]["apps"][0]["blocks"][0]


def test_push_fills_every_panel_locale() -> None:
    both = to_panel_config(
        _panel_config(), _catalog(step={"title": {"ru": "Шаг", "en": "Step"}, "icon": "info"})
    )
    assert _first_block(both)["title"] == {"en": "Step", "ru": "Шаг", "fa": "Step"}
    only_ru = to_panel_config(
        _panel_config(), _catalog(step={"title": {"ru": "Шаг"}, "icon": "info"})
    )
    assert _first_block(only_ru)["title"] == {"en": "Шаг", "ru": "Шаг", "fa": "Шаг"}


def test_push_keeps_foreign_parts() -> None:
    config = _panel_config()
    before = copy.deepcopy(config)
    result = to_panel_config(config, _catalog())
    assert config == before
    assert result["svgLibrary"]["Foo"] == "<svg/>"
    assert result["platforms"]["ios"]["displayName"] == before["platforms"]["ios"]["displayName"]
    assert result["brandingSettings"] == before["brandingSettings"]
    assert result["baseTranslations"] == before["baseTranslations"]
    tv = to_panel_config(config, _catalog("androidtv"))["platforms"]["androidTV"]
    assert tv["displayName"]["en"] == PLATFORM_NAMES["androidtv"][Locale.EN]
    assert tv["displayName"]["fa"] == PLATFORM_NAMES["androidtv"][Locale.EN]


def test_push_replaces_platforms() -> None:
    assert "windows" not in to_panel_config(_panel_config(), _catalog())["platforms"]


def test_push_svg_keys_resolve() -> None:
    result = to_panel_config(_panel_config(), DEFAULT_CATALOG)
    keys = set()
    for platform in result["platforms"].values():
        keys.add(platform["svgIconKey"])
        for app in platform["apps"]:
            for block in app["blocks"]:
                keys.add(block["svgIconKey"])
                keys.update(button["svgIconKey"] for button in block["buttons"])
    assert keys <= set(result["svgLibrary"])
    ours = [key for key in result["svgLibrary"] if key != "Foo"]
    assert ours and all(re.fullmatch(r"remnashop[A-Za-z]+", key) for key in ours)


def test_push_buttons() -> None:
    buttons = [
        {"kind": "external", "label": {"en": "Get"}, "url": "https://example.com/x"},
        {
            "kind": "deep_link",
            "label": {"en": "Add"},
            "template": "happ://add/{{SUBSCRIPTION_LINK}}",
        },
        {"kind": "copy_link", "label": {"en": "Copy"}},
    ]
    block = _first_block(to_panel_config(_panel_config(), _catalog(buttons=buttons)))
    got = [(b["type"], b["link"]) for b in block["buttons"]]
    assert got == [
        ("external", "https://example.com/x"),
        ("subscriptionLink", "happ://add/{{SUBSCRIPTION_LINK}}"),
        ("copyButton", "{{SUBSCRIPTION_LINK}}"),
    ]
    assert block["description"] == block["title"]


def test_roundtrip_hash_is_stable() -> None:
    pushed = to_panel_config(_panel_config(), DEFAULT_CATALOG)
    imported = from_panel_config(pushed)
    assert imported.skipped == []
    again = to_panel_config(pushed, imported.catalog)
    assert platforms_hash(again) == platforms_hash(pushed)


def _imported(button: dict[str, Any]) -> Any:
    config = to_panel_config(_panel_config(), _catalog())
    config["platforms"]["ios"]["apps"][0]["blocks"][0]["buttons"] = [button]
    return from_panel_config(config)


def _btn(type_: str, link: str) -> dict[str, Any]:
    return {
        "type": type_,
        "link": link,
        "text": {"en": "B", "ru": "B", "fa": "B"},
        "svgIconKey": "Foo",
    }


@pytest.mark.parametrize(
    ("button", "reason"),
    [
        (_btn("external", "http://example.com"), ImportSkipReason.NOT_HTTPS),
        (
            _btn("subscriptionLink", "happ://{{HAPP_CRYPT4_LINK}}"),
            ImportSkipReason.UNSUPPORTED_TEMPLATE,
        ),
        (
            _btn("subscriptionLink", "javascript:{{SUBSCRIPTION_LINK}}"),
            ImportSkipReason.FORBIDDEN_SCHEME,
        ),
        (_btn("copyButton", "{{USERNAME}}"), ImportSkipReason.UNSUPPORTED_TEMPLATE),
    ],
)
def test_import_skips_buttons(button: dict[str, Any], reason: ImportSkipReason) -> None:
    result = _imported(button)
    assert result.skipped == [
        SkippedItemDto(platform="ios", app="Happ", step=1, button=1, reason=reason)
    ]
    assert result.catalog.platforms[0].apps[0].steps[0].buttons == []


def test_import_over_limit_buttons() -> None:
    config = to_panel_config(_panel_config(), _catalog())
    config["platforms"]["ios"]["apps"][0]["blocks"][0]["buttons"] = [
        _btn("external", f"https://e.com/{i}") for i in range(9)
    ]
    result = from_panel_config(config)
    assert len(result.catalog.platforms[0].apps[0].steps[0].buttons) == 8
    assert result.skipped == [
        SkippedItemDto(
            platform="ios", app="Happ", step=1, button=9, reason=ImportSkipReason.OVER_LIMIT
        )
    ]


def test_import_empty_text_and_empty_app() -> None:
    config = to_panel_config(_panel_config(), _catalog())
    config["platforms"]["ios"]["apps"][0]["blocks"][0]["title"] = {"xx": "t"}
    result = from_panel_config(config)
    assert result.skipped == [
        SkippedItemDto(platform="ios", app="Happ", step=1, reason=ImportSkipReason.EMPTY_TEXT),
        SkippedItemDto(platform="ios", app="Happ", reason=ImportSkipReason.EMPTY_APP),
    ]
    assert result.catalog.platforms == []


def test_import_dedupes_app_ids() -> None:
    config = to_panel_config(_panel_config(), _catalog())
    app = config["platforms"]["ios"]["apps"][0]
    app["featured"] = True
    config["platforms"]["ios"]["apps"] = [app, copy.deepcopy(app)]
    apps = from_panel_config(config).catalog.platforms[0].apps
    assert [a.id for a in apps] == ["happ", "happ-2"]
    assert [a.featured for a in apps] == [True, False]


def test_roundtrip_covers_every_icon_kind_and_ru_only_text() -> None:
    icons = [
        "download",
        "plus",
        "power",
        "settings",
        "check",
        "link",
        "qr",
        "info",
        "shield",
        "globe",
    ]
    steps: list[dict[str, Any]] = [
        {"title": {"ru": f"Шаг {icon}"}, "icon": icon} for icon in icons[:-1]
    ]
    steps.append(
        {
            "title": {"ru": "Последний"},
            "body": {"ru": "Описание"},
            "icon": icons[-1],
            "buttons": [
                {"kind": "external", "label": {"ru": "Скачать"}, "url": "https://example.com/x"},
                {
                    "kind": "deep_link",
                    "label": {"ru": "Добавить"},
                    "template": "happ://add/{{SUBSCRIPTION_LINK}}",
                },
                {"kind": "copy_link", "label": {"ru": "Копировать"}},
            ],
        }
    )
    catalog = ConnectCatalog.model_validate(
        {"platforms": [{"id": "ios", "apps": [{"id": "happ", "name": "Happ", "steps": steps}]}]}
    )
    pushed = to_panel_config(_panel_config(), catalog)
    imported = from_panel_config(pushed)
    assert imported.skipped == []
    assert [s.icon for s in imported.catalog.platforms[0].apps[0].steps] == icons
    assert platforms_hash(to_panel_config(pushed, imported.catalog)) == platforms_hash(pushed)


def _texts(platforms: dict[str, Any]) -> list[dict[str, str]]:
    found = []
    for platform in platforms.values():
        found.append(platform["displayName"])
        for app in platform["apps"]:
            for block in app["blocks"]:
                found += [block["title"], block["description"]]
                found += [button["text"] for button in block["buttons"]]
    return found


@pytest.mark.parametrize("catalog_name", ["default", "ru_only"])
def test_push_every_text_has_every_locale(catalog_name: str) -> None:
    catalog = (
        DEFAULT_CATALOG
        if catalog_name == "default"
        else _catalog(
            step={
                "title": {"ru": "Шаг"},
                "icon": "info",
                "buttons": [{"kind": "copy_link", "label": {"ru": "Копия"}}],
            }
        )
    )
    config = _panel_config()
    # one existing platform keeps its own displayName, the others get ours
    config["platforms"]["android"] = {
        "displayName": {"en": "A", "ru": "A", "fa": "A"},
        "svgIconKey": "Foo",
        "apps": [],
    }
    texts = _texts(to_panel_config(config, catalog)["platforms"])
    assert texts
    for text in texts:
        for code in ("en", "ru", "fa"):
            assert text[code]


def test_import_skip_reason_by_cause() -> None:
    long_tail = "a" * 2001
    cases = [
        (_btn("external", "https:///nohost"), ImportSkipReason.NOT_HTTPS),
        (_btn("external", f"https://e.com/{long_tail}"), ImportSkipReason.OVER_LIMIT),
        (
            _btn("subscriptionLink", f"happ://{long_tail}{{{{SUBSCRIPTION_LINK}}}}"),
            ImportSkipReason.OVER_LIMIT,
        ),
        (
            _btn("subscriptionLink", "no-scheme {{SUBSCRIPTION_LINK}}"),
            ImportSkipReason.FORBIDDEN_SCHEME,
        ),
        (_btn("subscriptionLink", "data:{{SUBSCRIPTION_LINK}}"), ImportSkipReason.FORBIDDEN_SCHEME),
    ]
    for button, reason in cases:
        assert [s.reason for s in _imported(button).skipped] == [reason]


def test_branding_fills_what_the_shop_has_and_keeps_the_rest() -> None:
    config = _panel_config()
    config["brandingSettings"] = {
        "title": "Panel",
        "logoUrl": "https://panel/logo.svg",
        "supportUrl": "https://panel/help",
    }
    branding = PanelBrandingDto(title="My VPN", support_url="https://t.me/my_support")
    result = to_panel_config(config, _catalog(), branding)
    assert result["brandingSettings"] == {
        "title": "My VPN",
        "logoUrl": "https://panel/logo.svg",
        "supportUrl": "https://t.me/my_support",
    }
    assert to_panel_config(config, _catalog())["brandingSettings"] == config["brandingSettings"]
