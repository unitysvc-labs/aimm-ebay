"""The search options eBay offers beyond those every marketplace shares, and their values.

aimm's own vocabulary for them, which eBay's search translates (``browse.py``): the item's
condition, how long ago it was listed, how it is delivered, and the order of the results.
"""

from enum import Enum


class Condition(Enum):
    NEW = "new"
    USED_LIKE_NEW = "used_like_new"
    USED_GOOD = "used_good"
    USED_FAIR = "used_fair"


class DateListed(Enum):
    ANYTIME = 0
    PAST_24_HOURS = 1
    PAST_WEEK = 7
    PAST_MONTH = 30


class DeliveryMethod(Enum):
    LOCAL_PICK_UP = "local_pick_up"
    SHIPPING = "shipping"
    ALL = "all"


class SortBy(Enum):
    SUGGESTED = "suggested"
    NEW = "new"
    PRICE_ASCEND = "price_ascend"
    PRICE_DESCEND = "price_descend"
    DISTANCE_ASCEND = "distance_ascend"
