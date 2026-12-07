"""A host can set a floor on how often a search reaches eBay (AIMM_EBAY_MIN_SEARCH_INTERVAL)."""

from pathlib import Path

import pytest
from test_marketplace import ITEM, FakeEngine, _isolated, _marketplace  # noqa: F401

VARIABLE = "AIMM_EBAY_MIN_SEARCH_INTERVAL"


def _searching(tmp_path: Path) -> tuple:
    marketplace, item = _marketplace(tmp_path)
    engine = marketplace.engine = FakeEngine([ITEM])
    [page] = marketplace.search_pages(item)
    return marketplace, engine, page


def test_every_search_reaches_ebay_without_a_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(VARIABLE, raising=False)
    marketplace, engine, page = _searching(tmp_path)
    marketplace.read_search_page(page)
    marketplace.read_search_page(page)
    assert len(engine.searches) == 2


def test_a_search_within_the_floor_gets_the_last_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "10m")
    marketplace, engine, page = _searching(tmp_path)
    first = marketplace.read_search_page(page)
    clock = marketplace.store.store.clock
    clock.advance(9 * 60)
    assert marketplace.read_search_page(page) == first
    assert len(engine.searches) == 1
    clock.advance(2 * 60)
    marketplace.read_search_page(page)
    assert len(engine.searches) == 2


def test_a_failed_search_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "600")
    marketplace, engine, page = _searching(tmp_path)

    def fail(search: object) -> list:
        engine.searches.append(search)
        raise OSError("no network")

    engine.search = fail
    with pytest.raises(OSError):
        marketplace.read_search_page(page)
    assert marketplace.read_search_page(page) == []
    assert len(engine.searches) == 1


def test_a_floor_that_is_not_a_time_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, "often")
    marketplace, engine, page = _searching(tmp_path)
    with pytest.raises(ValueError, match=VARIABLE):
        marketplace.read_search_page(page)
    assert engine.searches == []
