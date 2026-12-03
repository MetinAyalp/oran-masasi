from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import main, services, store


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ENV", tmp_path / ".env")
    monkeypatch.setattr(services, "CACHE", tmp_path)
    monkeypatch.setattr(store, "DATA", tmp_path)
    return TestClient(main.app)


def item(eid, code="1", price=1.8, hours=24):
    k = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    return {"event_id": eid, "sport_key": "soccer_epl", "league": "Premier Lig", "home": f"Ev {eid}", "away": f"Dep {eid}",
            "kickoff": k, "market": "1X2", "code": code, "label": "Ev sahibi", "prob": 0.55, "price": price, "fair": 1.82}


def test_multi_coupon_flow(c):
    a = c.post("/api/coupons", json={}).json()["created"]
    b = c.post("/api/coupons", json={"name": "Hafta sonu"}).json()["created"]
    assert c.post(f"/api/coupons/{a}/items", json=item("e1")).status_code == 200
    assert c.post(f"/api/coupons/{a}/items", json=item("e1", "X")).status_code == 409   # aynı maç ikinci kez yok
    c.post(f"/api/coupons/{a}/items", json=item("e2", price=2.1))
    c.post(f"/api/coupons/{b}/items", json=item("e1", "2"))                             # başka kuponda olabilir
    cps = {x["id"]: x for x in c.get("/api/coupons").json()["coupons"]}
    assert len(cps[a]["items"]) == 2 and cps[b]["name"] == "Hafta sonu"
    iid = cps[a]["items"][0]["id"]
    c.patch(f"/api/coupon-items/{iid}", json={"mac_kodu": "123", "mbs": 2, "price": 1.75})
    assert c.patch(f"/api/coupons/{a}", json={"status": "oynandi"}).status_code == 400  # tutar yok
    r = c.patch(f"/api/coupons/{a}", json={"status": "oynandi", "stake": 50, "iddaa_no": "ABC12"})
    assert r.status_code == 200
    assert c.post(f"/api/coupons/{a}/items", json=item("e3")).status_code == 400        # oynanmış kupon kilitli
    # sonuçlandırma
    store.use(True)
    its = store.pending_items()
    assert {i["event_id"] for i in its} == {"e1", "e2"}
    for i in its:
        store.item_result(i["id"], "kazandı", "2-0")
    store.refresh_coupon_states()
    cp = store.coupon_get(a)
    assert cp["status"] == "kazandi" and cp["payout"] == pytest.approx(50 * 1.75 * 2.1, rel=1e-3)
    s = c.get("/api/coupons").json()["summary"]
    assert s["won"] == 1 and s["profit"] == pytest.approx(cp["payout"] - 50, rel=1e-3)


def test_started_match_blocks_play(c):
    a = c.post("/api/coupons", json={}).json()["created"]
    c.post(f"/api/coupons/{a}/items", json=item("old", hours=-1))
    r = c.patch(f"/api/coupons/{a}", json={"status": "oynandi", "stake": 10})
    assert r.status_code == 400 and "başlamış" in r.json()["detail"]


def test_lost_coupon(c):
    a = c.post("/api/coupons", json={}).json()["created"]
    c.post(f"/api/coupons/{a}/items", json=item("x1"))
    c.post(f"/api/coupons/{a}/items", json=item("x2"))
    c.patch(f"/api/coupons/{a}", json={"status": "oynandi", "stake": 20})
    store.use(True)
    its = store.pending_items()
    store.item_result(its[0]["id"], "kaybetti", "0-1")
    store.refresh_coupon_states()
    assert store.coupon_get(a)["status"] == "kaybetti"
