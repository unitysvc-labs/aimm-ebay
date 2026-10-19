# aimm-ebay

eBay for [AI Marketplace Monitor](https://github.com/BoPeng/ai-marketplace-monitor) (aimm).

aimm searches eBay for the items you describe, has an AI rate the listings it finds, and
tells you about the good ones. This plugin adds eBay to aimm; it needs no browser.

## Install

```bash
pip install aimm-ebay
```

In aimm's Docker image, eBay is installed already.

## Set up

aimm-ebay searches with eBay's Browse API, using the keys of your own eBay application:

1. Sign up at the [eBay Developers Program](https://developer.ebay.com) and create a
   production keyset.
2. Set its App ID and Cert ID as `EBAY_APP_ID` and `EBAY_CERT_ID`, or in the config:

```toml
[marketplace.ebay]
app_id = "${EBAY_APP_ID}"
cert_id = "${EBAY_CERT_ID}"
search_city = "10001"      # the postal code to search around
# radius = 25              # with delivery_method = "local_pick_up": miles (km outside US/UK)
# marketplace_id = "EBAY_US"
# buying_options = ["fixed_price", "auction"]   # eBay searches fixed-price listings by default

[item.ipad]
search_phrases = "ipad air"
max_price = 300
```

eBay allows 5,000 calls a day for an application. aimm asks for one page of results per
search, newest first, and reads each new listing once.

## Options

| Option | Meaning |
| --- | --- |
| `app_id`, `cert_id` | The keys of your eBay application (`EBAY_APP_ID`, `EBAY_CERT_ID`). |
| `marketplace_id` | The eBay site: `EBAY_US` (default), `EBAY_GB`, `EBAY_DE`, ... |
| `search_city` | Postal codes to search around and to estimate shipping to. |
| `radius` | With `delivery_method = "local_pick_up"`, how far to search for local pickup. |
| `buying_options` | `fixed_price`, `auction`, `best_offer`. |
| `min_price`, `max_price`, `condition`, `date_listed`, `delivery_method`, `sort_by` | As for every aimm marketplace. |

## Using eBay's data

Your use of eBay's API is governed by the
[eBay API License Agreement](https://developer.ebay.com/join/api-license-agreement), which you
accept when you create your keys.

## License

Apache-2.0. AI Marketplace Monitor itself is AGPL-3.0-or-later.
