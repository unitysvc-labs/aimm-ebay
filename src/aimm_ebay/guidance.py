"""What eBay tells the configure chat (aimm-configure), as plain data.

``EbayMarketplace.option_help``, ``playbook`` and ``configure_tools`` return what is here. The
tools are plain dicts, so that aimm-ebay needs no import of aimm-configure: ``run(section,
**args)`` gets the values in effect of the ``[marketplace.*]`` section it works for (``{}``
if there is none yet), with ``${VAR}`` references read from the environment.
"""

import os
from collections.abc import Mapping
from typing import Any

from .browse import DOMAIN, BrowseEngine
from .engine import BUYING_OPTIONS
from .options import Condition, DateListed, DeliveryMethod, SortBy


def _values(enum: type) -> str:
    return ", ".join(f"`{x.value}`" for x in enum)  # type: ignore[attr-defined]


TWO_VALUES = (
    " One or two values: the first search of an item uses the first, later ones the other."
)

OPTION_HELP: dict[str, Any] = {
    "app_id": {
        "determine": (
            "The App ID (Client ID) of the user's eBay application, from the keyset at "
            "developer.ebay.com. Only ever a reference to the environment variable."
        ),
        "format": '`"${EBAY_APP_ID}"`',
        "default": "read from EBAY_APP_ID",
    },
    "cert_id": {
        "determine": (
            "The Cert ID (Client Secret) of the same keyset. Only ever a reference to the "
            "environment variable."
        ),
        "format": '`"${EBAY_CERT_ID}"`',
        "default": "read from EBAY_CERT_ID",
        "secret": True,
    },
    "marketplace_id": {
        "determine": "The eBay site to search, from the user's country.",
        "format": "one of " + ", ".join(f"`{x}`" for x in DOMAIN),
        "default": "`EBAY_US`",
    },
    "search_city": (
        "eBay: a postal code (a US ZIP code, a UK or Canadian postcode), e.g. "
        '`["77002"]`; ask the user for theirs. Without one, eBay searches the whole country.'
    ),
    "radius": (
        'eBay: only used with `delivery_method = "local_pick_up"`: how far to look for '
        "local pickup, in miles in the US and UK, km elsewhere; 25 without it"
    ),
    "buying_options": {
        "determine": "Only if the user wants auctions or offers too.",
        "format": "a list of " + ", ".join(f"`{x}`" for x in BUYING_OPTIONS),
        "default": "fixed-price listings only (eBay's default)",
    },
    "condition": f"the item's condition: a list of {_values(Condition)}; any without it",
    "date_listed": (
        "how recently listed, in days: "
        + ", ".join(str(x.value) for x in DateListed if x.value)
        + " (0 for any time)."
        + TWO_VALUES
    ),
    "delivery_method": (
        f"{_values(DeliveryMethod)}; `local_pick_up` searches listings the user can pick up "
        "within `radius` of `search_city`, otherwise listings that ship to the country."
        + TWO_VALUES
    ),
    "sort_by": f"the order of the results: one of {_values(SortBy)}; newest first without it",
}

PLAYBOOKS: dict[str, str] = {
    "marketplace": """\
**eBay** (`market_type = "ebay"`): aimm searches eBay with eBay's Browse API, using the keys
of the user's own eBay application; no browser and no eBay login. Name its section `ebay`.

- Keys: the user signs up at the eBay Developers Program (https://developer.ebay.com), creates
  an application and its production keyset, and sets its App ID and Cert ID as the
  environment variables `EBAY_APP_ID` and `EBAY_CERT_ID`. In the section, `app_id` and
  `cert_id` are only ever `"${EBAY_APP_ID}"` and `"${EBAY_CERT_ID}"`; leaving them out reads
  the same variables. Never ask the user to type a key in the chat.
- Once the keys are set, run `ebay.check_credentials` to check that eBay accepts them. Keys of
  a sandbox keyset (their App ID contains `-SBX-`) work, but search eBay's sandbox, which has
  test listings only: tell the user to use a production keyset to find real listings.
- If the base config already has the keys (a hosted aimm locks them), do not add them.
- `search_city` is a postal code, which the user knows: ask for it rather than looking a
  place up. Without one, eBay searches the whole country of `marketplace_id` (`EBAY_US` by
  default; `EBAY_GB`, `EBAY_DE`, ... for other countries), and lists items that ship there.
- eBay allows an application 5,000 calls a day; aimm reads one page of results per search.
""",
    "item": """\
- eBay has many listings of accessories and parts for any product: use precise
  `search_phrases` (brand, model, generation) and `antikeywords` such as `"case"`,
  `"for parts"`, `"box only"` where they fit.
- eBay searches fixed-price listings; set `buying_options = ["fixed_price", "auction"]` if
  the user is fine with auctions (the price of an auction is its current bid).
- Listings ship from anywhere in the country unless `delivery_method = "local_pick_up"`, which
  searches listings to pick up within `radius` of `search_city`.
""",
}


def playbook(name: str) -> str:
    """EBay's addendum to the configure chat's playbook ``name`` ('' if it has none)."""
    return PLAYBOOKS.get(name, "")


def _key(section: Mapping[str, Any], option: str, variable: str) -> tuple[str, str]:
    """A key of the section, or of its environment variable, and where it came from."""
    value = section.get(option)
    if isinstance(value, str) and value:
        return value, f"{option} of the section"
    value = os.environ.get(variable)
    if value:
        return value, variable
    raise ValueError(
        f"There is no eBay {option}: set the environment variable {variable} "
        f'(and {option} = "${{{variable}}}" in the section, or leave {option} out).'
    )


def check_credentials(section: Mapping[str, Any]) -> dict[str, Any]:
    """Whether eBay accepts the section's application keys: gets an application token."""
    app_id, app_from = _key(section, "app_id", "EBAY_APP_ID")
    cert_id, cert_from = _key(section, "cert_id", "EBAY_CERT_ID")
    marketplace_id = str(section.get("marketplace_id") or "EBAY_US").upper()
    if marketplace_id not in DOMAIN:
        raise ValueError(f"marketplace_id must be one of {', '.join(DOMAIN)}.")
    engine = BrowseEngine(app_id, cert_id, marketplace_id)
    try:
        engine.token()
    finally:
        engine.session.close()
    sandbox = "sandbox" in engine.api
    result: dict[str, Any] = {
        "ok": True,
        "keyset": "sandbox" if sandbox else "production",
        "marketplace_id": marketplace_id,
        "keys_from": sorted({app_from, cert_from}),
    }
    if sandbox:
        result["note"] = (
            "These are sandbox keys: aimm searches eBay's sandbox, which has test listings "
            "only. A production keyset finds real listings."
        )
    return result


def configure_tools(provider: str) -> list[dict[str, Any]]:
    """The tools eBay adds to the configure chat, as ``<provider>.<name>``."""
    return [
        {
            "name": "check_credentials",
            "help": (
                "Checks that eBay accepts the keys of the section (app_id and cert_id, or "
                "EBAY_APP_ID and EBAY_CERT_ID) by getting an application token; read-only. "
                "Says whether they are production or sandbox keys."
            ),
            "args": {},
            "run": check_credentials,
        }
    ]
