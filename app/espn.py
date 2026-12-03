"""Bu sezonun maç sonuçları: ESPN'in herkese açık skor verisi (ücretsiz, anahtar gerekmez).

ESPN'in resmî bir hizmeti değildir; çalışmazsa uygulama eski yönteme (oranlar + API-Football) döner.
Sonuçlar 14 günlük parçalar hâlinde `cache/espn/` altına kaydedilir. Biten haftalar bir daha
indirilmez; yalnızca son günlerin parçası birkaç saatte bir yenilenir. Kredi harcamaz.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import httpx

from .services import CACHE

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
DIR = CACHE / "espn"
CHUNK = 14            # gün
DAYS_BACK = 380       # Dixon-Coles için ~1 sezonluk geçmiş
RECENT_TTL = 3 * 3600
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) OranMasasi/1.0"}

# The Odds API lig anahtarı -> ESPN lig kodu (kupalar hariç: takımlar farklı liglerden geldiği için uygun değil)
SLUGS = {
    "soccer_turkey_super_league": "tur.1", "soccer_epl": "eng.1", "soccer_efl_champ": "eng.2",
    "soccer_england_league1": "eng.3", "soccer_england_league2": "eng.4",
    "soccer_spain_la_liga": "esp.1", "soccer_spain_segunda_division": "esp.2",
    "soccer_italy_serie_a": "ita.1", "soccer_italy_serie_b": "ita.2",
    "soccer_germany_bundesliga": "ger.1", "soccer_germany_bundesliga2": "ger.2", "soccer_germany_liga3": "ger.3",
    "soccer_france_ligue_one": "fra.1", "soccer_france_ligue_two": "fra.2",
    "soccer_netherlands_eredivisie": "ned.1", "soccer_portugal_primeira_liga": "por.1",
    "soccer_belgium_first_div": "bel.1", "soccer_spl": "sco.1", "soccer_greece_super_league": "gre.1",
    "soccer_switzerland_superleague": "sui.1", "soccer_austria_bundesliga": "aut.1",
    "soccer_denmark_superliga": "den.1", "soccer_norway_eliteserien": "nor.1", "soccer_sweden_allsvenskan": "swe.1",
    "soccer_poland_ekstraklasa": "pol.1", "soccer_league_of_ireland": "irl.1", "soccer_russia_premier_league": "rus.1",
    "soccer_usa_mls": "usa.1", "soccer_mexico_ligamx": "mex.1", "soccer_brazil_campeonato": "bra.1",
    "soccer_brazil_serie_b": "bra.2", "soccer_argentina_primera_division": "arg.1", "soccer_chile_campeonato": "chi.1",
    "soccer_japan_j_league": "jpn.1", "soccer_korea_kleague1": "kor.1", "soccer_china_superleague": "chn.1",
    "soccer_australia_aleague": "aus.1", "soccer_saudi_arabia_pro_league": "ksa.1",
}


class EspnError(Exception):
    def __init__(self, msg, status: int | None = None):
        super().__init__(msg)
        self.status = status


def _get(slug: str, dates: str) -> dict:
    try:
        r = httpx.get(BASE.format(slug=slug), params={"dates": dates, "limit": 500}, headers=UA, timeout=20)
    except httpx.HTTPError as e:
        raise EspnError(f"ESPN'e ulaşılamadı ({e.__class__.__name__})")
    if r.status_code != 200:
        raise EspnError(f"ESPN {r.status_code} döndü", r.status_code)
    return r.json()


def _parse(data: dict) -> tuple[list[dict], str | None]:
    out = []
    for ev in data.get("events", []):
        st = (ev.get("status") or {}).get("type") or {}
        if not st.get("completed"):
            continue
        comp = (ev.get("competitions") or [{}])[0]
        side = {c.get("homeAway"): c for c in comp.get("competitors", [])}
        if "home" not in side or "away" not in side:
            continue
        try:
            h, a = int(side["home"]["score"]), int(side["away"]["score"])
        except (KeyError, TypeError, ValueError):
            continue
        if "pen" in (st.get("shortDetail") or "").lower():  # penaltılı maçın skoru normal süreyi yansıtmaz
            continue
        out.append({"id": ev.get("id"), "date": ev["date"][:16],
                    "home": side["home"]["team"]["displayName"], "away": side["away"]["team"]["displayName"],
                    "h": h, "a": a})
    season = None
    for lg in data.get("leagues", []):
        season = (lg.get("season") or {}).get("startDate", "")[:10] or None
    return out, season


def _chunk(slug: str, start: date, end: date, today: date, refresh: bool) -> dict:
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / f"{slug}_{start:%Y%m%d}.json"
    final = end < today - timedelta(days=2)
    if p.exists() and not refresh:
        try:
            d = json.loads(p.read_text("utf-8"))
            if d.get("final") or time.time() - d["t"] < RECENT_TTL:
                return d
        except Exception:
            pass
    try:
        try:
            matches, season = _parse(_get(slug, f"{start:%Y%m%d}-{end:%Y%m%d}"))
        except EspnError as e:
            if e.status not in (400, 422):
                raise
            # aralık sorgusu desteklenmezse gün gün dene
            days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
            with ThreadPoolExecutor(6) as ex:
                parts = list(ex.map(lambda d: _parse(_get(slug, f"{d:%Y%m%d}")), days))
            matches = [m for ms, _ in parts for m in ms]
            season = next((s for _, s in reversed(parts) if s), None)
    except EspnError:
        if p.exists():
            return json.loads(p.read_text("utf-8"))
        raise
    d = {"t": time.time(), "final": final, "season": season, "matches": matches}
    p.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
    return d


def results(odds_key: str, refresh: bool = False, today: date | None = None) -> dict | None:
    """{'matches': [...], 'season_start': 'YYYY-MM-DD', 'fetched': t} ya da lig ESPN'de yoksa None."""
    slug = SLUGS.get(odds_key)
    if not slug:
        return None
    today = today or datetime.now(timezone.utc).replace(tzinfo=None).date()
    start = today - timedelta(days=DAYS_BACK)
    chunks, s = [], start
    while s <= today:
        e = min(today, s + timedelta(days=CHUNK - 1))
        chunks.append((s, e))
        s = e + timedelta(days=1)
    # en yeni parça her zaman güncel olsun diye yenileme yalnızca son parçaya uygulanır
    with ThreadPoolExecutor(6) as ex:   # ilk açılışta ~28 parça paralel iner, sonra hep önbellekten
        data = list(ex.map(lambda c: _chunk(slug, c[0], c[1], today, refresh and c[1] >= today - timedelta(days=CHUNK)),
                           chunks))
    seen, matches = set(), []
    for d in data:
        for m in d["matches"]:
            if m["id"] in seen:
                continue
            seen.add(m["id"])
            matches.append({**m, "date": datetime.fromisoformat(m["date"])})
    matches.sort(key=lambda m: m["date"])
    season = next((d["season"] for d in reversed(data) if d.get("season")), None)
    return {"matches": matches, "season_start": season, "fetched": max(d["t"] for d in data)}
