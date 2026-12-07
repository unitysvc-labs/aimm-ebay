"""The eBay search engine that calls eBay's Browse API with a developer's application keys.

https://developer.ebay.com/develop/api/buy/browse_api

- An application token comes from the client credentials grant (the App ID and Cert ID of a
  keyset), with the public scope. It lasts about two hours and is renewed before it expires.
- ``item_summary/search`` finds listings; ``item/get_item_by_legacy_id`` reads one (its
  description, item specifics, availability). A listing with variations (sizes, colors) is an
  item group, read with ``item/get_items_by_item_group``.
- eBay allows 5,000 calls a day per application by default. Searches ask for one page,
  newest first, and listings are read only once (aimm caches them).

Keys from eBay's sandbox (their App ID contains ``-SBX-``) call the sandbox.
"""

import re
import threading
import time
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, ClassVar

import requests  # type: ignore

from .engine import (
    AUCTION,
    BEST_OFFER,
    FIXED_PRICE,
    EbayAuthError,
    EbayEngine,
    EbayError,
    EbayItem,
    EbayRateLimitError,
    EbaySearch,
    EbaySeller,
)
from .options import Condition, DeliveryMethod, SortBy

TIMEOUT = 30  # seconds
SCOPE = "https://api.ebay.com/oauth/api_scope"
# renew the token this many seconds before it expires
TOKEN_MARGIN = 120
# eBay's error for get_item_by_legacy_id on a listing with variations
ITEM_GROUP_ERROR = 11006
# a description longer than this is cut: the AI needs the gist, not the seller's boilerplate
MAX_DESCRIPTION = 6000

# aimm's conditions as eBay's condition ids; 3000 ("Used") is any used item
CONDITION_IDS = {
    Condition.NEW.value: ["1000", "1500", "1750"],
    Condition.USED_LIKE_NEW.value: ["2000", "2010", "2020", "2500", "2750", "3000"],
    Condition.USED_GOOD.value: ["2030", "3000", "4000", "5000"],
    Condition.USED_FAIR.value: ["3000", "6000"],
}
# aimm's sort_by values as Browse API's sort; suggested (best match) is eBay's default
SORT = {
    SortBy.NEW.value: "newlyListed",
    SortBy.PRICE_ASCEND.value: "price",
    SortBy.PRICE_DESCEND.value: "-price",
    SortBy.DISTANCE_ASCEND.value: "distance",
}
BUYING_OPTION = {FIXED_PRICE: "FIXED_PRICE", AUCTION: "AUCTION", BEST_OFFER: "BEST_OFFER"}
# the domain of each site's listing pages
DOMAIN = {
    "EBAY_US": "ebay.com",
    "EBAY_GB": "ebay.co.uk",
    "EBAY_CA": "ebay.ca",
    "EBAY_AU": "ebay.com.au",
    "EBAY_DE": "ebay.de",
    "EBAY_FR": "ebay.fr",
    "EBAY_IT": "ebay.it",
    "EBAY_ES": "ebay.es",
    "EBAY_AT": "ebay.at",
    "EBAY_CH": "ebay.ch",
    "EBAY_IE": "ebay.ie",
    "EBAY_NL": "ebay.nl",
    "EBAY_PL": "ebay.pl",
}
CURRENCY = {
    "US": "USD",
    "GB": "GBP",
    "CA": "CAD",
    "AU": "AUD",
    "CH": "CHF",
    "PL": "PLN",
}
# sites whose buyers measure distances in miles
MILES = ("US", "GB")


def country(marketplace_id: str) -> str:
    """The country of an eBay site: EBAY_US is US."""
    code = marketplace_id.upper().removeprefix("EBAY_")
    return code if len(code) == 2 else "US"


def currency(marketplace_id: str) -> str:
    """The currency of an eBay site's prices."""
    return CURRENCY.get(country(marketplace_id), "EUR")


def radius_unit(marketplace_id: str) -> str:
    """Miles or kilometers, as the site's buyers measure distance."""
    return "mi" if country(marketplace_id) in MILES else "km"


def item_url(item_id: str, marketplace_id: str = "EBAY_US") -> str:
    return f"https://www.{DOMAIN.get(marketplace_id.upper(), 'ebay.com')}/itm/{item_id}"


class _Text(HTMLParser):
    """The text of an HTML description: blocks on their own lines, no scripts or styles."""

    BLOCKS: ClassVar[set] = {
        "p",
        "div",
        "br",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "table",
    }

    def __init__(self: "_Text") -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self: "_Text", tag: str, attrs: Any) -> None:
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self: "_Text", tag: str) -> None:
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self: "_Text", data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def html_text(html: str) -> str:
    """The text of an HTML fragment, with blank lines and runs of spaces collapsed."""
    parser = _Text()
    parser.feed(html or "")
    parser.close()
    lines = (
        re.sub(r"[ \t\r\f\v\xa0]+", " ", line).strip()
        for line in "".join(parser.parts).split("\n")
    )
    return "\n".join(line for line in lines if line)


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _legacy_id(data: Mapping[str, Any]) -> str:
    """The item number of a Browse API item: legacyItemId, or the middle of v1|<id>|<variation>."""
    if data.get("legacyItemId"):
        return str(data["legacyItemId"])
    parts = str(data.get("itemId") or "").split("|")
    return parts[1] if len(parts) >= 2 else str(data.get("itemId") or "")


def _location(data: Mapping[str, Any]) -> str:
    place = data.get("itemLocation") or {}
    return ", ".join(
        str(place[k]) for k in ("city", "stateOrProvince", "country") if place.get(k)
    ) or str(place.get("postalCode") or "")


def _delivery(data: Mapping[str, Any]) -> str:
    """local_pick_up, shipping or all, from a listing's pickup and shipping options."""
    pickup = bool(data.get("pickupOptions")) or "SELLER_ARRANGED_LOCAL_PICKUP" in (
        data.get("deliveryOptions") or []
    )
    shipping = bool(data.get("shippingOptions")) or "SHIP_TO_HOME" in (
        data.get("deliveryOptions") or []
    )
    if pickup and shipping:
        return DeliveryMethod.ALL.value
    if pickup:
        return DeliveryMethod.LOCAL_PICK_UP.value
    return DeliveryMethod.SHIPPING.value if shipping else ""


def _seller(data: Mapping[str, Any]) -> EbaySeller | None:
    seller = data.get("seller") or {}
    if not seller.get("username"):
        return None
    score = seller.get("feedbackScore")
    return EbaySeller(
        username=str(seller["username"]),
        feedback_score=int(score) if isinstance(score, (int, float)) else None,
        feedback_percentage=_number(seller.get("feedbackPercentage")),
        account_type=str(seller.get("sellerAccountType") or ""),
    )


def to_item(data: Mapping[str, Any], marketplace_id: str = "EBAY_US") -> EbayItem:
    """An EbayItem from a Browse API item summary or item."""
    item_id = _legacy_id(data)
    price = data.get("price") or data.get("currentBidPrice") or {}
    options = {v: k for k, v in BUYING_OPTION.items()}
    description = html_text(data.get("description") or "") or str(
        data.get("shortDescription") or ""
    )
    aspects = [
        f"{a['name']}: {a['value']}"
        for a in data.get("localizedAspects") or []
        if a.get("name") and a.get("value")
    ]
    if data.get("conditionDescription"):
        description = f"Condition: {data['conditionDescription']}\n{description}".strip()
    if aspects:
        description = f"{description}\nItem specifics: {'; '.join(aspects)}".strip()
    available = None
    status = [
        a.get("estimatedAvailabilityStatus") for a in data.get("estimatedAvailabilities") or []
    ]
    if status:
        available = any(s and s != "OUT_OF_STOCK" for s in status)
    ends = str(data.get("itemEndDate") or "")
    if ends:
        try:
            if datetime.fromisoformat(ends.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                available = False
        except ValueError:
            pass
    return EbayItem(
        id=item_id,
        title=str(data.get("title") or ""),
        url=item_url(item_id, marketplace_id),
        price=_number(price.get("value")),
        currency=str(price.get("currency") or ""),
        image=str((data.get("image") or {}).get("imageUrl") or ""),
        condition=str(data.get("condition") or ""),
        location=_location(data),
        seller=_seller(data),
        created=str(data.get("itemOriginDate") or data.get("itemCreationDate") or ""),
        buying_options=[options[o] for o in data.get("buyingOptions") or [] if o in options],
        bid_count=data.get("bidCount"),
        delivery=_delivery(data),
        description=description[:MAX_DESCRIPTION],
        available=available,
    )


def search_params(search: EbaySearch, now: datetime | None = None) -> dict[str, str]:
    """The query of an item_summary/search call for a search."""
    params: dict[str, str] = {
        "q": search.phrase,
        "limit": str(max(1, min(200, search.limit))),
        # EXTENDED adds the short description and the item's city
        "fieldgroups": "MATCHING_ITEMS,EXTENDED",
    }
    where = country(search.marketplace_id)
    filters: list[str] = []
    if search.min_price is not None or search.max_price is not None:
        low = "" if search.min_price is None else f"{search.min_price:g}"
        high = "" if search.max_price is None else f"{search.max_price:g}"
        filters.append(f"price:[{low}..{high}]")
        filters.append(f"priceCurrency:{search.currency or currency(search.marketplace_id)}")
    ids = dict.fromkeys(i for c in search.conditions for i in CONDITION_IDS.get(c, []))
    if ids:
        filters.append("conditionIds:{" + "|".join(ids) + "}")
    options = [BUYING_OPTION[o] for o in search.buying_options if o in BUYING_OPTION]
    if options:
        filters.append("buyingOptions:{" + "|".join(options) + "}")
    if search.listed_within_days:
        since = (now or datetime.now(timezone.utc)) - timedelta(days=search.listed_within_days)
        filters.append(f"itemStartDate:[{since.strftime('%Y-%m-%dT%H:%M:%SZ')}..]")
    pickup = search.local_pickup and bool(search.postal_code)
    if pickup:
        filters += [
            "deliveryOptions:{SELLER_ARRANGED_LOCAL_PICKUP}",
            f"pickupCountry:{where}",
            f"pickupPostalCode:{search.postal_code}",
            f"pickupRadius:{search.radius or 25}",
            f"pickupRadiusUnit:{radius_unit(search.marketplace_id)}",
        ]
    else:
        # listings that ship to the buyer's country
        filters.append(f"deliveryCountry:{where}")
    if filters:
        params["filter"] = ",".join(filters)
    sort = SORT.get(search.sort)
    # distance is measured from the pickup location only
    if sort == "distance" and not pickup:
        sort = SORT[SortBy.NEW.value]
    if sort:
        params["sort"] = sort
    return params


class BrowseEngine(EbayEngine):
    """Searches eBay with the Browse API and the application keys of a developer."""

    def __init__(
        self: "BrowseEngine",
        app_id: str,
        cert_id: str,
        marketplace_id: str = "EBAY_US",
        proxies: Mapping[str, str] | None = None,
        session: Any = None,
    ) -> None:
        self.app_id = app_id
        self.cert_id = cert_id
        self.marketplace_id = marketplace_id
        self.proxies = dict(proxies or {})
        self.session = session or requests.Session()
        host = "api.sandbox.ebay.com" if "-SBX-" in app_id.upper() else "api.ebay.com"
        self.api = f"https://{host}"
        self._token = ""
        self._expires = 0.0
        self._lock = threading.Lock()

    # --- the application token ------------------------------------------------------------
    def token(self: "BrowseEngine", renew: bool = False) -> str:
        with self._lock:
            if not renew and self._token and time.time() < self._expires - TOKEN_MARGIN:
                return self._token
            response = self.session.post(
                f"{self.api}/identity/v1/oauth2/token",
                data={"grant_type": "client_credentials", "scope": SCOPE},
                auth=(self.app_id, self.cert_id),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                proxies=self.proxies or None,
                timeout=TIMEOUT,
            )
            body = self._json(response)
            if response.status_code != 200 or not body.get("access_token"):
                detail = self._redact(
                    str(body.get("error_description") or body.get("error") or "")
                )
                raise EbayAuthError(
                    f"eBay refused the application keys (HTTP {response.status_code}"
                    + (f": {detail}" if detail else "")
                    + "). Check EBAY_APP_ID and EBAY_CERT_ID (the App ID and Cert ID of a "
                    "production keyset at developer.ebay.com)."
                )
            self._token = str(body["access_token"])
            self._expires = time.time() + float(body.get("expires_in") or 7200)
            return self._token

    # --- calls ------------------------------------------------------------------------------
    @staticmethod
    def _json(response: Any) -> dict[str, Any]:
        try:
            body = response.json()
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    def _get(
        self: "BrowseEngine", path: str, params: Mapping[str, str], zip_code: str | None = None
    ) -> Any:
        """GET a Browse API path; None if eBay has no such item (HTTP 404)."""
        headers = {"X-EBAY-C-MARKETPLACE-ID": self.marketplace_id, "Accept": "application/json"}
        if zip_code:
            # makes shipping estimates (and sorting by price with shipping) accurate
            headers["X-EBAY-C-ENDUSERCTX"] = (
                f"contextualLocation=country%3D{country(self.marketplace_id)}%2Czip%3D{zip_code}"
            )
        for attempt in range(2):
            headers["Authorization"] = f"Bearer {self.token(renew=attempt > 0)}"
            response = self.session.get(
                f"{self.api}/buy/browse/v1/{path}",
                params=params,
                headers=headers,
                proxies=self.proxies or None,
                timeout=TIMEOUT,
            )
            # an expired or revoked token: get a new one, once
            if response.status_code == 401 and attempt == 0:
                continue
            break
        body = self._json(response)
        if response.status_code == 200:
            return body
        if response.status_code == 404:
            return None
        errors = body.get("errors") or []
        if response.status_code == 429:
            raise EbayRateLimitError(
                "eBay's call limit for the application is reached (5,000 calls a day by "
                "default); searches resume when it resets."
            )
        if response.status_code == 401:
            raise EbayAuthError(f"eBay refused the application token: {self._message(errors)}")
        error = EbayError(f"eBay answered HTTP {response.status_code}: {self._message(errors)}")
        error.error_ids = [e.get("errorId") for e in errors]  # type: ignore[attr-defined]
        raise error

    def _message(self: "BrowseEngine", errors: list[dict[str, Any]]) -> str:
        message = "; ".join(str(e.get("longMessage") or e.get("message") or e) for e in errors)
        return self._redact(message) or "no details"

    def _redact(self: "BrowseEngine", text: str) -> str:
        """Remove the keys from eBay's words: errors are logged and shown to aimm's users."""
        for value, name in ((self.app_id, "<App ID>"), (self.cert_id, "<Cert ID>")):
            # eBay's IDs are long; replacing a few characters would garble the message
            if len(value) >= 8:
                text = text.replace(value, name)
        return text

    # --- the engine contract ----------------------------------------------------------------
    def search(self: "BrowseEngine", search: EbaySearch) -> list[EbayItem]:
        body = self._get("item_summary/search", search_params(search), search.postal_code) or {}
        return [to_item(s, search.marketplace_id) for s in body.get("itemSummaries") or []]

    def item(self: "BrowseEngine", item_id: str) -> EbayItem | None:
        try:
            data = self._get("item/get_item_by_legacy_id", {"legacy_item_id": item_id})
        except EbayError as e:
            if ITEM_GROUP_ERROR not in getattr(e, "error_ids", []):
                raise
            # a listing with variations: they share the title, the seller and the description
            group = self._get("item/get_items_by_item_group", {"item_group_id": item_id}) or {}
            items = group.get("items") or []
            if not items:
                return None
            data = dict(items[0])
            data["legacyItemId"] = item_id
            if not data.get("description"):
                common = group.get("commonDescriptions") or []
                data["description"] = common[0].get("description", "") if common else ""
        return None if data is None else to_item(data, self.marketplace_id)
