import pytest
from fastapi.testclient import TestClient

from app import main, services, store
from app.store import settle_one


@pytest.mark.parametrize("code,h,a,ht,exp", [
    ("1", 2, 1, None, "kazandı"), ("X", 2, 1, None, "kaybetti"), ("2", 0, 3, None, "kazandı"),
    ("1X", 1, 1, None, "kazandı"), ("12", 1, 1, None, "kaybetti"),
    ("Ü2.5", 2, 1, None, "kazandı"), ("A2.5", 2, 1, None, "kaybetti"), ("Ü3.0", 2, 1, None, "iade"),
    ("KG+", 1, 1, None, "kazandı"), ("KG-", 1, 0, None, "kazandı"),
    ("KS:2-1", 2, 1, None, "kazandı"), ("KS:1-0", 2, 1, None, "kaybetti"),
    ("İYMS:X/1", 2, 1, (1, 1), "kazandı"), ("İYMS:1/1", 2, 1, (1, 1), "kaybetti"), ("İYMS:1/1", 2, 1, None, None),
    ("İY0.5Ü", 2, 1, (0, 0), "kaybetti"), ("İY1.5Ü", 2, 1, (1, 1), "kazandı"),
])
def test_settle_rules(code, h, a, ht, exp):
    assert settle_one(code, h, a, ht) == exp


@pytest.fixture
def demo_client(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ENV", tmp_path / ".env")
    monkeypatch.setattr(services, "CACHE", tmp_path)
    monkeypatch.setattr(store, "DATA", tmp_path)
    return TestClient(main.app)


def test_demo_daily_and_history(demo_client):
    c = demo_client
    d = c.get("/api/daily", params={"keys": "soccer_epl,soccer_turkey_super_league"}).json()
    items = [i for t in d["tiers"].values() for i in t["items"]]
    assert items and d["saved"] == len(items)
    assert c.get("/api/daily", params={"keys": "soccer_epl,soccer_turkey_super_league"}).json()["saved"] == 0
    for t in d["tiers"].values():
        lo, hi = t["range"]
        for i in t["items"]:
            o = i["pick"]["price"] or i["pick"]["fair"]
            assert lo <= o <= hi
    h = c.get("/api/history").json()
    assert h["total"]["n"] > 30 and h["pending"] == len(items)
    assert h["curve"] and set(h["by_tier"]) <= {"güvenli", "orta", "yüksek"}
    assert c.get("/api/extra/soccer_epl/x", params={"home": "A", "away": "B", "kickoff": "2026-12-05T12:00:00Z"}).json()["demo"]


def test_daily_iddaa_mode(demo_client):
    d = demo_client.get("/api/daily", params={"keys": "soccer_epl", "foreign": "false", "record": "false"}).json()
    items = [i for t in d["tiers"].values() for i in t["items"]]
    assert items and all(i["pick"]["price"] is None and i["pick"]["edge"] is None for i in items)
