"""A fake eBay Browse API, for testing aimm-ebay and the deployments that use it.

``FakeBrowseAPI`` answers what ``BrowseEngine`` asks (the application token, searches, and
listings) from data a test gives it, and records each call, without a network::

    api = FakeBrowseAPI()
    api.add("ipad air", summary("123456789012", "iPad Air 64GB", 250))
    api.install(monkeypatch)       # BrowseEngine now talks to the fake

``install`` replaces the ``requests`` module that ``aimm_ebay.browse`` uses, so that other
plugins' HTTP calls are not affected.
"""

from __future__ import annotations

import copy
import threading
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping
from urllib.parse import urlsplit

__all__ = ["FakeBrowseAPI", "FakeBrowseResponse", "summary"]


def summary(
    item_id: str,
    title: str,
    price: float,
    *,
    seller: str = "gadgets4u",
    description: str = "Works great.",
    **values: Any,
) -> Dict[str, Any]:
    """A Browse API item summary (as ``item_summary/search`` returns it)."""
    data: Dict[str, Any] = {
        "itemId": f"v1|{item_id}|0",
        "legacyItemId": item_id,
        "title": title,
        "price": {"value": f"{price:.2f}", "currency": "USD"},
        "condition": "Used",
        "image": {"imageUrl": f"https://i.ebayimg.com/images/g/{item_id}/s-l225.jpg"},
        "itemLocation": {"city": "Houston", "stateOrProvince": "TX", "country": "US"},
        "seller": {
            "username": seller,
            "feedbackScore": 1520,
            "feedbackPercentage": "99.4",
            "sellerAccountType": "INDIVIDUAL",
        },
        "buyingOptions": ["FIXED_PRICE"],
        "itemOriginDate": "2026-10-17T18:52:00.000Z",
        "shippingOptions": [{"shippingCostType": "FIXED"}],
        "shortDescription": description,
    }
    data.update(values)
    return data


class FakeBrowseResponse:
    """What requests returns: a status and a JSON body."""

    def __init__(self: "FakeBrowseResponse", status_code: int, body: Any) -> None:
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._body = body
        self.text = str(body)
        self.headers: Dict[str, str] = {}

    def json(self: "FakeBrowseResponse") -> Any:
        return self._body


class FakeBrowseAPI:
    """eBay's Browse API in memory: see the module's documentation."""

    def __init__(self: "FakeBrowseAPI", app_id: str = "", cert_id: str = "") -> None:
        # the keys it accepts; any if empty
        self.app_id = app_id
        self.cert_id = cert_id
        # what a search for a phrase finds, and the full listings by item number
        self.results: Dict[str, List[Dict[str, Any]]] = {}
        self.items: Dict[str, Dict[str, Any]] = {}
        # each call: (kind, detail), kind "token", "search" (the phrase) or "item" (the id)
        self.calls: List[tuple] = []
        # the query of each search, in order
        self.searches: List[Dict[str, str]] = []
        self._lock = threading.Lock()

    def add(self: "FakeBrowseAPI", phrase: str, *summaries: Dict[str, Any]) -> None:
        """What a search for ``phrase`` finds; each listing can also be read in full."""
        self.results.setdefault(phrase, []).extend(summaries)
        for data in summaries:
            item = copy.deepcopy(data)
            item.setdefault("description", f"<p>{data.get('shortDescription', '')}</p>")
            item.setdefault(
                "estimatedAvailabilities", [{"estimatedAvailabilityStatus": "IN_STOCK"}]
            )
            self.items.setdefault(str(data["legacyItemId"]), item)

    def count(self: "FakeBrowseAPI", kind: str) -> int:
        return sum(1 for call in self.calls if call[0] == kind)

    # --- requests -----------------------------------------------------------------------------

    def session(self: "FakeBrowseAPI") -> SimpleNamespace:
        """A ``requests.Session`` that talks to this API."""
        return SimpleNamespace(post=self.post, get=self.get, close=lambda: None)

    def install(self: "FakeBrowseAPI", monkeypatch: Any) -> None:
        """Make ``BrowseEngine`` talk to this API (``monkeypatch`` is pytest's fixture)."""
        from . import browse

        monkeypatch.setattr(browse, "requests", SimpleNamespace(Session=self.session))

    def post(self: "FakeBrowseAPI", url: str, **kwargs: Any) -> FakeBrowseResponse:
        if not urlsplit(url).path.endswith("/identity/v1/oauth2/token"):
            return FakeBrowseResponse(404, {"errors": [{"message": "no such path"}]})
        with self._lock:
            self.calls.append(("token", ""))
        app_id, cert_id = kwargs.get("auth") or ("", "")
        if (self.app_id and app_id != self.app_id) or (self.cert_id and cert_id != self.cert_id):
            return FakeBrowseResponse(401, {"error": "invalid_client"})
        return FakeBrowseResponse(200, {"access_token": "fake-token", "expires_in": 7200})

    def get(
        self: "FakeBrowseAPI", url: str, params: Mapping[str, str] | None = None, **kwargs: Any
    ) -> FakeBrowseResponse:
        params = dict(params or {})
        headers = kwargs.get("headers") or {}
        if headers.get("Authorization") != "Bearer fake-token":
            return FakeBrowseResponse(401, {"errors": [{"message": "invalid token"}]})
        path = urlsplit(url).path
        if path.endswith("/item_summary/search"):
            with self._lock:
                self.calls.append(("search", params.get("q", "")))
                self.searches.append(params)
            found = copy.deepcopy(self.results.get(params.get("q", ""), []))
            return FakeBrowseResponse(200, {"itemSummaries": found, "total": len(found)})
        if path.endswith("/item/get_item_by_legacy_id"):
            item_id = params.get("legacy_item_id", "")
            with self._lock:
                self.calls.append(("item", item_id))
            if item_id not in self.items:
                return FakeBrowseResponse(404, {"errors": [{"errorId": 11001}]})
            return FakeBrowseResponse(200, copy.deepcopy(self.items[item_id]))
        return FakeBrowseResponse(404, {"errors": [{"message": "no such path"}]})
