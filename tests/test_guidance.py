"""What eBay tells the configure chat: option help, playbooks and ebay.check_credentials."""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

import pytest
from test_browse import TOKEN, FakeResponse, FakeSession

from aimm_ebay import EbayAuthError, EbayMarketplace, guidance


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("AIMM_HOME", str(tmp_path / ".ai-marketplace-monitor"))
    monkeypatch.delenv("EBAY_APP_ID", raising=False)
    monkeypatch.delenv("EBAY_CERT_ID", raising=False)


def _fake_ebay(monkeypatch: pytest.MonkeyPatch, *responses: FakeResponse) -> FakeSession:
    session = FakeSession(*responses)
    session.close = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setattr("aimm_ebay.browse.requests.Session", lambda: session)
    return session


def _tool(name: str) -> Any:
    tools = {t["name"]: t for t in EbayMarketplace.configure_tools("ebay")}
    return tools[name]


def test_the_marketplace_offers_check_credentials_without_confirmation() -> None:
    tool = _tool("check_credentials")
    assert tool["args"] == {}
    assert not tool.get("confirm")
    assert callable(tool["run"])


def test_check_credentials_gets_a_token_with_the_section_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _fake_ebay(monkeypatch, TOKEN)
    result = _tool("check_credentials")["run"](
        {"app_id": "me-aimm-PRD-1", "cert_id": "secret", "marketplace_id": "ebay_gb"}
    )
    assert result == {
        "ok": True,
        "keyset": "production",
        "marketplace_id": "EBAY_GB",
        "keys_from": ["app_id of the section", "cert_id of the section"],
    }
    (call,) = session.calls
    assert call["url"] == "https://api.ebay.com/identity/v1/oauth2/token"
    assert call["auth"] == ("me-aimm-PRD-1", "secret")


def test_check_credentials_falls_back_to_the_environment_and_notes_sandbox_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EBAY_APP_ID", "me-aimm-SBX-1")
    monkeypatch.setenv("EBAY_CERT_ID", "secret")
    session = _fake_ebay(monkeypatch, TOKEN)
    # an unset ${VAR} reference reaches the tool as None
    result = guidance.check_credentials({"app_id": None})
    assert result["keyset"] == "sandbox"
    assert result["keys_from"] == ["EBAY_APP_ID", "EBAY_CERT_ID"]
    assert "sandbox" in result["note"]
    assert session.calls[0]["url"].startswith("https://api.sandbox.ebay.com/")


def test_check_credentials_without_keys_says_which_variable_to_set() -> None:
    with pytest.raises(ValueError, match="EBAY_APP_ID"):
        guidance.check_credentials({})


def test_check_credentials_refuses_an_unknown_site(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="marketplace_id"):
        guidance.check_credentials({"app_id": "a", "cert_id": "b", "marketplace_id": "EBAY_XX"})


def test_check_credentials_reports_refused_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_ebay(monkeypatch, FakeResponse(401, {"error": "invalid_client"}))
    with pytest.raises(EbayAuthError, match="invalid_client"):
        guidance.check_credentials({"app_id": "a", "cert_id": "b"})


def test_playbooks_and_option_help() -> None:
    assert "ebay.check_credentials" in EbayMarketplace.playbook("marketplace")
    assert "EBAY_APP_ID" in EbayMarketplace.playbook("marketplace")
    assert "antikeywords" in EbayMarketplace.playbook("item")
    assert EbayMarketplace.playbook("notification") == ""
    hints = EbayMarketplace.option_help()
    assert hints["cert_id"]["secret"] is True
    assert "EBAY_DE" in hints["marketplace_id"]["format"]
    assert "postal code" in hints["search_city"]


async def test_the_configure_chat_runs_check_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure = pytest.importorskip("aimm_configure")
    monkeypatch.setenv("EBAY_APP_ID", "me-aimm-PRD-1")
    monkeypatch.setenv("EBAY_CERT_ID", "the-cert-id")
    _fake_ebay(monkeypatch, TOKEN)
    path = tmp_path / "config.toml"
    path.write_text(
        textwrap.dedent(
            """\
            [marketplace.ebay]
            app_id = "${EBAY_APP_ID}"
            cert_id = "${EBAY_CERT_ID}"
            search_city = "77002"
            """
        ),
        encoding="utf-8",
    )
    tools = configure.ConfigTools(path)
    assert "ebay.check_credentials" in tools.plugin_tools
    result = await tools.call("ebay.check_credentials", {})
    assert result["tool"] == "ebay.check_credentials"
    assert result["ok"] is True
    assert result["keyset"] == "production"
    # a key that eBay's error repeats is taken out of the message
    _fake_ebay(monkeypatch, FakeResponse(401, {"error_description": "bad the-cert-id"}))
    error = await tools.call("ebay.check_credentials", {})
    assert "the-cert-id" not in error["error"]
