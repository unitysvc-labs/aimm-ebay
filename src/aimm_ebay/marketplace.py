"""eBay: searched through an eBay search engine (engine.py), without a browser.

aimm's engine runs the search one step at a time (search pages, filters, listing details,
sellers, the AI) and keeps the data in its store. This class turns an item's options into
``EbaySearch`` requests, and the engine's ``EbayItem`` results into aimm's listings. The engine
is ``BrowseEngine``, which calls eBay's Browse API with the application keys of the section
(``app_id`` and ``cert_id``, or ``EBAY_APP_ID`` and ``EBAY_CERT_ID``): a user's own keys
locally, the deployment's keys when hosted.

eBay shows a seller's feedback with each listing (score and percent positive) and has no other
profile, so sellers need no extra call.

What eBay's data may be used for is declared to the engine, which enforces it: the calls an
application may make (``quota``), how long listings are kept and shown (``data_policy``), and
that eBay's listings are shown apart from other marketplaces' (``display_separately``).
"""

import hashlib
import json
import re
import time
from collections.abc import Mapping
from logging import Logger
from typing import Any
from urllib.parse import urlencode, urlsplit

from aimm_core.evaluations import AVAILABLE, SOLD, EvaluationRecord
from aimm_core.listing import Listing
from aimm_core.marketplaces.base import (
    DataPolicy,
    ItemConfig,
    Marketplace,
    MarketplaceConfig,
    Quota,
    SearchPage,
    resolve_option,
)
from aimm_core.seller import Seller
from aimm_core.utils import hilight

from . import guidance
from .browse import DOMAIN, BrowseEngine, currency, item_url
from .config import EbayItemConfig, EbayMarketplaceConfig
from .engine import (
    AUCTION,
    EbayAuthError,
    EbayEngine,
    EbayItem,
    EbayRateLimitError,
    EbaySearch,
    EbaySeller,
)
from .interval import at_most_once_per_interval
from .options import DeliveryMethod, SortBy

# the calls a day eBay allows an application by default (Browse API)
DAILY_CALLS = 5000
# how long aimm keeps eBay listings, sellers and the decisions about them, and how old a
# listing may be before it is read again
RETENTION = 30 * 24 * 60 * 60
MAX_AGE = 6 * 60 * 60

# eBay usernames are not unique across marketplaces: sellers are cached by id, so eBay's get a
# prefix
SELLER_PREFIX = "ebay:"
_ITEM_NUMBER = re.compile(r"[0-9]{9,15}")
_ITEM_PATH = re.compile(r"/itm/(?:[^/]+/)?([0-9]{9,15})/?")
# the sort order of eBay's website for each aimm sort_by, for the search page link
WEB_SORT = {
    SortBy.NEW.value: "10",
    SortBy.PRICE_ASCEND.value: "15",
    SortBy.PRICE_DESCEND.value: "16",
    SortBy.DISTANCE_ASCEND.value: "7",
}


def _price_text(amount: float | None, unit: str) -> str:
    """A price as aimm shows prices: "$850", "$12.50", or "85 EUR"."""
    if amount is None:
        return ""
    number = f"{amount:,.0f}" if amount == int(amount) else f"{amount:,.2f}"
    return f"${number}" if unit in ("", "USD") else f"{number} {unit}"


def _amount(price: str | None) -> tuple[float | None, str | None]:
    """A price option ("300" or "300 EUR") as an amount and a currency (None: the site's)."""
    if not price:
        return None, None
    amount, _, unit = str(price).strip().partition(" ")
    try:
        return float(amount.replace(",", "")), (unit.upper() or None)
    except ValueError:
        return None, None


def _first_or_later(key: str, item_config: Any, marketplace_config: Any) -> Any:
    """An option with a first and a later value (date_listed, delivery_method)."""
    values = resolve_option(key, item_config, marketplace_config)
    if not values:
        return None
    # the search counts itself before its listings are checked
    return values[0 if item_config.searched_count <= 1 else -1]


def seller_info(seller: EbaySeller | None) -> tuple[str, dict[str, Any]]:
    """The aimm seller id and seller_info of an eBay seller."""
    if seller is None:
        return "", {}
    seller_id = f"{SELLER_PREFIX}{seller.username}"
    badges = []
    if seller.feedback_percentage is not None:
        badges.append(f"{seller.feedback_percentage:g}% positive feedback")
    if seller.account_type == "BUSINESS":
        badges.append("business seller")
    return seller_id, {
        "seller": {
            "id": seller_id,
            "name": seller.username,
            "platform": "eBay",
            # percent positive as a rating out of 5, so that seller_min_rating applies
            "rating": (
                round(seller.feedback_percentage / 20, 2)
                if seller.feedback_percentage is not None
                else None
            ),
            "rating_count": seller.feedback_score,
            "badges": badges,
            # eBay has no seller profile beyond what the listing shows
            "profile_checked": True,
            "checked_at": time.time(),
        }
    }


class EbayMarketplace(Marketplace):
    market_type = "ebay"
    config_class = EbayMarketplaceConfig
    item_config_class = EbayItemConfig
    display_name = "eBay"
    type_description = "eBay (with eBay developer keys)"
    # the engine paces itself: no extra waits
    search_page_delay = listing_page_delay = profile_page_delay = 0
    # eBay's listings are never mixed with other marketplaces' in one message
    display_separately = True
    # eBay searches the whole country when no postal code is given
    requires_location = False
    # one call at a time per instance: BrowseEngine shares a requests.Session, which requests
    # does not promise to be thread-safe (the daily quota, not concurrency, limits eBay)
    thread_safe = False

    def __init__(
        self: "EbayMarketplace",
        name: str,
        logger: Logger | None = None,
    ) -> None:
        super().__init__(name, logger)
        self.engine: EbayEngine | None = None

    @classmethod
    def get_config(cls: type["EbayMarketplace"], **kwargs: Any) -> EbayMarketplaceConfig:
        return EbayMarketplaceConfig(**kwargs)

    @classmethod
    def get_item_config(cls: type["EbayMarketplace"], **kwargs: Any) -> EbayItemConfig:
        return EbayItemConfig(**kwargs)

    @classmethod
    def validate_config(cls: type["EbayMarketplace"], config: MarketplaceConfig) -> None:
        if not getattr(config, "app_id", None) or not getattr(config, "cert_id", None):
            raise ValueError(
                f"Marketplace {hilight(config.name)} needs the keys of an eBay application: "
                "set EBAY_APP_ID and EBAY_CERT_ID (the App ID and Cert ID of a production "
                "keyset at https://developer.ebay.com), or app_id and cert_id in "
                f"[marketplace.{config.name}]."
            )

    @classmethod
    def starter_config(cls: type["EbayMarketplace"]) -> str:
        return (
            "[marketplace.ebay]\n"
            "# the App ID and Cert ID of your eBay application (developer.ebay.com)\n"
            'app_id = "${EBAY_APP_ID}"\n'
            'cert_id = "${EBAY_CERT_ID}"\n'
            "# the postal code to search around\n"
            'search_city = "10001"\n'
        )

    # --- guidance for the configure chat (guidance.py) -------------------------------------
    @classmethod
    def option_help(cls: type["EbayMarketplace"]) -> Mapping[str, Any]:
        return dict(guidance.OPTION_HELP)

    @classmethod
    def playbook(cls: type["EbayMarketplace"], name: str) -> str:
        return guidance.playbook(name)

    @classmethod
    def configure_tools(cls: type["EbayMarketplace"], provider: str) -> list[dict[str, Any]]:
        """``ebay.check_credentials``: whether eBay accepts the section's keys."""
        return guidance.configure_tools(provider)

    def quota(self: "EbayMarketplace") -> Quota:
        """5,000 calls a day, shared by every section that uses the same application."""
        app_id = getattr(getattr(self, "config", None), "app_id", None) or ""
        return Quota(DAILY_CALLS, 24 * 60 * 60, key=f"ebay:{app_id}")

    @classmethod
    def data_policy(cls: type["EbayMarketplace"]) -> DataPolicy:
        """Listings are read again after six hours, and deleted once they sold or ended."""
        return DataPolicy(retention=RETENTION, max_age=MAX_AGE, delete_when_gone=True)

    def configure(self: "EbayMarketplace", config: EbayMarketplaceConfig) -> None:
        super().configure(config)
        proxy = config.monitor_config.get_proxy_options() if config.monitor_config else None
        proxies: dict[str, str] = {}
        if proxy:
            proxies = {"http": proxy["server"], "https": proxy["server"]}
        marketplace_id = config.marketplace_id or "EBAY_US"
        engine = self.engine
        if (
            isinstance(engine, BrowseEngine)
            and engine.app_id == config.app_id
            and engine.cert_id == config.cert_id
            and engine.marketplace_id == marketplace_id
        ):
            engine.proxies = proxies  # keep its token
        elif config.app_id and config.cert_id:
            self.engine = BrowseEngine(
                config.app_id, config.cert_id, marketplace_id, proxies=proxies
            )
        else:
            self.engine = None

    def stop(self: "EbayMarketplace") -> None:
        session = getattr(self.engine, "session", None)
        close = getattr(session, "close", None)
        if callable(close):
            close()

    @property
    def marketplace_id(self: "EbayMarketplace") -> str:
        return (getattr(self, "config", None) and self.config.marketplace_id) or "EBAY_US"

    def _engine(self: "EbayMarketplace") -> EbayEngine:
        if self.engine is None:
            self.validate_config(self.config)
            raise ValueError(f"Marketplace {self.name} has no eBay search engine.")
        return self.engine

    # --- URLs -------------------------------------------------------------------------------
    @classmethod
    def listing_url(cls: type["EbayMarketplace"], listing_id: str) -> str:
        return item_url(listing_id)

    @classmethod
    def listing_id(cls: type["EbayMarketplace"], listing: str) -> str:
        """The item number of an eBay listing URL (``/itm/<number>``) or of a number, or ''."""
        listing = listing.strip()
        if _ITEM_NUMBER.fullmatch(listing):
            return listing
        url = urlsplit(listing if "://" in listing else f"https://{listing}")
        host = (url.hostname or "").lower().removeprefix("www.")
        if host not in DOMAIN.values():
            return ""
        match = _ITEM_PATH.fullmatch(url.path)
        return match.group(1) if match else ""

    @classmethod
    def seller_url(cls: type["EbayMarketplace"], seller_id: str) -> str:
        return f"https://www.ebay.com/usr/{seller_id.removeprefix(SELLER_PREFIX)}"

    @classmethod
    def seller_id_from_url(cls: type["EbayMarketplace"], text: str) -> str:
        match = re.search(r"ebay\.[a-z.]+/usr/([^/?#]+)", text)
        return f"{SELLER_PREFIX}{match.group(1)}" if match else ""

    # --- searching --------------------------------------------------------------------------
    def search_pages(self: "EbayMarketplace", item_config: ItemConfig) -> list[SearchPage]:
        """One search per postal code (or one nationwide) and search phrase."""
        marketplace_id = self.marketplace_id
        sort_by = resolve_option("sort_by", item_config, self.config) or SortBy.NEW.value
        conditions = resolve_option("condition", item_config, self.config) or []
        buying = resolve_option("buying_options", item_config, self.config) or []
        days = _first_or_later("date_listed", item_config, self.config)
        delivery = _first_or_later("delivery_method", item_config, self.config)
        low, low_unit = _amount(resolve_option("min_price", item_config, self.config))
        high, high_unit = _amount(resolve_option("max_price", item_config, self.config))
        cities = resolve_option("search_city", item_config, self.config) or []
        names = resolve_option("city_name", item_config, self.config) or []
        radii = resolve_option("radius", item_config, self.config) or []
        currencies = resolve_option("currency", item_config, self.config) or []
        pickup = delivery == DeliveryMethod.LOCAL_PICK_UP.value
        pages: list[SearchPage] = []
        for i, postal_code in enumerate(cities or [None]):
            radius = radii[i] if i < len(radii) and radii[i] else None
            unit = low_unit or high_unit or (currencies[i] if i < len(currencies) else None)
            for phrase in item_config.search_phrases:
                request = EbaySearch(
                    phrase=phrase,
                    marketplace_id=marketplace_id,
                    postal_code=postal_code,
                    local_pickup=pickup and postal_code is not None,
                    radius=radius,
                    min_price=low,
                    max_price=high,
                    currency=unit or currency(marketplace_id),
                    conditions=list(conditions),
                    buying_options=list(buying),
                    listed_within_days=int(days) if days else None,
                    sort=sort_by,
                )
                pages.append(
                    EbaySearchPage(
                        city=postal_code or "",
                        city_name=(names[i] if i < len(names) else None)
                        or (postal_code or "nationwide"),
                        radius=radius if request.local_pickup else None,
                        phrase=phrase,
                        url=self.web_search_url(request),
                        request=request,
                    )
                )
        return pages

    @staticmethod
    def web_search_url(request: EbaySearch) -> str:
        """The same search on eBay's website, for people to look at.

        The engine also takes the URL as the search's identity: the results of a URL are
        reused for identical searches of other tenants. Options the website's URL cannot
        say (conditions, buying options, the postal code) are in its fragment, a short hash
        of the whole request, so that two different requests never share a URL.
        """
        params: dict[str, Any] = {"_nkw": request.phrase}
        if request.sort in WEB_SORT:
            params["_sop"] = WEB_SORT[request.sort]
        if request.min_price is not None:
            params["_udlo"] = f"{request.min_price:g}"
        if request.max_price is not None:
            params["_udhi"] = f"{request.max_price:g}"
        if request.local_pickup and request.postal_code:
            params.update(
                {"LH_LPickup": 1, "_stpos": request.postal_code, "_sadis": request.radius or 25}
            )
        domain = DOMAIN.get(request.marketplace_id, "ebay.com")
        identity = hashlib.sha256(
            json.dumps(request.to_dict(), sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        return f"https://www.{domain}/sch/i.html?{urlencode(params)}#aimm={identity}"

    def read_search_page(self: "EbayMarketplace", search: SearchPage) -> list[Listing]:
        assert isinstance(search, EbaySearchPage)

        def read() -> list[Listing]:
            try:
                items = self._engine().search(search.request)
            except EbayRateLimitError as e:
                if self.logger:
                    self.logger.warning(f"{hilight('[Search]', 'fail')} {e}")
                return []
            return [self._listing(item) for item in items]

        # the URL is the search's identity (web_search_url)
        return at_most_once_per_interval(self.store, (search.url,), read, self.logger)

    def _listing(self: "EbayMarketplace", item: EbayItem, details: bool = False) -> Listing:
        seller_id, info = seller_info(item.seller)
        description = item.description
        if AUCTION in item.buying_options:
            bids = item.bid_count or 0
            auction = (
                f"Auction with {bids} bid{'s' if bids != 1 else ''}; the price is the current bid."
            )
            description = f"{auction}\n{description}".strip()
        return Listing(
            marketplace=self.market_type,
            name="",
            id=item.id,
            title=item.title,
            image=item.image,
            price=_price_text(item.price, item.currency),
            post_url=item.url or item_url(item.id, self.marketplace_id),
            location=item.location,
            seller=item.seller.username if item.seller else "",
            condition=item.condition,
            description=description,
            seller_id=seller_id,
            seller_info=info,
            seller_parsed=details,
            post_date=item.created,
            delivery=item.delivery,
        )

    def get_listing_details(
        self: "EbayMarketplace",
        post_url: str,
        item_config: ItemConfig,
        price: str | None = None,
        title: str | None = None,
    ) -> tuple[Listing, bool]:
        # the engine looked in the shared cache already; a page older than the data policy's
        # max_age is read again
        details = Listing.from_cache(post_url, self.store, max_age=MAX_AGE)
        if (
            details is not None
            and details.seller_parsed
            and (price is None or details.price == price)
            and (title is None or details.title == title)
        ):
            return details, True
        item_id = self.listing_id(post_url)
        if not item_id:
            raise ValueError(f"{post_url} is not an eBay listing.")
        item = self._engine().item(item_id)
        if item is None:
            raise ValueError(f"eBay no longer has listing {post_url}.")
        details = self._listing(item, details=True)
        details.to_cache(post_url, self.store, expire=RETENTION)
        return details, False

    def read_seller_profile(
        self: "EbayMarketplace", seller_id: str, item_config: ItemConfig | None = None
    ) -> Seller:
        """EBay has no seller profile beyond the feedback each listing shows."""
        return Seller(id=seller_id, platform="eBay")

    # --- whether listings sold --------------------------------------------------------------
    def check_status(
        self: "EbayMarketplace", records: list[EvaluationRecord], as_of: float | None = None
    ) -> int:
        """Read each listing: available, or gone (sold or ended); the number read.

        Sets ``state``, ``price`` and ``checked`` on the records; the engine saves them.
        """
        read = 0
        for record in records:
            item_id = self.listing_id(record.url) or record.id
            try:
                item = self._engine().item(item_id)
            except (EbayRateLimitError, EbayAuthError) as e:
                if self.logger:
                    self.logger.warning(f"{hilight('[Status]', 'fail')} {e}")
                break
            except Exception as e:
                if self.logger:
                    self.logger.debug(f"{hilight('[Status]', 'fail')} {record.url}: {e}")
                continue
            if item is not None and item.available is None:
                continue
            state = AVAILABLE if item is not None and item.available else SOLD
            record.state = state
            record.checked = self.store.now() if self.store is not None else time.time()
            if item is not None and item.price is not None:
                record.price = _price_text(item.price, item.currency)
            read += 1
            if self.logger:
                self.logger.info(f"""{hilight("[Status]", "info")} {record.title}: {state}""")
        return read


class EbaySearchPage(SearchPage):
    """A search page that carries its engine request."""

    def __init__(self: "EbaySearchPage", *, request: EbaySearch, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.request = request
