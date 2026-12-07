# aimm-ebay

eBay for [AI Marketplace Monitor](https://github.com/BoPeng/aimm-core) (aimm).

aimm searches eBay for the items you describe, has an AI rate the listings it finds, and
tells you about the good ones. This plugin adds eBay to aimm; it needs no browser.

## Install

```bash
pip install aimm-ebay
```

## Set up

aimm-ebay searches with eBay's Browse API, using the keys of your own eBay application:

1. Sign up at the [eBay Developers Program](https://developer.ebay.com) and create a
   production keyset.
2. Set its App ID and Cert ID as `EBAY_APP_ID` and `EBAY_CERT_ID`, or in the config:

```toml
[marketplace.ebay]
app_id = "${EBAY_APP_ID}"
cert_id = "${EBAY_CERT_ID}"
# search_city = "10001"    # a postal code to search around; without one, all of the US
# radius = 25              # with delivery_method = "local_pick_up": miles (km outside US/UK)
# marketplace_id = "EBAY_US"
# buying_options = ["fixed_price", "auction"]   # eBay searches fixed-price listings by default

[item.ipad]
search_phrases = "ipad air"
max_price = 300
```

eBay allows 5,000 calls a day for an application. aimm asks for one page of results per
search, newest first, and reads each new listing once.

## Hosted

In a hosted aimm (one engine for many users), the deployment's base config holds the keys,
e.g. `app_id = "${EBAY_APP_ID}"` in its `[marketplace.ebay]`, and locks them so that a user's
file cannot set or change them:

```toml
[monitor]
locked_keys = ["marketplace.*.app_id", "marketplace.*.cert_id"]
```

Users may still refine the section, e.g. with their own `search_city`. Identical searches of
several users are made once, and every section that uses the same keys shares one daily quota.

To stretch that quota, set `AIMM_EBAY_MIN_SEARCH_INTERVAL` (e.g. `10m`) in aimm's environment.
A config whose `search_interval` or `start_at` would search eBay more often is then refused.
"Search now" is not limited. The configure chat
(aimm-configure) is told the minimum and cannot set anything shorter.

## What aimm does with eBay's data

The plugin tells aimm's engine how eBay's data may be used, and the engine enforces it:

- **Quota:** 5,000 calls a day per application (search pages and listings), shared by every
  section with the same `app_id`. Searches slow down as it runs low and wait for the next day
  (UTC) once it is used up.
- **Freshness and retention:** a listing is read again before it is used if its details are
  more than six hours old; listings, sellers and the decisions about them are kept for 30
  days, and a listing that sold or ended is deleted.
- **Messages:** eBay listings are sent in messages of their own, never mixed with other
  marketplaces'.

## Options

| Option | Meaning |
| --- | --- |
| `app_id`, `cert_id` | The keys of your eBay application (`EBAY_APP_ID`, `EBAY_CERT_ID`). |
| `marketplace_id` | The eBay site: `EBAY_US` (default), `EBAY_GB`, `EBAY_DE`, ... |
| `search_city` | Postal codes to search around and to estimate shipping to; without one, the whole country. |
| `radius` | With `delivery_method = "local_pick_up"`, how far to search for local pickup. |
| `buying_options` | `fixed_price`, `auction`, `best_offer`. |
| `min_price`, `max_price` | As for every aimm marketplace. |
| `condition` | `new`, `used_like_new`, `used_good` or `used_fair`, one or more. |
| `date_listed` | Listed in the last `1`, `7` or `30` days (or `"Last 7 days"`, ...); two values: the first search, then later ones. |
| `delivery_method` | `local_pick_up`, `shipping` or `all`; two values as for `date_listed`. |
| `sort_by` | `new`, `price_ascend`, `price_descend`, `distance_ascend` or `suggested`. |

## The configure chat

With [aimm-configure](https://github.com/BoPeng/aimm-configure) installed, the chat
knows eBay's options and how to get the keys, and has a tool:

- `ebay.check_credentials`: gets an application token with the section's keys (or
  `EBAY_APP_ID` and `EBAY_CERT_ID`) to check that eBay accepts them, and says whether they
  are production or sandbox keys. It reads nothing else and changes nothing.

## Using eBay's data

Your use of eBay's API is governed by the
[eBay API License Agreement](https://developer.ebay.com/join/api-license-agreement), which you
accept when you create your keys.

## License

Apache-2.0. AI Marketplace Monitor itself is AGPL-3.0-or-later.
