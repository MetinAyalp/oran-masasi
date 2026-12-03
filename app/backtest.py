"""Geriye dönük test: football-data.co.uk'un ücretsiz CSV dosyalarıyla modeli geçmiş maçlarda dener.

Her maç, yalnızca o sezonda o tarihe kadar oynanmış maçlar bilinerek tahmin edilir (geleceği görmeden).
Kâr, seçilen oran kaynağıyla (piyasa ortalaması, Pinnacle ya da en iyi oran) her seçime 1 birim yatırılmış
gibi hesaplanır. API kredisi harcamaz.
"""
from __future__ import annotations

import csv
import io
import math
import time
from datetime import date, datetime

import httpx

from .model import TIERS, analyse, league_profile, make_crit
from .services import CACHE, ServiceError
from .store import settle_one

BASE = "https://www.football-data.co.uk/mmz4281"
BASE_HTTP = "http://www.football-data.co.uk/mmz4281"
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0 Safari/537.36", "Accept": "text/csv,text/plain,*/*", "Accept-Language": "tr,en;q=0.8"}
FD_CACHE = CACHE / "fd"

DIVS = {
    "T1": ("Türkiye", "Süper Lig"), "E0": ("İngiltere", "Premier Lig"), "E1": ("İngiltere", "Championship"),
    "SP1": ("İspanya", "La Liga"), "SP2": ("İspanya", "La Liga 2"), "D1": ("Almanya", "Bundesliga"),
    "D2": ("Almanya", "2. Bundesliga"), "I1": ("İtalya", "Serie A"), "I2": ("İtalya", "Serie B"),
    "F1": ("Fransa", "Ligue 1"), "F2": ("Fransa", "Ligue 2"), "N1": ("Hollanda", "Eredivisie"),
    "P1": ("Portekiz", "Primeira Liga"), "B1": ("Belçika", "Pro League"), "SC0": ("İskoçya", "Premiership"),
    "G1": ("Yunanistan", "Super League"),
}
# The Odds API lig anahtarı -> football-data kodu (canlı ekrandan teste geçiş için)
ODDS_TO_DIV = {
    "soccer_turkey_super_league": "T1", "soccer_epl": "E0", "soccer_efl_champ": "E1", "soccer_spain_la_liga": "SP1",
    "soccer_spain_segunda_division": "SP2", "soccer_germany_bundesliga": "D1", "soccer_germany_bundesliga2": "D2",
    "soccer_italy_serie_a": "I1", "soccer_italy_serie_b": "I2", "soccer_france_ligue_one": "F1",
    "soccer_france_ligue_two": "F2", "soccer_netherlands_eredivisie": "N1", "soccer_portugal_primeira_liga": "P1",
    "soccer_belgium_first_div": "B1", "soccer_spl": "SC0", "soccer_greece_super_league": "G1",
}
STAKE_SOURCES = {"avg": "Piyasa ortalaması", "pin": "Pinnacle", "max": "En iyi oran"}
SOURCES = {"fd": "football-data.co.uk (oranlı)", "af": "API-Football (oransız, sezon başına 1 istek)"}
AF_IDS = {"T1": 203, "E0": 39, "E1": 40, "SP1": 140, "SP2": 141, "D1": 78, "D2": 79, "I1": 135, "I2": 136,
          "F1": 61, "F2": 62, "N1": 88, "P1": 94, "B1": 144, "SC0": 179, "G1": 197}


def fetch_af(div: str, season: str) -> list[dict]:
    """API-Football'dan bir sezonun bitmiş maçları (oransız). Bitmiş sezon bir kez, süren sezon 12 saatte bir istenir."""
    import json
    from . import services
    FD_CACHE.mkdir(parents=True, exist_ok=True)
    p = FD_CACHE / f"af_{season}_{div}.json"
    current = season == season_codes(1)[0]["code"]
    if p.exists() and (not current or time.time() - p.stat().st_mtime < 12 * 3600):
        raw = json.loads(p.read_text("utf-8"))
    else:
        year = 2000 + int(season[:2])
        try:
            raw = services._af_get("/fixtures", league=AF_IDS[div], season=year)
        except ServiceError as e:
            if p.exists():
                raw = json.loads(p.read_text("utf-8"))
            else:
                raise ServiceError(f"API-Football {year}-{(year + 1) % 100:02d}: {e}")
        else:
            p.write_text(json.dumps(raw), "utf-8")
    out = []
    for f in raw:
        st = (f.get("fixture", {}).get("status", {}) or {}).get("short")
        g, ht = f.get("goals", {}), (f.get("score", {}) or {}).get("halftime") or {}
        if st not in ("FT", "AET", "PEN") or g.get("home") is None:
            continue
        try:
            dt = datetime.fromisoformat(f["fixture"]["date"].replace("Z", "+00:00")).replace(tzinfo=None)
        except (KeyError, ValueError):
            continue
        out.append({"date": dt, "home": f["teams"]["home"]["name"], "away": f["teams"]["away"]["name"],
                    "h": int(g["home"]), "a": int(g["away"]),
                    "ht": (int(ht["home"]), int(ht["away"])) if ht.get("home") is not None else None,
                    "odds": {k: None for k in ("pin", "avg", "max", "b365", "pin_c", "avg_c")},
                    "ou": {k: [None, None] for k in ("pin", "avg", "max", "b365")}})
    out.sort(key=lambda x: x["date"])
    if not out:
        raise ServiceError(f"{season[:2]}/{season[2:]} sezonu için bitmiş maç bulunamadı (ücretsiz plan bu sezonu kapsamıyor olabilir).")
    return out


def season_codes(n: int = 6) -> list[dict]:
    today = date.today()
    y = today.year if today.month >= 7 else today.year - 1
    out = []
    for i in range(n):
        a = y - i
        out.append({"code": f"{a % 100:02d}{(a + 1) % 100:02d}", "label": f"{a}-{(a + 1) % 100:02d}", "current": i == 0})
    return out


# ---------------------------------------------------------------- veri
def fetch_csv(div: str, season: str) -> str:
    """CSV'yi indirir ve saklar. Bitmiş sezonlar bir kez, süren sezon 12 saatte bir indirilir."""
    if div not in DIVS:
        raise ServiceError("Bilinmeyen lig")
    FD_CACHE.mkdir(parents=True, exist_ok=True)
    p = FD_CACHE / f"{season}_{div}.csv"
    current = season == season_codes(1)[0]["code"]
    if p.exists() and (not current or time.time() - p.stat().st_mtime < 12 * 3600):
        return p.read_text("utf-8")
    last = None
    for url in (f"{BASE}/{season}/{div}.csv", f"{BASE}/{season}/{div}.csv", f"{BASE_HTTP}/{season}/{div}.csv"):
        try:
            r = httpx.get(url, timeout=30, follow_redirects=True, headers=HEADERS)
            if r.status_code == 404:
                raise ServiceError(f"{season[:2]}/{season[2:]} sezonu için veri yok.")
            r.raise_for_status()
            text = decode(r.content)
            if "HomeTeam" not in text[:2000]:
                raise ServiceError("İndirilen dosya CSV değil (site erişimi engellemiş olabilir).")
            p.write_text(text, "utf-8")
            return text
        except ServiceError:
            raise
        except httpx.HTTPError as e:
            last = e
            time.sleep(1)
    if p.exists():
        return p.read_text("utf-8")
    raise ServiceError(
        f"football-data.co.uk'a bağlanılamadı ({last.__class__.__name__}). İnternet sağlayıcınız bu siteyi engelliyor olabilir. "
        f"Çözüm: dosyayı tarayıcıdan indirip bu ekrandaki 'CSV yükle' ile ekleyin: {BASE}/{season}/{div}.csv")


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def import_csv(raw: bytes) -> dict:
    """Elle yüklenen football-data CSV'sini tanır (lig ve sezon) ve önbelleğe koyar."""
    text = decode(raw)
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or "HomeTeam" not in rows[0]:
        raise ServiceError("Bu dosya football-data.co.uk biçiminde değil (HomeTeam sütunu yok).")
    div = (rows[0].get("Div") or rows[0].get("\ufeffDiv") or "").strip()
    if div not in DIVS:
        raise ServiceError(f"Dosyadaki lig kodu ({div or '?'}) desteklenmiyor.")
    ms = parse_csv(text)
    if not ms:
        raise ServiceError("Dosyada oynanmış maç bulunamadı.")
    first = ms[0]["date"]
    y = first.year if first.month >= 7 else first.year - 1
    season = f"{y % 100:02d}{(y + 1) % 100:02d}"
    FD_CACHE.mkdir(parents=True, exist_ok=True)
    (FD_CACHE / f"{season}_{div}.csv").write_text(text, "utf-8")
    return {"div": div, "league": DIVS[div][1], "season": season, "matches": len(ms)}


def available() -> list[dict]:
    """Bilgisayarda kayıtlı CSV'ler."""
    out = []
    if FD_CACHE.exists():
        for f in sorted(FD_CACHE.glob("*.csv")):
            season, _, div = f.stem.partition("_")
            if div in DIVS:
                out.append({"div": div, "season": season})
    return out


def _f(row, *keys):
    for k in keys:
        v = (row.get(k) or "").strip()
        if v:
            try:
                x = float(v)
                if x > 1.0:
                    return x
            except ValueError:
                pass
    return None


def _trip(row, a, b, c):
    t = [_f(row, k) for k in (a, b, c)]
    return t if all(t) else None


def parse_csv(text: str) -> list[dict]:
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        row = {(k or "").strip(): v for k, v in row.items()}
        try:
            d = row.get("Date", "").strip()
            dt = datetime.strptime(d, "%d/%m/%Y" if len(d.split("/")[-1]) == 4 else "%d/%m/%y")
            h, a = int(row["FTHG"]), int(row["FTAG"])
        except (ValueError, KeyError, TypeError):
            continue  # oynanmamış ya da bozuk satır
        ht = None
        try:
            ht = (int(row["HTHG"]), int(row["HTAG"]))
        except (ValueError, KeyError, TypeError):
            pass
        m = {
            "date": dt, "home": row.get("HomeTeam", "").strip(), "away": row.get("AwayTeam", "").strip(),
            "h": h, "a": a, "ht": ht,
            "odds": {
                "pin": _trip(row, "PSH", "PSD", "PSA") or _trip(row, "PH", "PD", "PA"),
                "avg": _trip(row, "AvgH", "AvgD", "AvgA") or _trip(row, "BbAvH", "BbAvD", "BbAvA"),
                "max": _trip(row, "MaxH", "MaxD", "MaxA") or _trip(row, "BbMxH", "BbMxD", "BbMxA"),
                "b365": _trip(row, "B365H", "B365D", "B365A"),
                "pin_c": _trip(row, "PSCH", "PSCD", "PSCA"),
                "avg_c": _trip(row, "AvgCH", "AvgCD", "AvgCA"),
            },
            "ou": {
                "pin": [_f(row, "P>2.5"), _f(row, "P<2.5")], "avg": [_f(row, "Avg>2.5", "BbAv>2.5"), _f(row, "Avg<2.5", "BbAv<2.5")],
                "max": [_f(row, "Max>2.5", "BbMx>2.5"), _f(row, "Max<2.5", "BbMx<2.5")],
                "b365": [_f(row, "B365>2.5"), _f(row, "B365<2.5")],
            },
        }
        if m["home"] and m["away"] and (m["odds"]["avg"] or m["odds"]["pin"] or m["odds"]["b365"]):
            out.append(m)
    out.sort(key=lambda x: x["date"])
    return out


# ---------------------------------------------------------------- sezon içi puan durumu
def _blank(name):
    z = lambda: {"played": 0, "goals": {"for": 0, "against": 0}}  # noqa: E731
    return {"team": {"name": name}, "all": {**z(), "win": 0, "draw": 0, "lose": 0}, "home": z(), "away": z(),
            "points": 0, "form": ""}


def _add(rows, m):
    for name, gf, ga, side in ((m["home"], m["h"], m["a"], "home"), (m["away"], m["a"], m["h"], "away")):
        r = rows.setdefault(name, _blank(name))
        for part in (r["all"], r[side]):
            part["played"] += 1
            part["goals"]["for"] += gf
            part["goals"]["against"] += ga
        res = "W" if gf > ga else "D" if gf == ga else "L"
        r["all"]["win" if res == "W" else "draw" if res == "D" else "lose"] += 1
        r["points"] += 3 if res == "W" else 1 if res == "D" else 0
        r["form"] = (r["form"] + res)[-5:]


def _ranked(rows):
    order = sorted(rows.values(), key=lambda r: (-r["points"], -(r["all"]["goals"]["for"] - r["all"]["goals"]["against"])))
    for i, r in enumerate(order, 1):
        r["rank"] = i
    return rows


def _event(m, idx):
    books = []
    for src, title in (("pin", "Pinnacle"), ("avg", "Piyasa ortalaması"), ("b365", "Bet365")):
        h2h = m["odds"][src]
        if not h2h:
            continue
        mk = [{"key": "h2h", "outcomes": [{"name": m["home"], "price": h2h[0]}, {"name": "Draw", "price": h2h[1]},
                                         {"name": m["away"], "price": h2h[2]}]}]
        ou = m["ou"].get(src)
        if ou and all(ou):
            mk.append({"key": "totals", "outcomes": [{"name": "Over", "price": ou[0], "point": 2.5},
                                                     {"name": "Under", "price": ou[1], "point": 2.5}]})
        books.append({"key": src, "title": title, "markets": mk})
        if src == "pin":
            break  # Pinnacle varsa piyasa olasılığı için onu kullan (en keskin oran)
    return {"id": f"bt-{idx}", "home_team": m["home"], "away_team": m["away"],
            "commence_time": m["date"].strftime("%Y-%m-%dT12:00:00Z"), "bookmakers": books}


def _stake_price(m, code, src):
    """Seçim için yatırım yapılacak oran (seçilen kaynaktan; yoksa piyasa ortalaması)."""
    i = {"1": 0, "X": 1, "2": 2}.get(code)
    for s in (src, "avg", "b365", "pin"):
        if i is not None and m["odds"].get(s):
            return m["odds"][s][i]
        if code.startswith(("Ü", "A")) and m["ou"].get(s) and all(m["ou"][s]):
            return m["ou"][s][0 if code[0] == "Ü" else 1]
    return None


# ---------------------------------------------------------------- test
STRATS = [
    ("güvenli", "Güvenli seviye", "Oran 1.20–1.65, olasılık en az %68"),
    ("orta", "Orta risk", "Oran 1.65–2.40, olasılık en az %48"),
    ("yüksek", "Yüksek oran", "Oran 2.40–7.00, değer en az %3"),
    ("deger", "Değerli seçimler", "Değeri en az %5 olan en iyi seçim (1X2 ve alt/üst)"),
    ("favori", "Hep favori (karşılaştırma)", "Her maçta en düşük oranlı sonuca oynamak"),
]


def _new_stat():
    return {"n": 0, "won": 0, "push": 0, "profit": 0.0, "exp": 0.0, "odds": 0.0, "curve": []}


def _new_mm():
    return {"n": 0, "ll": 0.0, "hit": 0, "home": 0, "draw": 0, "ou_hit": 0,
            "bands": {b: [0, 0] for b in ("40-50", "50-60", "60-70", "70+")}}


def _mm_add(mm, res, m, outcome, pure=False):
    """pure=True: piyasa karışımı olmadan yalnızca gol modelinin olasılıkları (model karşılaştırması için)."""
    fin = res["poisson"]["h2h"] if pure else res["final"]["h2h"]
    top = max(range(3), key=lambda i: fin[i])
    mm["n"] += 1
    mm["ll"] -= math.log(max(fin[outcome], 1e-6))
    mm["hit"] += int(top == outcome)
    mm["home"] += int(outcome == 0)
    mm["draw"] += int(outcome == 1)
    over = res["poisson"]["over"] if pure else res["final"]["totals"][0]
    mm["ou_hit"] += int((over >= 0.5) == (m["h"] + m["a"] > 2.5))
    pmax = fin[top]
    band = "70+" if pmax >= .7 else "60-70" if pmax >= .6 else "50-60" if pmax >= .5 else "40-50" if pmax >= .4 else None
    if band:
        mm["bands"][band][0] += 1
        mm["bands"][band][1] += int(top == outcome)


def _mm_out(mm):
    n = mm["n"]
    return {"n": n, "logloss": round(mm["ll"] / n, 4) if n else None,
            "acc": mm["hit"] / n if n else None, "ou_acc": mm["ou_hit"] / n if n else None,
            "home_rate": mm["home"] / n if n else None, "draw_rate": mm["draw"] / n if n else None,
            "uniform_logloss": round(math.log(3), 4),
            "bands": [{"band": k, "n": v[0], "hit": v[1] / v[0] if v[0] else None} for k, v in mm["bands"].items()]}


MODELS = {"dc": "Dixon-Coles (önerilen)", "basit": "Basit (sezon ortalamaları)"}


def _load(div, season, source):
    return fetch_af(div, season) if source == "af" else parse_csv(fetch_csv(div, season))


def run(div: str, seasons: list[str], weight: float = 0.6, crit: dict | None = None, stake: str = "avg",
        warmup: int = 4, source: str = "fd", model: str = "dc") -> dict:
    from . import dc as dcm
    crit = crit or make_crit()
    if source == "af":
        crit = {**crit, "goals": True}  # oransız veride gol beklentisi ancak istatistikten gelir
    mm, cmp_b, cmp_d = _new_mm(), _new_mm(), _new_mm()
    stats = {k: _new_stat() for k, *_ in STRATS}
    calib = {"1X2": [[0, 0.0, 0] for _ in range(10)], "Ü2.5": [[0, 0.0, 0] for _ in range(10)]}
    rows_ll = []  # (piyasa olasılıkları, model olasılıkları, sonuç indeksi)
    per_season, skipped, total, messages = [], 0, 0, []
    seasons = sorted(seasons)
    history: list[dict] = []
    # Dixon-Coles için seçilen ilk sezondan önceki sezon ısınma verisi olarak (tahmin edilmeden) yüklenir
    first = seasons[0]
    prev = f"{(int(first[:2]) - 1) % 100:02d}{first[:2]}"
    warm = None
    try:
        history = list(_load(div, prev, source))
        warm = prev
    except ServiceError:
        pass
    fit_cache: dict = {}
    for season in seasons:
        try:
            matches = _load(div, season, source)
        except ServiceError as e:
            messages.append(str(e))
            continue
        table: dict[str, dict] = {}
        s_bets = 0
        for idx, m in enumerate(matches):
            total += 1
            outcome = 0 if m["h"] > m["a"] else 1 if m["h"] == m["a"] else 2
            hr, ar = table.get(m["home"]), table.get(m["away"])
            ready = hr and ar and hr["all"]["played"] >= warmup and ar["all"]["played"] >= warmup \
                and hr["home"]["played"] and ar["away"]["played"]
            ev = _event(m, f"{season}-{idx}")
            res_b = res_d = None
            if ready:
                _ranked(table)
                prof = league_profile(list(table.values()))
                res_b = analyse(ev, {"ok": 1}, prof, lambda n: table.get(n), weight, None, crit, ht=False)
                if res_b.get("error"):
                    res_b = None
            day = m["date"].date()
            if day not in fit_cache:
                fit_cache.clear()
                fit_cache[day] = dcm.fit(history, datetime(day.year, day.month, day.day))
            f = fit_cache[day]
            if f and f.known(m["home"]) and f.known(m["away"]):
                lam = f.lambdas(m["home"], m["away"])
                prof = {"home_avg": 1.5, "away_avg": 1.2}
                res_d = analyse(ev, {"ok": 1} if ready else None, prof if ready else None,
                                (lambda n: table.get(n)) if ready else None, weight, None, crit, ht=False,
                                dc=(lam[0], lam[1], f.rho))
                if res_d.get("error"):
                    res_d = None
            _add(table, m)          # maç sonucu ancak tahminden SONRA eklenir
            history.append(m)
            if res_b and res_d:     # iki model aynı maçlarda karşılaştırılır
                _mm_add(cmp_b, res_b, m, outcome, pure=True)
                _mm_add(cmp_d, res_d, m, outcome, pure=True)
            res = res_d if model == "dc" else res_b
            if not res:
                skipped += 1
                continue
            _mm_add(mm, res, m, outcome)
            mk = res["market"].get("h2h", {}).get("fair")
            if mk:
                rows_ll.append((mk, res["poisson"]["h2h"], outcome))
            for i, p in enumerate(res["final"]["h2h"]):
                b = calib["1X2"][min(9, int(p * 10))]
                b[0] += 1; b[1] += p; b[2] += int(outcome == i)
            po = res["final"]["totals"][0]
            b = calib["Ü2.5"][min(9, int(po * 10))]
            b[0] += 1; b[1] += po; b[2] += int(m["h"] + m["a"] > 2.5)

            picks = [p for p in res["picks"] if p["market"] in ("1X2", "Alt/Üst")]
            for p in picks:
                p["price"] = _stake_price(m, p["code"], stake)
                p["edge"] = p["price"] * p["prob"] - 1 if p["price"] else None
            chosen = {}
            for name, _d, (lo, hi), pmin, emin, sort in TIERS:
                c = [p for p in picks if p["price"] and lo <= p["price"] <= hi and p["prob"] >= pmin
                     and p["edge"] is not None and p["edge"] >= emin]
                if c:
                    chosen[name] = max(c, key=lambda p: p["prob"] if sort == "prob" else p["edge"])
            v = [p for p in picks if p["edge"] is not None and p["edge"] >= 0.05]
            if v:
                chosen["deger"] = max(v, key=lambda p: p["edge"])
            fav = [p for p in picks if p["market"] == "1X2" and p["price"]]
            if fav:
                chosen["favori"] = min(fav, key=lambda p: p["price"])
            for name, p in chosen.items():
                st = settle_one(p["code"], m["h"], m["a"], m["ht"])
                S = stats[name]
                if st == "iade":
                    S["push"] += 1
                    continue
                S["n"] += 1
                S["exp"] += p["prob"]
                S["odds"] += p["price"]
                if st == "kazandı":
                    S["won"] += 1
                    S["profit"] += p["price"] - 1
                else:
                    S["profit"] -= 1
                S["curve"].append((m["date"].strftime("%Y-%m-%d"), round(S["profit"], 2)))
                s_bets += 1
        per_season.append({"season": season, "matches": len(matches), "bets": s_bets})

    def summary(S):
        n = S["n"]
        curve = S["curve"]
        if len(curve) > 300:  # grafiği hafiflet
            step = len(curve) / 300
            curve = [curve[int(i * step)] for i in range(300)] + [curve[-1]]
        return {"n": n, "won": S["won"], "push": S["push"], "hit": S["won"] / n if n else None,
                "expected_hit": S["exp"] / n if n else None, "avg_odds": S["odds"] / n if n else None,
                "profit": round(S["profit"], 2), "roi": S["profit"] / n if n else None, "curve": curve}

    return {
        "div": div, "league": DIVS[div][1], "country": DIVS[div][0], "seasons": per_season,
        "stake": STAKE_SOURCES.get(stake, stake), "weight": weight, "criteria": crit,
        "matches": total, "predicted": total - skipped, "skipped": skipped, "messages": messages,
        "strategies": [{"key": k, "name": n, "desc": d, **summary(stats[k])} for k, n, d in STRATS],
        "calibration": {k: [{"lo": i / 10, "n": c[0], "pred": c[1] / c[0] if c[0] else None,
                             "actual": c[2] / c[0] if c[0] else None} for i, c in enumerate(v)] for k, v in calib.items()},
        "weights": weight_scan(rows_ll),
        "source": source, "source_name": SOURCES.get(source, source),
        "model": _mm_out(mm), "model_name": MODELS.get(model, model), "model_key": model, "warmup_season": warm,
        "compare": {"basit": _mm_out(cmp_b), "dc": _mm_out(cmp_d)},
    }


def weight_scan(rows) -> dict:
    """Maç sonucu olasılıklarının log kaybı: piyasa payı %0..%100. Düşük olan daha iyi tahmin eder."""
    if not rows:
        return {"scan": [], "best": None}
    scan = []
    for w10 in range(0, 11):
        w = w10 / 10
        ll = 0.0
        for mk, pm, o in rows:
            p = w * mk[o] + (1 - w) * pm[o]
            ll -= math.log(max(p, 1e-6))
        scan.append({"w": w, "logloss": round(ll / len(rows), 4)})
    best = min(scan, key=lambda x: x["logloss"])
    return {"scan": scan, "best": best["w"], "n": len(rows)}
