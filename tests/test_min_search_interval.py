"""A host can set the shortest interval of scheduled eBay searches (AIMM_EBAY_MIN_SEARCH_INTERVAL)."""

from pathlib import Path

import pytest
from aimm_core.config import Config
from test_marketplace import USER, _isolated  # noqa: F401

VARIABLE = "AIMM_EBAY_MIN_SEARCH_INTERVAL"


def load(tmp_path: Path, market: str = "", item: str = ""):
    path = tmp_path / "config.toml"
    path.write_text(
        f'[marketplace.ebay]\napp_id = "a"\ncert_id = "b"\n{market}\n[item.bike]\nsearch_phrases = "bike"\n{item}\n{USER}',
        encoding="utf-8",
    )
    return Config([path])


@pytest.mark.parametrize("value", [None, "", "0"])
def test_there_is_no_minimum_unless_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(VARIABLE, raising=False)
    else:
        monkeypatch.setenv(VARIABLE, value)
    load(tmp_path, item='search_interval = "1m"')
    load(tmp_path, market='start_at = "*:*:00"')


@pytest.mark.parametrize("where", ["market", "item"])
def test_a_shorter_search_interval_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    monkeypatch.setenv(VARIABLE, "10m")
    with pytest.raises(
        ValueError, match=f"search_interval must be at least 10 minutes.*{VARIABLE}"
    ):
        load(tmp_path, **{where: 'search_interval = "5m"'})


def test_the_minimum_and_longer_are_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "10m")
    load(tmp_path, item='search_interval = "10m"')
    config = load(tmp_path, market='search_interval = "2h"')
    assert config.marketplace["ebay"].search_interval == 7200


@pytest.mark.parametrize(
    "start_at", ['"*:*:00"', '"*:*:30"', '["10:00", "10:05"]', '["23:58", "00:01"]']
)
def test_start_at_times_closer_than_the_minimum_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start_at: str
) -> None:
    monkeypatch.setenv(VARIABLE, "10m")
    with pytest.raises(ValueError, match=f"start_at.*at least 10 minutes apart.*{VARIABLE}"):
        load(tmp_path, item=f"start_at = {start_at}")


@pytest.mark.parametrize("start_at", ['"10:00"', '"*:00"', '["09:00", "18:30"]'])
def test_start_at_times_far_enough_apart_are_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start_at: str
) -> None:
    monkeypatch.setenv(VARIABLE, "10m")
    load(tmp_path, item=f"start_at = {start_at}")


def test_a_minimum_above_the_default_interval_becomes_the_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "2h")
    config = load(tmp_path)
    assert config.marketplace["ebay"].search_interval == 7200
    assert config.item["bike"].search_interval is None


def test_a_minimum_that_is_not_a_time_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "often")
    with pytest.raises(ValueError, match=VARIABLE):
        load(tmp_path)


@pytest.mark.parametrize(
    "values, message",
    [
        ({"search_interval": "5m"}, "search_interval must be at least 10 minutes"),
        ({"start_at": ["*:*:00"]}, "start_at times must be at least 10 minutes apart"),
    ],
)
def test_the_configure_chat_cannot_set_a_shorter_interval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, values: dict, message: str
) -> None:
    configure = pytest.importorskip("aimm_configure")
    monkeypatch.setenv(VARIABLE, "10m")
    text = f'[marketplace.ebay]\napp_id = "a"\ncert_id = "b"\n\n[item.bike]\nsearch_phrases = "bike"\n\n{USER}'
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    tools = configure.ConfigTools(path)
    result = tools.update_section("item.bike", values)
    assert message in str(result)
    assert VARIABLE in str(result)
    assert tools.unsaved() is None
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("kind", ["item", "marketplace"])
def test_the_configure_chat_is_told_the_minimum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    configure = pytest.importorskip("aimm_configure")
    path = tmp_path / "config.toml"
    path.write_text(f'[marketplace.ebay]\napp_id = "a"\ncert_id = "b"\n\n{USER}', encoding="utf-8")

    def help_texts() -> dict:
        fields = configure.ConfigTools(path).guide(kind)["options"]
        return {x["name"]: x.get("help", "") for x in fields}

    monkeypatch.delenv(VARIABLE, raising=False)
    assert VARIABLE not in str(help_texts())
    monkeypatch.setenv(VARIABLE, "10m")
    for option in ("search_interval", "start_at"):
        assert "eBay: at least 10 minutes" in help_texts()[option]
