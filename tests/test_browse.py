"""BrowseEngine: the token, the search query, and eBay's items in aimm's terms, without network."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from aimm_ebay import BrowseEngine, EbayAuthError, EbayRateLimitError, EbaySearch
from aimm_ebay.browse import html_text, search_params, to_item

SUMMARY: dict[str, Any] = {
    "itemId": "v1|123456789012|0",
    "legacyItemId": "123456789012",
    "title": "iPad Air 5th gen 64GB",
    "price": {"value": "250.00", "currency": "USD"},
    "condition": "Used",
    "image": {"imageUrl": "https://i.ebayimg.com/images/g/abc/s-l225.jpg"},
    "itemWebUrl": "https://www.ebay.com/itm/123456789012?hash=x",
    "itemLocation": {"city": "Houston", "stateOrProvince": "TX", "country": "US"},
    "seller": {
        "username": "gadgets4u",
        "feedbackScore": 1520,
        "feedbackPercentage": "99.4",
        "sellerAccountType": "INDIVIDUAL",
    },
    "buyingOptions": ["FIXED_PRICE", "BEST_OFFER"],
    "itemOriginDate": "2026-10-17T18:52:00.000Z",
    "pickupOptions": [{"pickupLocationType": "LOCAL_PICKUP"}],
    "shippingOptions": [{"shippingCostType": "FIXED"}],
    "shortDescription": "Works great.",
}


class FakeResponse:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    def __init__(self, *responses: FakeResponse) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def _next(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._next("POST", url, **kwargs)

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._next("GET", url, **kwargs)


TOKEN = FakeResponse(200, {"access_token": "tok", "expires_in": 7200})


def test_the_token_comes_from_the_client_credentials_grant_and_is_reused() -> None:
    session = FakeSession(
        TOKEN, FakeResponse(200, {"itemSummaries": [SUMMARY]}), FakeResponse(200, {})
    )
    engine = BrowseEngine("me-aimm-PRD-1", "secret", session=session)
    assert [i.id for i in engine.search(EbaySearch("ipad air"))] == ["123456789012"]
    engine.search(EbaySearch("ipad air"))
    token, search, _ = session.calls
    assert token["url"] == "https://api.ebay.com/identity/v1/oauth2/token"
    assert token["auth"] == ("me-aimm-PRD-1", "secret")
    assert token["data"]["grant_type"] == "client_credentials"
    assert search["url"] == "https://api.ebay.com/buy/browse/v1/item_summary/search"
    assert search["headers"]["Authorization"] == "Bearer tok"
    assert search["headers"]["X-EBAY-C-MARKETPLACE-ID"] == "EBAY_US"
    assert len(session.calls) == 3  # one token for both searches


def test_sandbox_keys_call_the_sandbox() -> None:
    session = FakeSession(TOKEN, FakeResponse(200, {}))
    BrowseEngine("me-aimm-SBX-1", "secret", session=session).search(EbaySearch("x"))
    assert session.calls[0]["url"].startswith("https://api.sandbox.ebay.com/")


def test_refused_keys_say_which_keys_to_check() -> None:
    session = FakeSession(FakeResponse(401, {"error": "invalid_client"}))
    with pytest.raises(EbayAuthError, match=r"invalid_client.*EBAY_APP_ID"):
        BrowseEngine("a", "b", session=session).search(EbaySearch("x"))


def test_an_expired_token_is_renewed_once() -> None:
    session = FakeSession(
        TOKEN,
        FakeResponse(401, {"errors": [{"message": "Invalid access token"}]}),
        TOKEN,
        FakeResponse(200, {"itemSummaries": []}),
    )
    assert BrowseEngine("a", "b", session=session).search(EbaySearch("x")) == []
    assert [c["method"] for c in session.calls] == ["POST", "GET", "POST", "GET"]


def test_the_call_limit_is_reported() -> None:
    session = FakeSession(TOKEN, FakeResponse(429, {"errors": [{"message": "limit"}]}))
    with pytest.raises(EbayRateLimitError, match="5,000"):
        BrowseEngine("a", "b", session=session).search(EbaySearch("x"))


def test_a_listing_with_variations_is_read_as_an_item_group() -> None:
    group = {
        "items": [{**SUMMARY, "itemId": "v1|123456789012|555", "legacyItemId": None}],
        "commonDescriptions": [{"description": "<p>Shared <b>text</b></p>"}],
    }
    session = FakeSession(
        TOKEN,
        FakeResponse(400, {"errors": [{"errorId": 11006, "message": "item group"}]}),
        FakeResponse(200, group),
    )
    item = BrowseEngine("a", "b", session=session).item("123456789012")
    assert item is not None and item.id == "123456789012"
    assert item.description.startswith("Shared text")
    assert session.calls[2]["params"] == {"item_group_id": "123456789012"}


def test_a_listing_eBay_no_longer_has_is_none() -> None:
    session = FakeSession(TOKEN, FakeResponse(404, {}))
    assert BrowseEngine("a", "b", session=session).item("123456789012") is None


def test_the_search_query_carries_aimms_options() -> None:
    now = datetime(2026, 10, 18, tzinfo=timezone.utc)
    params = search_params(
        EbaySearch(
            "ipad air",
            postal_code="77002",
            local_pickup=True,
            radius=30,
            min_price=100,
            max_price=300,
            conditions=["new"],
            buying_options=["fixed_price", "auction"],
            listed_within_days=7,
            sort="distance_ascend",
        ),
        now=now,
    )
    filters = params["filter"].split(",")
    assert params["q"] == "ipad air" and params["sort"] == "distance"
    assert "price:[100..300]" in filters and "priceCurrency:USD" in filters
    assert "conditionIds:{1000|1500|1750}" in filters
    assert "buyingOptions:{FIXED_PRICE|AUCTION}" in filters
    assert "itemStartDate:[2026-10-11T00:00:00Z..]" in filters
    assert "pickupPostalCode:77002" in filters and "pickupRadius:30" in filters
    assert "pickupRadiusUnit:mi" in filters and "deliveryCountry:US" not in filters


def test_without_local_pickup_the_search_is_for_items_shipped_to_the_country() -> None:
    params = search_params(
        EbaySearch("bike", marketplace_id="EBAY_DE", postal_code="10115", sort="distance_ascend")
    )
    assert "deliveryCountry:DE" in params["filter"]
    assert "pickupPostalCode" not in params["filter"]
    assert params["sort"] == "newlyListed"  # distance needs a pickup location
    assert "price" not in params["filter"]


def test_items_are_in_aimms_terms() -> None:
    item = to_item(SUMMARY)
    assert item.url == "https://www.ebay.com/itm/123456789012"
    assert (item.price, item.currency, item.location) == (250.0, "USD", "Houston, TX, US")
    assert item.buying_options == ["fixed_price", "best_offer"]
    assert item.delivery == "all"
    assert item.seller is not None and item.seller.feedback_percentage == 99.4
    assert item.description == "Works great."
    assert item.available is None


def test_item_details_add_specifics_and_availability() -> None:
    item = to_item(
        {
            **SUMMARY,
            "description": "<div>Like <i>new</i>.<script>x()</script></div>",
            "conditionDescription": "Small scratch",
            "localizedAspects": [{"name": "Storage Capacity", "value": "64 GB"}],
            "estimatedAvailabilities": [{"estimatedAvailabilityStatus": "OUT_OF_STOCK"}],
        }
    )
    assert item.description == (
        "Condition: Small scratch\nLike new.\nItem specifics: Storage Capacity: 64 GB"
    )
    assert item.available is False


def test_html_text_keeps_blocks_on_lines() -> None:
    assert html_text("<p>One&nbsp; two</p><ul><li>a</li><li>b</li></ul>") == "One two\na\nb"


def test_engine_requests_and_items_survive_json() -> None:
    from aimm_ebay import EbayItem

    search = EbaySearch("x", conditions=["new"])
    assert EbaySearch.from_dict(search.to_dict()) == search
    item = to_item(SUMMARY)
    assert EbayItem.from_dict(item.to_dict()) == item
