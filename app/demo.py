"""API anahtarı yokken arayüzü denemek için gerçekçi örnek veri üretir (gerçek oran değildir)."""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from .model import fair_probs, matrix_markets, score_matrix

DEMO_LEAGUES = {
    "soccer_turkey_super_league": ("Turkey - Super League", [
        "Galatasaray", "Fenerbahce", "Besiktas", "Trabzonspor", "Basaksehir", "Samsunspor", "Goztepe",
        "Eyupspor", "Kasimpasa", "Antalyaspor", "Konyaspor", "Alanyaspor", "Rizespor", "Kayserispor",
        "Gaziantep FK", "Kocaelispor", "Genclerbirligi", "Karagumruk"]),
    "soccer_epl": ("EPL", [
        "Arsenal", "Manchester City", "Liverpool", "Chelsea", "Aston Villa", "Newcastle United",
        "Tottenham Hotspur", "Manchester United", "Brighton and Hove Albion", "Crystal Palace",
        "Brentford", "Fulham", "Bournemouth", "Nottingham Forest", "Everton", "West Ham United",
        "Wolverhampton Wanderers", "Leeds United", "Sunderland", "Burnley"]),
    "soccer_spain_la_liga": ("La Liga - Spain", [
        "Real Madrid", "Barcelona", "Atletico Madrid", "Athletic Bilbao", "Villarreal", "Real Betis",
        "Real Sociedad", "Girona", "Sevilla", "Valencia", "Celta Vigo", "Osasuna", "Getafe",
        "Rayo Vallecano", "Mallorca", "Espanyol", "Alaves", "Elche", "Levante", "Real Oviedo"]),
    "soccer_italy_serie_a": ("Serie A - Italy", [
        "Inter Milan", "Napoli", "Juventus", "AC Milan", "Atalanta BC", "AS Roma", "Lazio", "Bologna",
        "Fiorentina", "Como", "Torino", "Udinese", "Genoa", "Cagliari", "Parma", "Lecce", "Sassuolo",
        "Verona", "Cremonese", "Pisa"]),
    "soccer_germany_bundesliga": ("Bundesliga - Germany", [
        "Bayern Munich", "Borussia Dortmund", "Bayer Leverkusen", "RB Leipzig", "VfB Stuttgart",
        "Eintracht Frankfurt", "SC Freiburg", "VfL Wolfsburg", "Borussia Monchengladbach",
        "Werder Bremen", "Mainz 05", "Union Berlin", "FC Augsburg", "TSG Hoffenheim", "1. FC Koln",
        "Hamburger SV", "FC St. Pauli", "1. FC Heidenheim"]),
}

BOOKS = ["Pinnacle", "Bet365", "Unibet", "William Hill", "Betfair", "1xBet", "Marathon Bet", "Betsson"]
LEAGUE_GOALS = {"soccer_turkey_super_league": (1.55, 1.2), "soccer_epl": (1.55, 1.25),
                "soccer_spain_la_liga": (1.45, 1.1), "soccer_italy_serie_a": (1.45, 1.15),
                "soccer_germany_bundesliga": (1.75, 1.4)}


def _strengths(key: str, teams: list[str]):
    rnd = random.Random(key)
    n = len(teams)
    out = {}
    for i, t in enumerate(teams):
        q = 1 - i / (n - 1)  # sıralama gücü
        out[t] = (0.65 + 0.8 * q + rnd.uniform(-0.12, 0.12), 1.35 - 0.7 * q + rnd.uniform(-0.12, 0.12))
    return out


def _pois_draw(rnd, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= L:
            return k
        k += 1


def demo_standings(key: str):
    if key not in DEMO_LEAGUES:
        return []
    _, teams = DEMO_LEAGUES[key]
    st = _strengths(key, teams)
    H, A = LEAGUE_GOALS[key]
    rnd = random.Random(key + "season")
    rows = {t: {"team": {"name": t}, "all": {"played": 0, "win": 0, "draw": 0, "lose": 0, "goals": {"for": 0, "against": 0}},
                "home": {"played": 0, "goals": {"for": 0, "against": 0}},
                "away": {"played": 0, "goals": {"for": 0, "against": 0}}, "points": 0, "form": ""} for t in teams}
    rounds = 22
    for r in range(rounds):
        order = teams[:]
        random.Random(f"{key}{r}").shuffle(order)
        for i in range(0, len(order) - 1, 2):
            h, a = order[i], order[i + 1]
            gh = _pois_draw(rnd, st[h][0] * st[a][1] * H)
            ga = _pois_draw(rnd, st[a][0] * st[h][1] * A)
            for t, gf, gaa, side in ((h, gh, ga, "home"), (a, ga, gh, "away")):
                R = rows[t]
                R[side]["played"] += 1
                R[side]["goals"]["for"] += gf
                R[side]["goals"]["against"] += gaa
                R["all"]["played"] += 1
                R["all"]["goals"]["for"] += gf
                R["all"]["goals"]["against"] += gaa
                res = "W" if gf > gaa else "D" if gf == gaa else "L"
                R["all"]["win" if res == "W" else "draw" if res == "D" else "lose"] += 1
                R["points"] += 3 if res == "W" else 1 if res == "D" else 0
                R["form"] = (R["form"] + res)[-5:]
    ordered = sorted(rows.values(), key=lambda x: (-x["points"], -(x["all"]["goals"]["for"] - x["all"]["goals"]["against"])))
    for i, r in enumerate(ordered, 1):
        r["rank"] = i
        r["goalsDiff"] = r["all"]["goals"]["for"] - r["all"]["goals"]["against"]
    return ordered


def demo_sports():
    return [{"key": k, "title": v[0], "group": "Soccer"} for k, v in DEMO_LEAGUES.items()]


def demo_events(key: str, base: datetime | None = None, spread_days: bool = True):
    title, teams = DEMO_LEAGUES[key]
    st = _strengths(key, teams)
    H, A = LEAGUE_GOALS[key]
    today = (base or datetime.now(timezone.utc)).replace(hour=12 if base else datetime.now(timezone.utc).hour,
                                                         minute=0, second=0, microsecond=0)
    rnd = random.Random(key + today.strftime("%Y%m%d"))
    order = teams[:]
    rnd.shuffle(order)
    events = []
    for i in range(0, len(order) - 1, 2):
        h, a = order[i], order[i + 1]
        lh, la = st[h][0] * st[a][1] * H, st[a][0] * st[h][1] * A
        mk = matrix_markets(score_matrix(lh, la))
        start = today + timedelta(days=(1 + i // 6) if spread_days else 0, hours=rnd.choice([0, 2, 3, 5]))
        books = []
        for b in rnd.sample(BOOKS, rnd.randint(4, 7)):
            mg = 1.025 if b == "Pinnacle" else rnd.uniform(1.04, 1.08)
            noise = [max(0.02, p * rnd.uniform(0.97, 1.03)) for p in mk["h2h"]]
            fp = fair_probs([1 / x for x in noise])
            h2h = [round(1 / (p * mg), 2) for p in fp]
            ov = min(0.95, max(0.05, mk["over"] * rnd.uniform(0.975, 1.025)))
            books.append({"key": b.lower().replace(" ", ""), "title": b, "markets": [
                {"key": "h2h", "outcomes": [{"name": h, "price": h2h[0]}, {"name": "Draw", "price": h2h[1]},
                                            {"name": a, "price": h2h[2]}]},
                {"key": "totals", "outcomes": [{"name": "Over", "price": round(1 / (ov * mg), 2), "point": 2.5},
                                               {"name": "Under", "price": round(1 / ((1 - ov) * mg), 2), "point": 2.5}]},
            ]})
        events.append({"id": f"demo-{key}-{today:%Y%m%d}-{i}", "_lambda": [lh, la], "sport_key": key, "sport_title": title,
                       "commence_time": start.isoformat().replace("+00:00", "Z"),
                       "home_team": h, "away_team": a, "bookmakers": books})
    return sorted(events, key=lambda e: e["commence_time"])


def simulate_score(event_id: str, lam: tuple[float, float] = (1.45, 1.15)):
    """Demo maçı için tekrarlanabilir bir skor üretir: (ev, deplasman, (iy_ev, iy_dep))."""
    rnd = random.Random("score" + event_id)
    h1, a1 = _pois_draw(rnd, lam[0] * 0.45), _pois_draw(rnd, lam[1] * 0.45)
    h2, a2 = _pois_draw(rnd, lam[0] * 0.55), _pois_draw(rnd, lam[1] * 0.55)
    return h1 + h2, a1 + a2, (h1, a1)


def demo_extra(event_id: str, home: str, away: str):
    rnd = random.Random("extra" + event_id)
    reasons = ["Diz sakatlığı", "Hamstring", "Kart cezası", "Ayak bileği", "Hastalık"]
    inj = [{"team": {"name": t}, "player": {"name": f"Oyuncu {chr(65 + i)}", "type": rnd.choice(["Missing Fixture", "Questionable"]),
            "reason": rnd.choice(reasons)}} for t in (home, away) for i in range(rnd.randint(0, 3))]
    ph = rnd.randint(30, 60)
    return {"demo": True, "injuries": inj, "prediction": [{"predictions": {
        "advice": f"Çifte şans: {home} ya da beraberlik", "percent": {"home": f"{ph}%", "draw": f"{(100 - ph) // 2}%",
                                                                       "away": f"{100 - ph - (100 - ph) // 2}%"},
        "under_over": "-2.5"}}]}
