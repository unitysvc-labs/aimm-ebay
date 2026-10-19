"""EbayMarketplace: config, searches, listings, sellers and status, with a fake engine."""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import cast

import pytest
from ai_marketplace_monitor.config import Config
from ai_marketplace_monitor.evaluations import EvaluationRecord
from ai_marketplace_monitor.marketplaces import marketplace_class
from ai_marketplace_monitor.marketplaces.base import Quota
from ai_marketplace_monitor.testing import FakeClock, MemoryStore, install_demo_providers

from aimm_ebay import EbayEngine, EbayItem, EbayMarketplace, EbaySearch, EbaySeller
from aimm_ebay.config import EbayMarketplaceConfig
from aimm_ebay.marketplace import MAX_AGE, EbaySearchPage

# a user who receives the demo channel: every config needs a user
USER = '[notification.phone]\ntype = "demo"\ndemo_token = "t"\n[user]\ndemo_chat = "x"\n'


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("EBAY_APP_ID", raising=False)
    monkeypatch.delenv("EBAY_CERT_ID", raising=False)
    install_demo_providers(monkeypatch)


def _config(tmp_path: Path, market: str = "", item: str = "") -> Config:
    path = tmp_path / "config.toml"
    path.write_text(
        textwrap.dedent(
            '[marketplace.ebay]\napp_id = "a"\ncert_id = "b"\nsearch_city = "77002"\n'
            + market
            + (item or '[item.ipad]\nsearch_phrases = "ipad air"\n')
            + USER
        ),
        encoding="utf-8",
    )
    return Config([path])


class FakeEngine(EbayEngine):
    def __init__(self, items: list[EbayItem], detail: EbayItem | None = None) -> None:
        self.items = items
        self.detail = detail
        self.searches: list[EbaySearch] = []

    def search(self, search: EbaySearch) -> list[EbayItem]:
        self.searches.append(search)
        return self.items

    def item(self, item_id: str) -> EbayItem | None:
        return self.detail


ITEM = EbayItem(
    id="123456789012",
    title="iPad Air",
    url="https://www.ebay.com/itm/123456789012",
    price=250.0,
    currency="USD",
    location="Houston, TX, US",
    seller=EbaySeller("gadgets4u", 1520, 99.4, "BUSINESS"),
    buying_options=["auction"],
    bid_count=3,
    delivery="all",
    description="Works great.",
)


def _marketplace(tmp_path: Path, market: str = "", item: str = "") -> tuple:
    config = _config(tmp_path, market, item)
    marketplace = EbayMarketplace("ebay")
    marketplace.configure(cast(EbayMarketplaceConfig, config.marketplace["ebay"]))
    # the engine gives each instance the shared area of its store
    store = MemoryStore()
    store.clock = FakeClock()
    marketplace.store = store.shared
    return marketplace, config.item_targets["ipad"]["ebay"]


def test_an_ebay_section_needs_keys(tmp_path: Path) -> None:
    config = _config(tmp_path)
    assert marketplace_class(config.marketplace["ebay"]) is EbayMarketplace
    path = tmp_path / "nokeys.toml"
    path.write_text(
        '[marketplace.ebay]\nsearch_city = "77002"\n[item.x]\nsearch_phrases = "x"\n' + USER,
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="EBAY_APP_ID and EBAY_CERT_ID"):
        Config([path])


def test_keys_can_come_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EBAY_APP_ID", "env-app")
    monkeypatch.setenv("EBAY_CERT_ID", "env-cert")
    path = tmp_path / "env.toml"
    path.write_text(
        '[marketplace.ebay]\nsearch_city = "77002"\n[item.x]\nsearch_phrases = "x"\n' + USER,
        encoding="utf-8",
    )
    assert cast(EbayMarketplaceConfig, Config([path]).marketplace["ebay"]).app_id == "env-app"


@pytest.mark.parametrize(
    ("option", "match"),
    [
        ('search_city = "houston"', "not a postal code"),
        ('buying_options = "raffle"', "buying_options"),
        ('marketplace_id = "EBAY_XX"', "marketplace_id"),
        ('condition = ["broken"]', "condition must be one or more"),
        ('date_listed = "last year"', "date_listed must be one of"),
        ('delivery_method = "drone"', "delivery_method must be one of"),
        ('sort_by = "random"', "sort_by must be one of"),
    ],
)
def test_bad_options_are_reported(tmp_path: Path, option: str, match: str) -> None:
    path = tmp_path / "bad.toml"
    path.write_text(
        f'[marketplace.ebay]\napp_id = "a"\ncert_id = "b"\n{option}\n'
        '[item.x]\nsearch_phrases = "x"\n' + USER,
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=match):
        Config([path])


def test_search_pages_turn_options_into_engine_requests(tmp_path: Path) -> None:
    marketplace, item = _marketplace(
        tmp_path,
        market='radius = 30\ndelivery_method = "local_pick_up"\nbuying_options = ["auction"]\n',
        item='[item.ipad]\nsearch_phrases = ["ipad air", "ipad pro"]\n'
        'min_price = 100\nmax_price = "300 USD"\ncondition = ["used_good"]\n',
    )
    pages = marketplace.search_pages(item)
    assert [(p.city, p.phrase, p.radius) for p in pages] == [
        ("77002", "ipad air", 30),
        ("77002", "ipad pro", 30),
    ]
    request = pages[0].request
    assert request.local_pickup and request.postal_code == "77002"
    assert (request.min_price, request.max_price, request.currency) == (100, 300, "USD")
    assert request.conditions == ["used_good"] and request.buying_options == ["auction"]
    assert request.sort == "new"
    assert pages[0].url.startswith("https://www.ebay.com/sch/i.html?_nkw=ipad+air")
    assert "LH_LPickup=1" in pages[0].url


def test_read_search_page_makes_listings_with_the_seller(tmp_path: Path) -> None:
    marketplace, item = _marketplace(tmp_path)
    marketplace.engine = FakeEngine([ITEM])
    [listing] = marketplace.read_search_page(marketplace.search_pages(item)[0])
    assert listing.marketplace == "ebay" and listing.id == "123456789012"
    assert listing.price == "$250"
    assert listing.seller == "gadgets4u" and listing.seller_id == "ebay:gadgets4u"
    seller = listing.seller_info["seller"]
    assert seller["rating"] == pytest.approx(4.97) and seller["rating_count"] == 1520
    assert seller["badges"] == ["99.4% positive feedback", "business seller"]
    assert seller["profile_checked"]
    assert listing.description.startswith("Auction with 3 bids")


def test_listing_details_are_read_once_and_cached(tmp_path: Path) -> None:
    marketplace, item = _marketplace(tmp_path)
    engine = FakeEngine([], detail=ITEM)
    marketplace.engine = engine
    details, cached = marketplace.get_listing_details(ITEM.url, item, price="$250")
    assert not cached and details.seller_parsed
    engine.detail = None
    details, cached = marketplace.get_listing_details(ITEM.url, item, price="$250")
    assert cached and details.title == "iPad Air"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("123456789012", "123456789012"),
        ("https://www.ebay.com/itm/123456789012?hash=x", "123456789012"),
        ("https://www.ebay.co.uk/itm/ipad-air/123456789012", "123456789012"),
        ("ebay.com/itm/123456789012", "123456789012"),
        ("https://www.facebook.com/marketplace/item/123456789012/", ""),
        ("https://www.ebay.com/usr/someone", ""),
    ],
)
def test_listing_ids(text: str, expected: str) -> None:
    assert EbayMarketplace.listing_id(text) == expected


def test_seller_urls() -> None:
    assert EbayMarketplace.seller_url("ebay:gadgets4u") == "https://www.ebay.com/usr/gadgets4u"
    assert EbayMarketplace.seller_id_from_url("https://www.ebay.com/usr/gadgets4u?x=1") == (
        "ebay:gadgets4u"
    )


def test_check_status_sets_what_it_finds_on_the_records(tmp_path: Path) -> None:
    marketplace, _ = _marketplace(tmp_path)
    record = EvaluationRecord(
        time=0.0,
        item="ipad",
        marketplace="ebay",
        id="123456789012",
        url=ITEM.url,
        title="iPad",
        price="$250",
        location="",
        seller="",
        condition="",
        stage="notified",
        rating=5,
        ai_comment="",
        reason="",
    )
    marketplace.engine = FakeEngine([], detail=None)
    assert marketplace.check_status([record]) == 1
    assert record.state == "sold" and record.checked == marketplace.store.now()
    available = EbayItem(**{**ITEM.__dict__, "available": True, "price": 199.0})
    marketplace.engine = FakeEngine([], detail=available)
    assert marketplace.check_status([record]) == 1
    assert (record.state, record.price) == ("available", "$199")


def test_rules_for_ebays_data(tmp_path: Path) -> None:
    marketplace, _ = _marketplace(tmp_path)
    # every section of one application shares eBay's 5,000 calls a day
    assert marketplace.quota() == Quota(5000, 86400, key="ebay:a")
    policy = EbayMarketplace.data_policy()
    assert policy.max_age == MAX_AGE == 6 * 3600 and policy.delete_when_gone
    assert policy.retention is not None
    assert EbayMarketplace.display_separately
    assert not EbayMarketplace.requires_location


def test_without_a_postal_code_ebay_searches_the_whole_country(tmp_path: Path) -> None:
    path = tmp_path / "nationwide.toml"
    path.write_text(
        '[marketplace.ebay]\napp_id = "a"\ncert_id = "b"\n'
        '[item.ipad]\nsearch_phrases = "ipad air"\n' + USER,
        encoding="utf-8",
    )
    config = Config([path])
    marketplace = EbayMarketplace("ebay")
    marketplace.configure(cast(EbayMarketplaceConfig, config.marketplace["ebay"]))
    [page] = marketplace.search_pages(config.item_targets["ipad"]["ebay"])
    assert isinstance(page, EbaySearchPage)
    assert page.city == "" and page.city_name == "nationwide"
    assert page.request.postal_code is None and not page.request.local_pickup


def test_different_requests_never_share_a_url(tmp_path: Path) -> None:
    marketplace, item = _marketplace(tmp_path)
    [plain] = marketplace.search_pages(item)
    item.condition = ["new"]
    [new] = marketplace.search_pages(item)
    # the website's URL says nothing of conditions: the fragment tells them apart
    assert plain.url.split("#")[0] == new.url.split("#")[0]
    assert plain.url != new.url


def test_first_and_later_values_follow_the_search_count(tmp_path: Path) -> None:
    marketplace, item = _marketplace(
        tmp_path, item='[item.ipad]\nsearch_phrases = "ipad"\ndate_listed = [30, 1]\n'
    )
    item.searched_count = 1
    assert marketplace.search_pages(item)[0].request.listed_within_days == 30
    item.searched_count = 2
    assert marketplace.search_pages(item)[0].request.listed_within_days == 1


def test_cached_details_older_than_max_age_are_read_again(tmp_path: Path) -> None:
    marketplace, item = _marketplace(tmp_path)
    marketplace.engine = FakeEngine([], detail=ITEM)
    marketplace.get_listing_details(ITEM.url, item, price="$250")
    marketplace.store.store.clock.advance(MAX_AGE + 1)
    marketplace.engine = FakeEngine([], detail=EbayItem(**{**ITEM.__dict__, "title": "New"}))
    details, cached = marketplace.get_listing_details(ITEM.url, item)
    assert not cached and details.title == "New"


def test_ebay_search_filters_are_checked_and_normalized() -> None:
    from aimm_ebay.config import EbayItemConfig

    item = EbayItemConfig(
        name="x",
        search_phrases=["x"],
        condition="new",  # type: ignore[arg-type]
        date_listed="Last 7 days",  # type: ignore[arg-type]
        delivery_method="shipping",  # type: ignore[arg-type]
        sort_by="price_ascend",
    )
    assert item.condition == ["new"]
    assert item.date_listed == [7]
    assert item.delivery_method == ["shipping"]
    assert item.sort_by == "price_ascend"
