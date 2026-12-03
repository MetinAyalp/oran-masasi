from app import demo
from app.leagues import make_matcher, norm
from app.model import analyse, fair_probs, implied_lambdas, league_profile, matrix_markets, score_matrix


def test_fair_probs_sum_to_one():
    p = fair_probs([2.0, 3.4, 3.8])
    assert abs(sum(p) - 1) < 1e-9 and p[0] > p[1] > p[2]


def test_matrix_markets_consistent():
    mk = matrix_markets(score_matrix(1.6, 1.1))
    assert abs(sum(mk["h2h"]) - 1) < 1e-9
    assert mk["h2h"][0] > mk["h2h"][2]
    assert 0.4 < mk["over"] < 0.65


def test_implied_lambdas_recover_truth():
    mk = matrix_markets(score_matrix(1.8, 0.9))
    lh, la = implied_lambdas(mk["h2h"], mk["over"])
    assert abs(lh - 1.8) < 0.2 and abs(la - 0.9) < 0.2


def test_name_matching():
    rows = [{"team": {"name": n}} for n in ["Manchester United", "Fenerbahçe", "Atalanta", "Bayern München"]]
    m = make_matcher(rows)
    assert m("Man United")["team"]["name"] == "Manchester United"
    assert m("Fenerbahce")["team"]["name"] == "Fenerbahçe"
    assert m("Atalanta BC")["team"]["name"] == "Atalanta"
    assert m("Bayern Munich")["team"]["name"] == "Bayern München"
    assert m("Real Madrid") is None
    assert norm("FC Barcelona") == "barcelona"


def test_full_demo_league():
    key = "soccer_epl"
    st = demo.demo_standings(key)
    prof = league_profile(st)
    res = [analyse(e, {"ok": 1}, prof, make_matcher(st)) for e in demo.demo_events(key)]
    assert res and all(r["poisson"]["source"] == "istatistik" for r in res)
    for r in res:
        assert abs(sum(r["final"]["h2h"]) - 1) < 1e-6
        assert r["suggestion"]["prob"] > 0


def test_odds_only_path():
    e = demo.demo_events("soccer_epl")[0]
    r = analyse(e, None, None, None)
    assert r["poisson"]["source"] == "oran" and r["weight_market"] == 1.0


def test_halftime_markets():
    from app.model import halftime_markets
    ht = halftime_markets(1.6, 1.0)
    assert abs(sum(ht["htft"].values()) - 1) < 1e-6 and len(ht["htft"]) == 9
    full = matrix_markets(score_matrix(1.6, 1.0))["h2h"]
    ms1 = sum(v for k, v in ht["htft"].items() if k.endswith("/1"))
    assert abs(ms1 - full[0]) < 0.01  # iki yarının toplamı tam maç sonucunu vermeli
    assert 0.6 < ht["ht_over05"] < 0.8 and ht["ht_over15"] < ht["ht_over05"]


def test_adjustments_direction():
    from app.model import adjustments
    def team(form, pts, played=10):
        return {"form": form, "points": pts, "all": {"played": played}}
    mh, ma, _ = adjustments(team("WWWWW", 25), team("LLLLL", 5), [], [{"type": "Missing Fixture"}] * 3)
    assert mh > 1 and ma < 1  # formda, puanı yüksek ve eksiksiz takım avantajlı


def test_shin_and_sharp_weighting():
    from app.model import fair_probs, market_summary
    pr = [1.40, 4.50, 8.00]
    sh, pp = fair_probs(pr), fair_probs(pr, "oran")
    assert abs(sum(sh) - 1) < 1e-9 and sh[0] > pp[0] and sh[2] < pp[2]   # kâr payı daha çok sürprize yüklenir
    assert fair_probs([2.0, 2.0]) == [0.5, 0.5]
    ev = {"home_team": "A", "away_team": "B", "bookmakers": [
        {"title": "Pinnacle", "markets": [{"key": "h2h", "outcomes": [
            {"name": "A", "price": 2.0}, {"name": "Draw", "price": 3.4}, {"name": "B", "price": 4.2}]}]},
        {"title": "X Bet", "markets": [{"key": "h2h", "outcomes": [
            {"name": "A", "price": 2.4}, {"name": "Draw", "price": 3.2}, {"name": "B", "price": 3.0}]}]}]}
    m = market_summary(ev)["h2h"]
    pin = fair_probs([2.0, 3.4, 4.2])[0]
    other = fair_probs([2.4, 3.2, 3.0])[0]
    assert m["sharp"] == "Pinnacle" and abs(m["fair"][0] - (4 * pin + other) / 5) < 1e-9


def test_strict_daily_requires_agreement():
    from app import demo
    from app.model import analyse, daily_picks
    lg = {"name": "Demo", "key": "soccer_epl"}
    rows = []
    for e in demo.demo_events("soccer_epl"):
        m = analyse(e, None, None, None, 0.6, None, None, dc=(1.6, 1.0, -0.05))
        rows.append((lg, m))
    loose = daily_picks(rows, strict=False)
    strict = daily_picks(rows, strict=True)
    for t in ("güvenli", "orta"):
        for it in strict[t]["items"]:
            p = it["pick"]
            assert p["source"] != "oran"
            if p["model_p"] is not None:
                assert p["agree"] and min(p["model_p"], p["market_p"]) >= 0.45
    assert sum(len(t["items"]) for t in strict.values()) <= sum(len(t["items"]) for t in loose.values())
    oran_only = [(lg, analyse(e, None, None, None, 0.6)) for e in demo.demo_events("soccer_epl")]
    assert all(not t["items"] for t in daily_picks(oran_only, strict=True).values())
