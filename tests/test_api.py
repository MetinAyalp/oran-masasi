"""Gerçek servis yolunu sahte yanıtlarla dener (ağ gerekmez)."""
import pytest
from fastapi.testclient import TestClient

from app import demo, main, services


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ENV", tmp_path / ".env")
    monkeypatch.setattr(services, "CACHE", tmp_path)
    (tmp_path / ".env").write_text("ODDS_API_KEY=abc123456789\nAPI_FOOTBALL_KEY=xyz987654321\nDATA_MODE=canli\n")
    calls = {"odds": 0, "af": 0}

    def fake_odds(path, **kw):
        calls["odds"] += 1
        if path == "/sports/":
            return [{"key": "soccer_epl", "title": "EPL", "group": "Soccer", "has_outrights": False},
                    {"key": "soccer_fifa_world_cup_winner", "title": "WC", "group": "Soccer", "has_outrights": True},
                    {"key": "soccer_egypt_premier", "title": "Egypt", "group": "Soccer", "has_outrights": False}]
        return demo.demo_events("soccer_epl")

    def fake_af(path, **kw):
        calls["af"] += 1
        if path == "/leagues":
            return [{"seasons": [{"year": 2026, "current": True}]}]
        if path == "/status":
            return {"requests": {"current": 7, "limit_day": 100}, "subscription": {"plan": "Free"}}
        if path == "/injuries":
            return [{"team": {"name": "Arsenal"}, "player": {"name": "Oyuncu X", "type": "Missing Fixture", "reason": "Diz"}}]
        st = demo.demo_standings("soccer_epl")
        for t in st:  # API-Football adları farklı yazar
            t["team"]["name"] = t["team"]["name"].replace("Manchester", "Man").replace(" and Hove Albion", "")
        return [{"league": {"standings": [st]}}]

    monkeypatch.setattr(services, "_odds_get", fake_odds)
    monkeypatch.setattr(services, "_af_get", fake_af)
    return TestClient(main.app), calls


def test_live_path(client):
    c, calls = client
    assert c.get("/api/status").json()["demo"] is False
    lg = c.get("/api/leagues").json()["leagues"]
    assert [l["key"] for l in lg] == ["soccer_epl", "soccer_egypt_premier"]
    r = c.get("/api/league/soccer_epl", params={"injuries": "true"}).json()
    assert r["season"] == 2026 and r["matches"]
    assert sum(m["poisson"]["source"] == "istatistik" for m in r["matches"]) >= len(r["matches"]) - 1
    ars = [m for m in r["matches"] if "Arsenal" in (m["home"], m["away"])]
    if ars:  # sakatlık gerekçesi maçın açıklamasında görünmeli
        assert any("Oyuncu X" in w["t"] for w in ars[0]["why"])
    assert all(any(w["k"] == "Sonuç" for w in m["why"]) for m in r["matches"])
    n = dict(calls)
    c.get("/api/league/soccer_epl")  # önbellekten gelmeli
    assert calls == n


def test_stats_error_falls_back(client, monkeypatch):
    c, _ = client
    def bad(path, **kw):
        raise services.ServiceError("API-Football: Free plans do not have access to this season")
    monkeypatch.setattr(services, "_af_get", bad)
    r = c.get("/api/league/soccer_epl").json()
    assert "oranlardan" in r["warning"]
    assert all(m["poisson"]["source"] == "oran" for m in r["matches"])


def test_settings_masked_key_not_overwritten(client):
    c, _ = client
    s = c.get("/api/status").json()
    c.post("/api/settings", json={"odds_key": s["odds_key"], "regions": "uk"})
    assert services.settings()["odds_key"] == "abc123456789"
    assert services.settings()["regions"] == "uk"


def test_credit_guard(client, monkeypatch):
    c, calls = client
    monkeypatch.setattr(services, "_odds_get", services.__dict__["_odds_get"])  # unused; guard tested directly
    services.QUOTA["odds"] = {"remaining": "40"}
    with pytest.raises(services.ServiceError, match="kredi koruması"):
        services._guard("odds", 50, "The Odds API")
    services.QUOTA["odds"] = {"remaining": "400"}
    services._guard("odds", 50, "The Odds API")


def test_quota_endpoint(client):
    c, calls = client
    before = calls["af"]
    q = c.get("/api/quota", params={"refresh": "true"}).json()
    assert q["quota"]["football"]["remaining"] == "93" and q["quota"]["football"]["limit"] == "100"
    assert q["has"] == {"odds": True, "football": True}


def test_criteria_change_model(client):
    c, calls = client
    base = c.get("/api/league/soccer_epl").json()["matches"]
    n = calls["af"]
    off = c.get("/api/league/soccer_epl", params={"goals": "false", "table": "false", "form": "false"}).json()["matches"]
    assert calls["af"] == n  # kriter değiştirmek yeni istek harcamamalı (önbellek)
    assert all(m["poisson"]["source"] == "oran" and not m["adjusted"] for m in off)
    assert any(abs(a["poisson"]["lambda"][0] - b["poisson"]["lambda"][0]) > 0.01 for a, b in zip(base, off))
    assert all(not any(w["k"] == "Sakatlık" for w in m["why"]) for m in base)  # varsayılan: sakatlık kapalı


def test_saved_mode_spends_nothing(client, monkeypatch, tmp_path):
    c, calls = client
    c.get("/api/league/soccer_epl")            # canlı: veri bir kez çekilir
    c.post("/api/settings", json={"data_mode": "kayitli"})
    n = dict(calls)
    r = c.get("/api/league/soccer_epl", params={"refresh": "true"}).json()
    assert r["offline"] and r["matches"] and calls == n   # kayıtlı: yenile bile istek atmaz
    assert c.get("/api/league/soccer_spain_la_liga").status_code == 409   # hiç çekilmemiş lig
    assert calls == n
    c.get("/api/league/soccer_spain_la_liga", params={"live": "true"})  # bilinçli tek seferlik çekim
    assert calls["odds"] > n["odds"]
    assert c.get("/api/league/soccer_spain_la_liga").status_code == 200
    assert "Kayıtlı" in c.post("/api/settle").json()["errors"][0]
