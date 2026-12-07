"""The App ID and Cert ID never show in errors, logs or reprs: whoever reads those (a web UI,
a chat, a log file) may not be the one whose keys they are."""

from __future__ import annotations

from typing import Any

import pytest
from test_browse import TOKEN, FakeResponse, FakeSession

from aimm_ebay import BrowseEngine, EbayAuthError, EbayError, EbaySearch
from aimm_ebay.config import EbayItemConfig, EbayMarketplaceConfig

APP_ID = "owner-aimm-PRD-0123456789"
CERT_ID = "PRD-cert-9876543210"
ECHO = f"client {APP_ID} sent {CERT_ID}"


def refused(*responses: FakeResponse) -> str:
    engine = BrowseEngine(APP_ID, CERT_ID, session=FakeSession(*responses))
    with pytest.raises(EbayError) as caught:
        engine.search(EbaySearch("x"))
    return str(caught.value)


def assert_no_ids(text: str) -> None:
    assert APP_ID not in text and CERT_ID not in text


def test_a_refused_token_does_not_repeat_the_ids_ebay_echoes() -> None:
    message = refused(FakeResponse(401, {"error": "invalid_client", "error_description": ECHO}))
    assert_no_ids(message)
    assert "client <App ID> sent <Cert ID>" in message


@pytest.mark.parametrize("status", [400, 500])
def test_an_api_error_does_not_repeat_the_ids(status: int) -> None:
    message = refused(TOKEN, FakeResponse(status, {"errors": [{"longMessage": ECHO}]}))
    assert_no_ids(message)
    assert f"HTTP {status}" in message


def test_a_refused_application_token_does_not_repeat_the_ids() -> None:
    denied = FakeResponse(401, {"errors": [{"message": ECHO}]})
    with pytest.raises(EbayAuthError) as caught:
        BrowseEngine(APP_ID, CERT_ID, session=FakeSession(TOKEN, denied, TOKEN, denied)).search(
            EbaySearch("x")
        )
    assert_no_ids(str(caught.value))


def test_an_error_without_a_message_is_not_printed_whole_with_the_ids() -> None:
    assert_no_ids(refused(TOKEN, FakeResponse(400, {"errors": [{"parameters": [APP_ID]}]})))


def test_the_ids_are_not_in_the_repr_of_the_section() -> None:
    config = EbayMarketplaceConfig(name="ebay", app_id=APP_ID, cert_id=CERT_ID)
    assert_no_ids(repr(config))


@pytest.mark.parametrize(
    "options",
    [{"search_city": CERT_ID}, {"date_listed": CERT_ID}, {"date_listed": 5000123}],
)
def test_an_invalid_option_is_not_quoted(options: dict[str, Any]) -> None:
    # a value may be "${EBAY_CERT_ID}", which aimm has replaced by the key when it is checked
    with pytest.raises(ValueError) as caught:
        EbayItemConfig(name="x", search_phrases=["y"], **options)
    message = str(caught.value)
    assert str(next(iter(options.values()))) not in message
