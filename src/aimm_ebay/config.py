"""The options of eBay marketplace and item sections.

An eBay section has the options every marketplace shares (MarketItemCommonConfig), the keys of
the user's eBay application (``app_id`` and ``cert_id``, or ``EBAY_APP_ID`` and
``EBAY_CERT_ID``), the eBay site (``marketplace_id``) and the buying options to search
(``buying_options``). Its location (``search_city``) is a postal code.
"""

import os
import re
from dataclasses import dataclass
from typing import ClassVar

from ai_marketplace_monitor.marketplaces.base import (
    Fallback,
    ItemConfig,
    MarketplaceConfig,
    option,
)
from ai_marketplace_monitor.utils import BaseConfig, hilight

from .browse import DOMAIN
from .engine import BUYING_OPTIONS

# a postal code: US ZIP codes, UK and Canadian postcodes ("SW1A 1AA", "M5V 3L9"), ...
POSTAL_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]{1,9}")


class EbayLocation:
    """eBay's search_city: the postal code to search around, and to estimate shipping to."""

    location_type: ClassVar[str] = "ebay"
    name: str

    def check_search_city(self: "EbayLocation", city: str) -> None:
        if not POSTAL_CODE.fullmatch(city) or not any(c.isdigit() for c in city):
            raise ValueError(
                f"{hilight(self.name)} search_city '{city}' is not a postal code. eBay "
                'searches around a postal code, e.g. search_city = "77002".'
            )


@dataclass
class EbayMarketItemCommonConfig(BaseConfig):
    """Options of eBay marketplace and item sections that other marketplaces lack."""

    # fixed_price, auction and best_offer; eBay searches fixed-price listings by default
    buying_options: list[str] | None = option(Fallback.TRUTHY)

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


@dataclass
class EbayMarketplaceConfig(EbayLocation, MarketplaceConfig, EbayMarketItemCommonConfig):
    # the App ID (client ID) and Cert ID (client secret) of a production keyset
    app_id: str | None = None
    cert_id: str | None = None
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
class EbayItemConfig(EbayLocation, ItemConfig, EbayMarketItemCommonConfig):
    pass
