"""ESPN sonuçlarıyla bu sezonun puan tablosu ve Dixon-Coles (sahte yanıtlarla, ağ gerekmez)."""
import math
import random
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app import demo, espn, main, services

TEAMS = ["Arsenal", "Chelsea", "Liverpool", "Manchester City", "Tottenham Hotspur", "Everton",
         "Brighton & Hove Albion", "Fulham"]


def _pois(rnd, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= L:
            return k
        k += 1


def fake_events(start: date, end: date):
    rnd = random.Random(1)
    strength = {t: 0.6 + 0.12 * i for i, t in enumerate(reversed(TEAMS))}
    out, d, n = [], date(2025, 8, 9), 0
    while d <= date(2026, 11, 30):
        rnd.shuffle(TEAMS)
        for i in range(0, len(TEAMS), 2):
            h, a = TEAMS[i], TEAMS[i + 1]
            n += 1
            if start <= d <= end:
                out.append({"id": str(n), "date": f"{d}T15:00Z", "status": {"type": {"completed": True, "shortDetail": "FT"}},
                            "competitions": [{"competitors": [
                                {"homeAway": "home", "score": str(_pois(rnd, 1.5 * strength[h] / strength[a])), "team": {"displayName": h}},
                                {"homeAway": "away", "score": str(_pois(rnd, 1.1 * strength[a] / strength[h])), "team": {"displayName": a}}]}]})
            else:
                rnd.random()
        d += timedelta(days=7)
    return out


def fake_get(calls):
    def get(slug, dates):
        calls.append(dates)
        a, _, b = dates.partition("-")
        a = datetime.strptime(a, "%Y%m%d").date()
        b = datetime.strptime(b or dates, "%Y%m%d").date()
        season = "2026-06-01" if b >= date(2026, 6, 1) else "2025-06-01"
        return {"events": fake_events(a, b), "leagues": [{"season": {"startDate": season + "T04:00Z"}}]}
    return get


def test_results_cache_and_season(monkeypatch):
    calls = []
    monkeypatch.setattr(espn, "_get", fake_get(calls))
    r = espn.results("soccer_epl", today=date(2026, 12, 1))
    assert r["season_start"] == "2026-06-01"
    assert len(r["matches"]) > 150 and all(isinstance(m["date"], datetime) for m in r["matches"])
    n = len(calls)
    espn.results("soccer_epl", today=date(2026, 12, 1))
    assert len(calls) == n                      # her şey önbellekten
    espn.results("soccer_epl", refresh=True, today=date(2026, 12, 1))
    assert n < len(calls) <= n + 2              # yalnızca son parçalar yenilenir
    assert espn.results("soccer_fifa_world_cup", today=date(2026, 12, 1)) is None


def test_live_league_uses_espn_dc(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ENV", tmp_path / ".env")
    monkeypatch.setattr(services, "CACHE", tmp_path)
    (tmp_path / ".env").write_text("ODDS_API_KEY=abc123456789\nDATA_MODE=canli\n")
    monkeypatch.setattr(espn, "_get", fake_get([]))
    af = []
    monkeypatch.setattr(services, "_af_get", lambda *a, **k: af.append(a) or [])

    def odds(path, **kw):
        ev = demo.demo_events("soccer_epl")
        ev[0]["home_team"], ev[0]["away_team"] = "Arsenal", "Chelsea"
        ev[1]["home_team"], ev[1]["away_team"] = "Liverpool", "Man City"
        return ev
    monkeypatch.setattr(services, "_odds_get", odds)
    r = TestClient(main.app).get("/api/league/soccer_epl").json()
    assert r["stats_source"] == "espn" and r["dc_matches"] >= 2 and not af
    m = next(x for x in r["matches"] if x["home"] == "Arsenal")
    assert m["poisson"]["source"] == "dixon-coles"
    assert any(w["k"] == "Dixon-Coles" for w in m["why"])
    assert r["standings"] and r["standings"][0]["rank"] == 1


def test_espn_down_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "ENV", tmp_path / ".env")
    monkeypatch.setattr(services, "CACHE", tmp_path)
    (tmp_path / ".env").write_text("ODDS_API_KEY=abc123456789\nDATA_MODE=canli\n")
    monkeypatch.setattr(services, "_odds_get", lambda path, **kw: demo.demo_events("soccer_epl"))
    r = TestClient(main.app).get("/api/league/soccer_epl").json()
    assert r["stats_source"] is None and "ESPN" in (r["warning"] or "") or r["matches"]


def test_tune_league_saves_and_applies(tmp_path, monkeypatch):
    from app import tune
    monkeypatch.setattr(tune, "FILE", tmp_path / "lig.json")
    monkeypatch.setattr(espn, "_get", fake_get([]))
    r = tune.tune_league("soccer_epl", today=datetime(2026, 12, 1))
    assert r["n"] >= 60 and r["enough"] and r["xi"] in tune.XIS
    assert r["best"]["ll"] + r["best"]["ll_ou"] <= r["default"]["ll"] + r["default"]["ll_ou"] + 1e-9
    assert tune.get("soccer_epl")["xi"] == r["xi"]

    monkeypatch.setattr(services, "ENV", tmp_path / ".env")
    monkeypatch.setattr(services, "CACHE", tmp_path)
    (tmp_path / ".env").write_text("ODDS_API_KEY=abc123456789\nDATA_MODE=canli\n")
    monkeypatch.setattr(services, "_odds_get", lambda path, **kw: demo.demo_events("soccer_epl"))
    c = TestClient(main.app)
    js = c.get("/api/league/soccer_epl").json()
    assert js["tuning"]["xi"] == r["xi"] and js["criteria"]["fs"] == r["fs"]
    assert c.get("/api/league/soccer_epl?auto=false").json()["tuning"] is None
    assert "soccer_epl" in c.get("/api/tune").json()["saved"]
