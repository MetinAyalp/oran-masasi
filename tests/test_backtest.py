from app import backtest
from tests.fdgen import season_csv


def test_parse_and_run(monkeypatch):
    monkeypatch.setattr(backtest, "fetch_csv", lambda div, season: season_csv(season))
    ms = backtest.parse_csv(season_csv("x"))
    assert len(ms) == 306 and ms[0]["odds"]["pin"] and ms[0]["ht"] is not None
    assert ms == sorted(ms, key=lambda m: m["date"])
    r = backtest.run("T1", ["2324", "2425"], weight=0.6)
    assert r["matches"] == 612 and r["predicted"] > 400
    fav = next(s for s in r["strategies"] if s["key"] == "favori")
    assert fav["n"] > 400 and 0.3 < fav["hit"] < 0.75
    for s in r["strategies"]:
        assert s["n"] == 0 or abs(s["profit"]) < s["n"] * 5
    assert r["weights"]["best"] is not None and len(r["weights"]["scan"]) == 11
    tot = sum(b["n"] for b in r["calibration"]["1X2"])
    assert tot == r["predicted"] * 3


def test_no_lookahead(monkeypatch):
    """Bir maçın sonucunu değiştirmek, o maçın kendi tahminini değiştirmemeli."""
    base = season_csv("y")
    lines = base.splitlines()
    k = 200
    parts = lines[k].split(",")
    parts[4], parts[5] = "9", "0"
    changed = "\n".join(lines[:k] + [",".join(parts)] + lines[k + 1:]) + "\n"
    seen = {}
    real = backtest.analyse

    def spy(ev, *a, **kw):
        res = real(ev, *a, **kw)
        seen.setdefault(ev["home_team"] + ev["away_team"] + ev["commence_time"], []).append(res["final"]["h2h"])
        return res
    monkeypatch.setattr(backtest, "analyse", spy)
    for text in (base, changed):
        monkeypatch.setattr(backtest, "fetch_csv", lambda d, s, t=text: t)
        backtest.run("T1", ["2425"])
    target = [v for v in seen.values() if len(v) == 2]
    m = backtest.parse_csv(base)
    key = None
    for mm in m:
        if mm["home"] == parts[2] and mm["away"] == parts[3]:
            key = mm["home"] + mm["away"] + mm["date"].strftime("%Y-%m-%dT12:00:00Z")
    v = seen[key]
    half = len(v) // 2
    assert key in seen and half and v[:half] == v[half:]


def test_endpoint(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app import main, services
    monkeypatch.setattr(services, "ENV", tmp_path / ".env")
    monkeypatch.setattr(backtest, "fetch_csv", lambda div, season: season_csv(season))
    c = TestClient(main.app)
    opt = c.get("/api/backtest/options").json()
    assert opt["leagues"][0]["div"] == "T1" and len(opt["seasons"]) == 6
    r = c.get("/api/backtest", params={"div": "T1", "seasons": "2425", "stake": "pin", "form": "false"}).json()
    assert r["stake"] == "Pinnacle" and r["criteria"]["form"] is False and r["predicted"] > 100
    assert c.get("/api/backtest", params={"div": "XX", "seasons": "2425"}).status_code == 400


def test_upload_csv(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app import main, services
    monkeypatch.setattr(backtest, "FD_CACHE", tmp_path / "fd")
    c = TestClient(main.app)
    r = c.post("/api/backtest/upload", content=season_csv("u").encode("utf-8"))
    assert r.status_code == 200 and r.json()["div"] == "T1" and r.json()["season"] == "2425"
    assert {"div": "T1", "season": "2425"} in backtest.available()
    assert backtest.fetch_csv("T1", "2425").startswith("Div,")        # kayıtlı dosya, ağ yok
    assert c.post("/api/backtest/upload", content=b"a,b\n1,2\n").status_code == 400


def test_api_football_source(monkeypatch, tmp_path):
    from app import services
    monkeypatch.setattr(backtest, "FD_CACHE", tmp_path / "fd")
    calls = []
    ms = backtest.parse_csv(season_csv("af"))
    def fake(path, **kw):
        calls.append(kw)
        return [{"fixture": {"date": m["date"].strftime("%Y-%m-%dT18:00:00+00:00"), "status": {"short": "FT"}},
                 "teams": {"home": {"name": m["home"]}, "away": {"name": m["away"]}},
                 "goals": {"home": m["h"], "away": m["a"]}, "score": {"halftime": {"home": m["ht"][0], "away": m["ht"][1]}}}
                for m in ms]
    monkeypatch.setattr(services, "_af_get", fake)
    r = backtest.run("T1", ["2324"], source="af")
    assert {"league": 203, "season": 2023} in calls and {"league": 203, "season": 2022} in calls  # 2022 ısınma
    assert r["model"]["n"] > 200 and 0.3 < r["model"]["acc"] < 0.8
    assert all(s["n"] == 0 for s in r["strategies"])      # oran yok: kâr hesaplanmaz
    n = len(calls)
    backtest.run("T1", ["2324"], source="af")
    assert len(calls) == n                                  # bitmiş sezonlar bir kez indirilir



def test_dixon_coles_beats_season_average(monkeypatch):
    """Önceki sezonu da kullanan Dixon-Coles, yalnızca sezon ortalamasına bakan modelden iyi tahmin etmeli."""
    from datetime import date
    monkeypatch.setattr(backtest, "fetch_csv", lambda div, season: season_csv(
        "same-league", results=season, start=date(2000 + int(season[:2]), 8, 10)))
    r = backtest.run("T1", ["2425"], source="fd")
    b, d = r["compare"]["basit"], r["compare"]["dc"]
    assert b["n"] == d["n"] > 200
    assert d["logloss"] < b["logloss"]
    assert r["warmup_season"] == "2324" and r["model_key"] == "dc"
