"""eBay through aimm's engine: one tenant, its searches against a fake Browse API."""

from __future__ import annotations

from typing import Any, Dict

import pytest
from ai_marketplace_monitor.engine import Engine, EngineOptions, MemorySource
from ai_marketplace_monitor.engine.pipeline import check_status
from ai_marketplace_monitor.evaluations import NOTIFIED, SOLD, iter_evaluations
from ai_marketplace_monitor.listing import Listing
from ai_marketplace_monitor.testing import DemoAI, DemoChannel, MemoryStore, install_demo_providers

from aimm_ebay import EbayMarketplace
from aimm_ebay.testing import FakeBrowseAPI, summary

FAST: Dict[str, Any] = {
    "poll_interval": 0,
    "notify_settle": 0.005,
    "retry_delay": 0.005,
    "idle_wait": 0.02,
}

# the deployment's base: eBay with its keys and no location (nationwide), and the demo AI and
# channel in place of a real AI service and messenger
BASE: Dict[str, Any] = {
    "monitor": {
        "tenant_sections": ["item", "marketplace", "notification", "user"],
        "locked_keys": ["marketplace.*.app_id", "marketplace.*.cert_id"],
    },
    "marketplace": {"ebay": {"app_id": "app-1", "cert_id": "cert-1"}},
    "ai": {"demo": {}},
    "notification": {"phone": {"type": "demo", "demo_token": "t"}},
}
TENANT = {"item": {"ipad": {"search_phrases": "ipad air", "max_price": 300}}}
# who the user is: in the tenant's own file
USER = {"user": {"demo_chat": "alice"}}


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeBrowseAPI:
    install_demo_providers(monkeypatch)
    monkeypatch.delenv("EBAY_APP_ID", raising=False)
    monkeypatch.delenv("EBAY_CERT_ID", raising=False)
    fake = FakeBrowseAPI("app-1", "cert-1")
    fake.add(
        "ipad air",
        summary("123456789012", "iPad Air 5th gen 64GB", 250),
        summary("223456789012", "iPad Air 4th gen", 180, seller="tablets"),
    )
    fake.install(monkeypatch)
    return fake


def engine_of(tenant: Dict[str, Any]) -> Engine:
    source = MemorySource(BASE)
    source.set("alice", {**tenant, **USER})
    return Engine(source, EngineOptions(**FAST), store=MemoryStore())


async def test_a_tenant_searches_ebay_through_the_engine(api: FakeBrowseAPI) -> None:
    engine = engine_of(TENANT)
    await engine.start()
    await engine.drain()
    assert engine.errors == {}
    # one search, nationwide (no postal code), and each listing read once
    assert api.count("search") == 1 and api.count("item") == 2
    [query] = api.searches
    assert "deliveryCountry:US" in query["filter"] and "price:[..300]" in query["filter"]
    # rated by the AI, decided, and sent to the tenant's user in one eBay-only message
    [ai] = engine.instances(DemoAI)
    assert len(ai.requests) == 2
    tenant = engine.tenants["alice"]
    records = {r.id: r for r in iter_evaluations(tenant.store)}
    assert {r.stage for r in records.values()} == {NOTIFIED}
    assert DemoChannel.sent_to == [("alice", "Found 2 new ipads from ebay")]
    # the calls count toward the application's daily quota
    [marketplace] = engine.instances(EbayMarketplace)
    quota = engine.quota_of(tenant.marketplaces["ebay"])
    assert quota is not None and quota.key == "ebay:app-1"
    assert engine.quotas.used(quota, "ebay", engine.clock.time()) == 3
    # details are kept in the shared area, under eBay's data policy
    details = Listing.from_cache("https://www.ebay.com/itm/123456789012", marketplace.store)
    assert details is not None and details.description.startswith("Works great.")

    # a listing that is gone is marked sold
    api.items.pop("223456789012")
    assert await check_status(engine, tenant) == 2
    states = {r.id: r.state for r in iter_evaluations(tenant.store)}
    assert states["223456789012"] == SOLD and states["123456789012"] != SOLD
    await engine.stop()


async def test_a_tenant_cannot_set_the_deployments_ebay_keys(api: FakeBrowseAPI) -> None:
    # the Cert ID is a secret: never in a tenant's file
    engine = engine_of({**TENANT, "marketplace": {"ebay": {"cert_id": "mine"}}})
    engine.open()
    assert "alice" not in engine.tenants
    assert "marketplace.ebay.cert_id, a secret" in engine.errors["alice"][1]
    engine.close()
    # the App ID is not, but the deployment locks it
    engine = engine_of({**TENANT, "marketplace": {"ebay": {"app_id": "mine"}}})
    engine.open()
    assert "marketplace.ebay.app_id, which the base config locks" in engine.errors["alice"][1]
    engine.close()


async def test_a_tenant_may_search_around_its_own_postal_code(api: FakeBrowseAPI) -> None:
    tenant = {
        **TENANT,
        "marketplace": {"ebay": {"search_city": "77002", "delivery_method": "local_pick_up"}},
    }
    engine = engine_of(tenant)
    await engine.start()
    await engine.drain()
    [query] = api.searches
    assert "pickupPostalCode:77002" in query["filter"]
    await engine.stop()
