"""The shortest interval of scheduled eBay searches, set by whoever runs aimm.

``AIMM_EBAY_MIN_SEARCH_INTERVAL`` is a time such as ``10m`` (or a number of seconds). A config
whose ``search_interval`` or ``start_at`` would search more often is refused. A search a
person asks for ("search now") is not limited. Unset, there is no minimum.
"""

import os
from datetime import datetime

from aimm_core.engine.schedule import DEFAULT_SEARCH_INTERVAL, next_start_at
from aimm_core.marketplaces.base import MarketItemCommonConfig, MarketplaceConfig
from aimm_core.utils import convert_to_seconds, hilight

VARIABLE = "AIMM_EBAY_MIN_SEARCH_INTERVAL"
DAY = 24 * 60 * 60


def min_search_interval() -> int:
    """The minimum in seconds, 0 for none."""
    value = os.environ.get(VARIABLE, "").strip()
    if not value:
        return 0
    if value.isdigit():
        return int(value)
    seconds = convert_to_seconds(value)
    if seconds <= 0:
        raise ValueError(f"{VARIABLE} is not a time such as 10m: {value!r}")
    return seconds


def _words(seconds: int) -> str:
    return f"{seconds // 60} minutes" if seconds % 60 == 0 else f"{seconds} seconds"


def _closer_than(start_at: list[str], seconds: int) -> bool:
    """Whether two of the times start_at matches, within a day or so, are closer than that."""
    # any day will do; the second one catches times on both sides of midnight
    last = next_start_at(datetime(2001, 1, 10).timestamp(), start_at)
    end = last + DAY
    while last < end:
        following = next_start_at(last, start_at)
        if following - last < seconds:
            return True
        last = following
    return False


def option_help() -> dict[str, str]:
    """What the configure chat is told about the options the minimum limits."""
    minimum = min_search_interval()
    if not minimum:
        return {}
    least = f"eBay: at least {_words(minimum)}"
    return {
        "search_interval": f"{least} between searches ({VARIABLE}); never set less.",
        "start_at": f"{least} between the times ({VARIABLE}); never set them closer.",
    }


class MinSearchInterval(MarketItemCommonConfig):
    """Refuse the options that would schedule searches closer together than the minimum."""

    def handle_search_interval(self: "MinSearchInterval") -> None:
        super().handle_search_interval()
        minimum = min_search_interval()
        if not minimum:
            return
        if self.search_interval is None:
            # items without their own interval take the section's
            if isinstance(self, MarketplaceConfig) and minimum > DEFAULT_SEARCH_INTERVAL:
                self.search_interval = minimum
        elif self.search_interval < minimum:
            raise ValueError(
                f"{hilight(self.name)} search_interval must be at least {_words(minimum)} "
                f"({VARIABLE})."
            )

    def handle_start_at(self: "MinSearchInterval") -> None:
        super().handle_start_at()
        minimum = min_search_interval()
        if minimum and self.start_at and _closer_than(self.start_at, minimum):
            raise ValueError(
                f"{hilight(self.name)} start_at times must be at least {_words(minimum)} apart "
                f"({VARIABLE})."
            )
