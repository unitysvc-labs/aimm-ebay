"""What aimm asks an eBay search engine, and what it gets back.

aimm is the front end of the search: it decides what to look for (``EbaySearch``) and what to
do with the results (``EbayItem``). An engine runs the search against eBay. Two engines answer
the same contract:

- ``BrowseEngine`` (browse.py) calls eBay's Browse API with the user's own application keys
  (``EBAY_APP_ID`` and ``EBAY_CERT_ID``).
- a remote engine sends the same ``EbaySearch`` to a service that runs ``BrowseEngine`` with
  the service's keys, so that the keys never reach aimm (not yet available).

The contract holds aimm's options, not eBay's request: whoever runs an engine decides how a
search becomes Browse API calls, and users never control eBay's API. Both classes convert to
and from plain dictionaries (``to_dict``, ``from_dict``) so that they can be sent as JSON.
"""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from typing import Any, TypeVar

# aimm's names for eBay's buying options (Browse API's buyingOptions)
FIXED_PRICE = "fixed_price"
AUCTION = "auction"
BEST_OFFER = "best_offer"
BUYING_OPTIONS = (FIXED_PRICE, AUCTION, BEST_OFFER)

T = TypeVar("T")


def _from_dict(cls: type[T], data: Mapping[str, Any]) -> T:
    """An instance of a dataclass from a dictionary, ignoring keys it does not know."""
    known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class EbaySearch:
    """One search: a phrase, where, and aimm's filters, in aimm's vocabulary."""

    phrase: str
    # eBay's site: EBAY_US, EBAY_GB, EBAY_DE, ...
    marketplace_id: str = "EBAY_US"
    # where the buyer is: shipping estimates, and the center of a local pickup search
    postal_code: str | None = None
    # only listings the buyer can pick up within ``radius`` of ``postal_code``
    local_pickup: bool = False
    radius: int | None = None
    min_price: float | None = None
    max_price: float | None = None
    # the currency of min_price and max_price; the site's own if None
    currency: str | None = None
    # condition values (options.py: new, used_like_new, used_good, used_fair); any if empty
    conditions: list[str] = field(default_factory=list)
    # fixed_price, auction, best_offer; eBay's default (fixed price) if empty
    buying_options: list[str] = field(default_factory=list)
    # only listings started in the last this many days
    listed_within_days: int | None = None
    # sort_by values (options.py: new, price_ascend, ...)
    sort: str = "new"
    limit: int = 50

    def to_dict(self: "EbaySearch") -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls: type["EbaySearch"], data: Mapping[str, Any]) -> "EbaySearch":
        return _from_dict(cls, data)


@dataclass
class EbaySeller:
    """What eBay shows about a seller: no join date or profile, only feedback."""

    username: str
    feedback_score: int | None = None
    # percent of positive feedback, e.g. 99.5
    feedback_percentage: float | None = None
    # INDIVIDUAL or BUSINESS
    account_type: str = ""


@dataclass
class EbayItem:
    """A listing, as a search returns it (``item`` adds the description)."""

    # eBay's item number, as in https://www.ebay.com/itm/<id>
    id: str
    title: str
    url: str
    price: float | None = None
    currency: str = ""
    image: str = ""
    condition: str = ""
    # "Houston, TX, US"
    location: str = ""
    seller: EbaySeller | None = None
    # when the listing started (ISO 8601, UTC)
    created: str = ""
    # aimm's names: fixed_price, auction, best_offer
    buying_options: list[str] = field(default_factory=list)
    bid_count: int | None = None
    # delivery_method values (options.py): local_pick_up, shipping or all; '' if unknown
    delivery: str = ""
    # the description as text; a search gives a short one at most
    description: str = ""
    # whether the item can still be bought; None if unknown
    available: bool | None = None

    def to_dict(self: "EbayItem") -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls: type["EbayItem"], data: Mapping[str, Any]) -> "EbayItem":
        item = _from_dict(cls, data)
        if isinstance(item.seller, Mapping):
            item.seller = _from_dict(EbaySeller, item.seller)
        return item


class EbayError(RuntimeError):
    """eBay did not answer as expected."""


class EbayAuthError(EbayError):
    """eBay refused the application keys."""


class EbayRateLimitError(EbayError):
    """The application made more calls than eBay allows (5,000 a day by default)."""


class EbayEngine:
    """Runs searches against eBay."""

    def search(self: "EbayEngine", search: EbaySearch) -> list[EbayItem]:
        """The listings of a search, newest first unless ``search.sort`` says otherwise."""
        raise NotImplementedError

    def item(self: "EbayEngine", item_id: str) -> EbayItem | None:
        """A listing with its description, or None if eBay no longer has it."""
        raise NotImplementedError
