"""The options of eBay marketplace and item sections.

An eBay section has the options every marketplace shares (MarketItemCommonConfig), the keys of
the user's eBay application (``app_id`` and ``cert_id``, or ``EBAY_APP_ID`` and
``EBAY_CERT_ID``), the eBay site (``marketplace_id``), the buying options to search
(``buying_options``), and eBay's search filters (``condition``, ``date_listed``,
``delivery_method``, ``sort_by``; see ``options.py``). Its location (``search_city``) is a postal
code.
"""

import os
import re
from dataclasses import dataclass, field
from typing import ClassVar, List

from aimm_core.marketplaces.base import (
    Fallback,
    ItemConfig,
    MarketplaceConfig,
    option,
)
from aimm_core.utils import BaseConfig, hilight

from .browse import DOMAIN
from .engine import BUYING_OPTIONS
from .interval import MinSearchInterval
from .options import Condition, DateListed, DeliveryMethod, SortBy

# a postal code: US ZIP codes, UK and Canadian postcodes ("SW1A 1AA", "M5V 3L9"), ...
POSTAL_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]{1,9}")


class EbayLocation:
    """eBay's search_city: the postal code to search around, and to estimate shipping to."""

    location_type: ClassVar[str] = "ebay"
    name: str

    def check_search_city(self: "EbayLocation", city: str) -> None:
        if not POSTAL_CODE.fullmatch(city) or not any(c.isdigit() for c in city):
            raise ValueError(
                f"{hilight(self.name)} search_city is not a postal code. eBay "
                'searches around a postal code, e.g. search_city = "77002".'
            )


@dataclass
class EbayMarketItemCommonConfig(BaseConfig):
    """Options of eBay marketplace and item sections that other marketplaces lack."""

    # fixed_price, auction and best_offer; eBay searches fixed-price listings by default
    buying_options: list[str] | None = option(Fallback.TRUTHY)
    # eBay's search filters, in aimm's values (options.py); date_listed and delivery_method
    # may have a first and a later value: the first search uses the first
    condition: List[str] | None = option(Fallback.TRUTHY)
    date_listed: List[int] | None = option(Fallback.TRUTHY)
    delivery_method: List[str] | None = option(Fallback.TRUTHY)
    sort_by: str | None = option(Fallback.TRUTHY)

    def handle_buying_options(self: "EbayMarketItemCommonConfig") -> None:
        if self.buying_options is None:
            return
        if isinstance(self.buying_options, str):
            self.buying_options = [self.buying_options]
        if (
            not isinstance(self.buying_options, list)
            or not self.buying_options
            or not all(x in BUYING_OPTIONS for x in self.buying_options)
        ):
            raise ValueError(
                f"{hilight(self.name)} buying_options must be one or more of "
                f"{', '.join(BUYING_OPTIONS)}."
            )

    def handle_condition(self: "EbayMarketItemCommonConfig") -> None:
        if self.condition is None:
            return
        if isinstance(self.condition, str):
            self.condition = [self.condition]
        if not isinstance(self.condition, list) or not all(
            isinstance(x, str) and x in [cond.value for cond in Condition] for x in self.condition
        ):
            raise ValueError(
                f"Item {hilight(self.name)} condition must be one or more of 'new', 'used_like_new', 'used_good', 'used_fair'."
            )

    def handle_date_listed(self: "EbayMarketItemCommonConfig") -> None:
        if self.date_listed is None:
            return
        if not isinstance(self.date_listed, list):
            self.date_listed = [self.date_listed]
        #
        new_values: List[int] = []
        for val in self.date_listed:
            if isinstance(val, str):
                if val.isdigit():
                    new_values.append(int(val))
                elif val.lower() == "all":
                    new_values.append(DateListed.ANYTIME.value)
                elif val.lower() == "last 24 hours":
                    new_values.append(DateListed.PAST_24_HOURS.value)
                elif val.lower() == "last 7 days":
                    new_values.append(DateListed.PAST_WEEK.value)
                elif val.lower() == "last 30 days":
                    new_values.append(DateListed.PAST_MONTH.value)
                else:
                    raise ValueError(
                        f"""Item {hilight(self.name)} date_listed must be one of 1, 7, and 30, or All, Last 24 hours, Last 7 days, Last 30 days."""
                    )
            elif isinstance(val, (int, float)):
                if int(val) not in [x.value for x in DateListed]:
                    raise ValueError(
                        f"""Item {hilight(self.name)} date_listed must be one of 1, 7, and 30, or All, Last 24 hours, Last 7 days, Last 30 days."""
                    )
                new_values.append(int(val))
            else:
                raise ValueError(
                    f"""Item {hilight(self.name)} date_listed must be one of 1, 7, and 30, or All, Last 24 hours, Last 7 days, Last 30 days."""
                )
        # new_values should have length 1 or 2
        if len(new_values) > 2:
            raise ValueError(
                f"""Item {hilight(self.name)} date_listed must have one or two values."""
            )
        self.date_listed = new_values

    def handle_delivery_method(self: "EbayMarketItemCommonConfig") -> None:
        if self.delivery_method is None:
            return

        if isinstance(self.delivery_method, str):
            self.delivery_method = [self.delivery_method]

        if len(self.delivery_method) > 2:
            raise ValueError(
                f"Item {hilight(self.name)} delivery_method must be one or two values of 'local_pick_up' and 'shipping'."
            )

        if not isinstance(self.delivery_method, list) or not all(
            val in [x.value for x in DeliveryMethod] for val in self.delivery_method
        ):
            raise ValueError(
                f"Item {hilight(self.name)} delivery_method must be one of 'local_pick_up' and 'shipping'."
            )

    def handle_sort_by(self: "EbayMarketItemCommonConfig") -> None:
        if self.sort_by is None:
            return

        if not isinstance(self.sort_by, str) or self.sort_by not in [x.value for x in SortBy]:
            raise ValueError(
                f"Item {hilight(self.name)} sort_by must be one of {', '.join(x.value for x in SortBy)}."
            )


@dataclass
class EbayMarketplaceConfig(
    EbayLocation, MinSearchInterval, MarketplaceConfig, EbayMarketItemCommonConfig
):
    # the App ID (client ID) and Cert ID (client secret) of a production keyset; left out of
    # the repr, which logs and tracebacks may show
    app_id: str | None = field(default=None, repr=False)
    cert_id: str | None = field(default=None, repr=False)
    # the eBay site: EBAY_US, EBAY_GB, EBAY_DE, ...
    marketplace_id: str | None = None

    def handle_app_id(self: "EbayMarketplaceConfig") -> None:
        if self.app_id is None:
            self.app_id = os.environ.get("EBAY_APP_ID")
        if self.app_id is not None and not isinstance(self.app_id, str):
            raise ValueError(f"Marketplace {hilight(self.name)} app_id must be a string.")

    def handle_cert_id(self: "EbayMarketplaceConfig") -> None:
        if self.cert_id is None:
            self.cert_id = os.environ.get("EBAY_CERT_ID")
        if self.cert_id is not None and not isinstance(self.cert_id, str):
            raise ValueError(f"Marketplace {hilight(self.name)} cert_id must be a string.")

    def handle_marketplace_id(self: "EbayMarketplaceConfig") -> None:
        if self.marketplace_id is None:
            return
        if not isinstance(self.marketplace_id, str) or self.marketplace_id.upper() not in DOMAIN:
            raise ValueError(
                f"Marketplace {hilight(self.name)} marketplace_id must be one of "
                f"{', '.join(DOMAIN)}."
            )
        self.marketplace_id = self.marketplace_id.upper()


@dataclass
class EbayItemConfig(EbayLocation, MinSearchInterval, ItemConfig, EbayMarketItemCommonConfig):
    pass
