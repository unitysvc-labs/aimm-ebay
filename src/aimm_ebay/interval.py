"""A floor on how often a search reaches eBay, set by whoever runs aimm.

``AIMM_EBAY_MIN_SEARCH_INTERVAL`` is a time such as ``10m`` (or a number of seconds). A search
sent less than that long ago is not sent again: it gets the results it got then. It holds
however the search was started (its interval, ``start_at``, or "search now"), and no config
file can lower it. Unset, there is no floor.
"""

import os
from collections.abc import Callable
from dataclasses import asdict
from logging import Logger

from aimm_core.listing import Listing
from aimm_core.store.base import StoreScope
from aimm_core.utils import convert_to_seconds, hilight

VARIABLE = "AIMM_EBAY_MIN_SEARCH_INTERVAL"


def min_search_interval() -> int:
    """The floor in seconds, 0 for none."""
    value = os.environ.get(VARIABLE, "").strip()
    if not value:
        return 0
    if value.isdigit():
        return int(value)
    seconds = convert_to_seconds(value)
    if seconds <= 0:
        raise ValueError(f"{VARIABLE} is not a time such as 10m: {value!r}")
    return seconds


def at_most_once_per_interval(
    store: StoreScope | None,
    search: tuple[str, ...],
    read: Callable[[], list[Listing]],
    logger: Logger | None = None,
) -> list[Listing]:
    """The results of ``read``, or those of the last one if ``search`` was sent too recently."""
    interval = min_search_interval()
    if not interval or store is None:
        return read()
    key = ("min-search-interval", *search)
    last = store.get(key)
    if isinstance(last, list):
        if logger:
            logger.info(
                f"{hilight('[Search]', 'info')} Searched less than {interval} seconds ago "
                f"({VARIABLE}): using the results of that search."
            )
        return [Listing(**x) for x in last]

    def remember(listings: list[Listing]) -> None:
        store.set(key, [asdict(x) for x in listings], expire=interval, owner="ebay")

    remember([])  # a search that fails counts too
    listings = read()
    remember(listings)
    return listings
