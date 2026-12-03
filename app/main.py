"""Oran Masası — yerel web sunucusu."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import demo, services, store
from .leagues import describe, make_matcher
from .model import analyse, daily_picks, league_profile, make_crit
from .services import QUOTA, ServiceError, cached, settings

app = FastAPI(title="Oran Masası")
STATIC = Path(__file__).resolve().parent.parent / "static"


def _mask(k: str) -> str:
    return (k[:4] + "…" + k[-3:]) if len(k) > 8 else ("•••" if k else "")


def _now():
    return datetime.now(timezone.utc)


def _iso(d: datetime) -> str:
    return d.isoformat().replace("+00:00", "Z")


@app.get("/api/status")
def status():
    s = settings()
    root = Path(__file__).resolve().parent.parent
    ver = (root / ".surum").read_text().strip() if (root / ".surum").exists() else "yerel"
    return {
        "root": str(root), "version": ver, "mode": services.data_mode(), "has_key": bool(s["odds_key"]),
        "demo": services.demo_mode(),
        "odds_key": _mask(s["odds_key"]), "football_key": _mask(s["football_key"]),
        "regions": s["regions"], "odds_ttl": s["odds_ttl"], "stats_ttl": s["stats_ttl"],
        "odds_reserve": s["odds_reserve"], "football_reserve": s["football_reserve"], "injuries": s["injuries"],
        "quota": QUOTA,
    }


@app.get("/api/quota")
def quota(refresh: bool = False):
    """Kalan istek hakları. refresh=true ise servislerden kota harcamadan yeniden okunur."""
    errors = {}
    if refresh and not services.demo_mode():
        errors = services.refresh_quota()
    s = settings()
    return {"demo": services.demo_mode(), "quota": QUOTA, "errors": errors,
            "has": {"odds": bool(s["odds_key"]), "football": bool(s["football_key"])}}


class Settings(BaseModel):
    odds_key: str | None = None
    football_key: str | None = None
    regions: str | None = None
    odds_ttl: int | None = None
    stats_ttl: int | None = None
    odds_reserve: int | None = None
    injuries: bool | None = None
    data_mode: str | None = None
    football_reserve: int | None = None


@app.post("/api/settings")
def save(s: Settings):
    data = s.model_dump()
    for k in ("odds_key", "football_key"):  # maskeli değer geri gönderildiyse değiştirme
        if data[k] is not None and "…" in data[k]:
            data[k] = None
    if data.get("data_mode") not in (None, *services.MODES):
        raise HTTPException(400, "Geçersiz veri modu")
    if data.get("data_mode") in ("kayitli", "canli") and not (data.get("odds_key") or settings()["odds_key"]):
        raise HTTPException(400, "Kayıtlı ve canlı mod için önce The Odds API anahtarını girin.")
    services.save_settings(data)
    return status()


@app.get("/api/leagues")
def leagues(refresh: bool = False):
    if services.demo_mode():
        sports = demo.demo_sports()
    else:
        try:
            tok = services.ALLOW_LIVE.set(True)  # lig listesi ücretsizdir, kayıtlı modda da güncellenebilir
            try:
                sports, _ = cached("sports", 86400, services.odds_sports, refresh)
            finally:
                services.ALLOW_LIVE.reset(tok)
        except ServiceError as e:
            raise HTTPException(502, str(e))
    out = [describe(s["key"], s["title"]) for s in sports]
    out.sort(key=lambda x: (x["country"] != "Türkiye", x["country"] == "Diğer", x["country"], x["name"]))
    return {"leagues": out, "demo": services.demo_mode()}


def _standings(key: str, info: dict, refresh: bool):
    """(tablo, sezon, uyarı) döndürür."""
    if services.demo_mode():
        return demo.demo_standings(key), "demo", None
    if not info["af_id"]:
        return [], None, "Bu lig istatistik servisine eşlenmemiş; tahminler oranlardan türetildi."
    if not settings()["football_key"]:
        return [], None, "API-Football anahtarı yok; tahminler yalnızca oranlardan türetildi."
    try:
        st, _, season = services.af_standings(info["af_id"], refresh)
        return st, season, None if st else "Puan durumu boş geldi; tahminler oranlardan türetildi."
    except ServiceError as e:
        return [], None, f"{e} — tahminler oranlardan türetildi."


def _injuries(key: str, info: dict, events: list, season):
    """Takım adı -> sakatlık listesi döndüren fonksiyon (ya da veri yoksa None) ve bir uyarı."""
    if services.demo_mode():
        table = {}
        for e in events:
            for i in demo.demo_extra(e["id"], e["home_team"], e["away_team"])["injuries"]:
                table.setdefault(i["team"]["name"], []).append(
                    {"name": i["player"]["name"], "type": i["player"]["type"], "reason": i["player"]["reason"]})
    else:
        s = settings()
        if not (s["football_key"] and info["af_id"] and season):
            return None, None
        now = _now()
        days = sorted({e["commence_time"][:10] for e in events
                       if e["commence_time"] <= _iso(now + timedelta(hours=48))})[:2]  # en fazla 2 istek
        table = {}
        try:
            for day in days:
                for i in services.af_injuries_on(info["af_id"], season, day):
                    table.setdefault(i["team"]["name"], []).append(
                        {"name": i["player"]["name"], "type": i["player"].get("type"), "reason": i["player"].get("reason")})
        except ServiceError as e:
            return None, f"Sakatlık verisi alınamadı: {e}"
        if not days:
            return None, None
    match = make_matcher([{"team": {"name": n}} for n in table])

    def lookup(team: str):
        t = match(team)
        return table.get(t["team"]["name"], []) if t else []
    return lookup, None


_DC_CACHE: dict = {}


def _season_data(key: str, refresh: bool, xi: float | None = None):
    """ESPN'den bu sezonun sonuçları: (puan tablosu, Dixon-Coles modeli, sezon, not)."""
    from . import backtest, dc as dcm, espn
    if services.demo_mode() or key not in espn.SLUGS:
        return None, None, None, None
    try:
        r = espn.results(key, refresh)
    except espn.EspnError as e:
        return None, None, None, f"Bu sezonun sonuçları alınamadı ({e})"
    if not r or not r["matches"]:
        return None, None, None, None
    ss = r["season_start"] or ""
    rows: dict = {}
    for m in r["matches"]:
        if m["date"].strftime("%Y-%m-%d") >= ss:
            backtest._add(rows, m)
    table = sorted(backtest._ranked(rows).values(), key=lambda t: t["rank"])
    xi = dcm.XI if xi is None else xi
    ck = (key, r["fetched"], len(r["matches"]), xi)
    if ck not in _DC_CACHE:
        if len(_DC_CACHE) > 60:
            _DC_CACHE.clear()
        _DC_CACHE[ck] = dcm.fit(r["matches"], datetime.now(timezone.utc).replace(tzinfo=None), xi=xi)
    season = ss[:4] or None
    return table if sum(t["all"]["played"] for t in table) >= 20 else None, _DC_CACHE[ck], season, None


def analyse_league(key: str, refresh: bool = False, weight: float = 0.6, events=None, crit=None) -> dict:
    crit = crit or make_crit()
    s = settings()
    if events is not None:
        fetched, title = time.time(), demo.DEMO_LEAGUES.get(key, (key,))[0]
    elif services.demo_mode():
        if key not in demo.DEMO_LEAGUES:
            raise HTTPException(404, "Demo modunda bu lig yok")
        events, fetched = demo.demo_events(key), time.time()
        title = demo.DEMO_LEAGUES[key][0]
    else:
        try:
            events, fetched = cached(f"odds:{key}:{s['regions']}", s["odds_ttl"] * 60,
                                     lambda: services.odds_events(key), refresh)
        except services.NoSnapshot:
            raise HTTPException(409, "Bu lig için kayıtlı veri yok. Bir kez canlı çekerseniz (yaklaşık 2 kredi) "
                                     "sonra kredi harcamadan kullanabilirsiniz.")
        except ServiceError as e:
            raise HTTPException(502, str(e))
        title = events[0]["sport_title"] if events else key
    hidden = 0
    if services.offline():  # kayıtlı veride artık başlamış maçları gösterme
        now_iso = _iso(_now())
        hidden = sum(1 for e in events if e["commence_time"] < now_iso)
        events = [e for e in events if e["commence_time"] >= now_iso]
    info = describe(key, title)
    tuning = None
    if crit.get("auto") and not services.demo_mode():
        from . import tune
        tuning = tune.get(key)
    if tuning:   # bu lig için geçmiş testle öğrenilmiş ayarlar
        crit = {**crit, "fs": tuning["fs"], "ts": tuning["ts"],
                "form": crit["form"] and tuning["fs"] > 0, "table": crit["table"] and tuning["ts"] > 0}
    e_table, dcfit, e_season, e_note = _season_data(key, refresh, tuning["xi"] if tuning else None) if events is None or not services.demo_mode() \
        else (None, None, None, None)
    if e_table:   # ESPN tablosu varsa API-Football isteği hiç atılmaz
        st, season, warning = e_table, e_season, None
    else:
        st, season, warning = _standings(key, info, refresh)
        if e_note and st == []:
            warning = f"{e_note}; {warning}" if warning else e_note
    if hidden and not warning:
        warning = f"Kayıtlı veride {hidden} maç başladığı için gizlendi. Güncel maçlar için ligi bir kez canlı güncelleyin."
    prof = league_profile(st) if st else None
    matcher = make_matcher(st) if st else None
    weight = min(1.0, max(0.0, weight))
    inj, inj_note = _injuries(key, info, events, season) if crit["injuries"] else (None, None)
    if inj_note and not warning:
        warning = inj_note
    def dc_for(e):
        if not (dcfit and matcher):
            return None
        h, a = matcher(e["home_team"]), matcher(e["away_team"])
        if not (h and a):
            return None
        hn, an = h["team"]["name"], a["team"]["name"]
        if not (dcfit.known(hn) and dcfit.known(an)):
            return None
        lh, la = dcfit.lambdas(hn, an)
        return lh, la, dcfit.rho
    matches = [analyse(e, {"ok": True} if st else None, prof, matcher, weight, inj, crit, dc=dc_for(e)) for e in events]
    unmatched = sum(1 for m in matches if m.get("poisson", {}).get("source") == "oran") if st else 0
    if st and unmatched:
        warning = f"{unmatched} maçta takım adı puan tablosuyla eşleşmedi; bu maçlarda oran modeli kullanıldı."
    return {
        "league": info, "season": season, "fetched": fetched, "warning": warning,
        "profile": prof, "matches": matches,
        "standings": [{"rank": t.get("rank"), "team": t["team"]["name"], "played": t["all"]["played"],
                       "gf": t["all"]["goals"]["for"], "ga": t["all"]["goals"]["against"],
                       "points": t.get("points"), "form": t.get("form")} for t in st],
        "quota": QUOTA, "criteria": crit, "mode": services.data_mode(), "offline": services.offline(),
        "stats_source": "espn" if e_table else ("api-football" if st and not services.demo_mode() else
                                                 ("demo" if st else None)),
        "tuning": tuning,
        "dc_matches": sum(1 for m in matches if m.get("poisson", {}).get("source") == "dixon-coles"),
    }


def _crit(goals: bool = True, table: bool = True, form: bool = True, injuries: bool = False,
          fs: float = 1.0, ts: float = 1.0, inj_s: float = 1.0, auto: bool = True):
    return make_crit(goals=goals, table=table, form=form, injuries=injuries, fs=fs, ts=ts, auto=auto, **{"is": inj_s})


@app.get("/api/league/{key}")
def league(key: str, refresh: bool = False, weight: float = 0.6, goals: bool = True, table: bool = True,
           form: bool = True, injuries: bool = False, fs: float = 1.0, ts: float = 1.0, inj_s: float = 1.0,
           live: bool = False, auto: bool = True):
    """live=true: kayıtlı modda bu lig için bir kez servisten güncel veri çeker (kredi harcar)."""
    tok = services.ALLOW_LIVE.set(live)
    try:
        return analyse_league(key, refresh or live, weight, crit=_crit(goals, table, form, injuries, fs, ts, inj_s, auto))
    finally:
        services.ALLOW_LIVE.reset(tok)


# ---------------------------------------------------------------- günün tahminleri
def _record_items(items, source):
    return [{
        "event_id": it["match"]["id"], "sport_key": it["league"]["key"], "league": it["league"]["name"],
        "home": it["match"]["home"], "away": it["match"]["away"], "kickoff": it["match"]["time"],
        "market": it["pick"]["market"], "code": it["pick"]["code"], "label": it["pick"]["label"],
        "prob": it["pick"]["prob"], "price": it["pick"]["price"], "fair": it["pick"]["fair"],
        "bookmaker": it["pick"]["bookmaker"], "edge": it["pick"]["edge"], "tier": it.get("tier"), "source": source,
        "created": it.get("created"),
    } for it in items]


@app.get("/api/daily")
def daily(keys: str, weight: float = 0.6, hours: int = 24, record: bool = True, foreign: bool = True,
          goals: bool = True, table: bool = True, form: bool = True, injuries: bool = False,
          fs: float = 1.0, ts: float = 1.0, inj_s: float = 1.0, auto: bool = True, strict: bool = False):
    crit = _crit(goals, table, form, injuries, fs, ts, inj_s, auto)
    store.use(services.demo_mode())
    now, rows, errors = _now(), [], []
    for key in [k for k in keys.split(",") if k][:40]:
        try:
            L = analyse_league(key, False, weight, crit=crit)
        except HTTPException as e:
            errors.append(f"{key}: {e.detail}")
            continue
        rows += [(L["league"], m) for m in L["matches"]]
    window = hours
    def within(h):
        lim = _iso(now + timedelta(hours=h))
        return [(lg, m) for lg, m in rows if _iso(now) <= m["time"] <= lim]
    sel = within(window)
    while len(sel) < 6 and window < 168 and rows:
        window *= 2
        sel = within(window)
    if not foreign:  # iddaa modu: yabancı oranlar değer hesabına girmez
        for _, m in sel:
            for p in m.get("picks", []):
                p.update(price=None, edge=None, bookmaker=None, kelly=0.0)
    tiers = daily_picks(sel, require_price=foreign, strict=strict)
    saved = 0
    if record:
        saved = store.add(_record_items([it for t in tiers.values() for it in t["items"]], "günün"))
    return {"tiers": tiers, "strict": strict, "window_hours": window, "matches": len(sel), "saved": saved, "errors": errors}


# ---------------------------------------------------------------- kayıt ve sonuç takibi
class TrackItem(BaseModel):
    event_id: str
    sport_key: str
    league: str = ""
    home: str
    away: str
    kickoff: str
    market: str
    code: str
    label: str
    prob: float
    price: float | None = None
    fair: float | None = None
    bookmaker: str | None = None
    edge: float | None = None
    tier: str | None = None
    source: str = "kupon"


@app.post("/api/track")
def track(items: list[TrackItem]):
    store.use(services.demo_mode())
    return {"saved": store.add([i.model_dump() for i in items])}


@app.delete("/api/track")
def untrack(pid: str):
    store.use(services.demo_mode())
    store.delete(pid)
    return {"ok": True}


def _seed_demo_history():
    """Demo modunda başarı sayfası boş görünmesin diye son 30 günün örnek kayıtlarını üretir."""
    today, lams = _now(), {}
    for d in range(30, 0, -1):
        base = today - timedelta(days=d)
        rows = []
        for key in demo.DEMO_LEAGUES:
            evs = demo.demo_events(key, base, spread_days=False)[:3]
            L = analyse_league(key, events=evs)
            lams.update({e["id"]: e["_lambda"] for e in evs})
            rows += [(L["league"], m) for m in L["matches"]]
        items = [it for t in daily_picks(rows, per_tier=2).values() for it in t["items"]]
        for it in items:
            it["created"] = (base - timedelta(hours=6)).timestamp()
        store.add(_record_items(items, "günün"), allow_past=True)
    _settle_demo(lams)


def _due_rows():
    """Sonuçlanmayı bekleyen tahmin kayıtları ve oynanmış kupon seçimleri, tek listede."""
    rows = [{**r, "_kind": "pred"} for r in store.pending()]
    rows += [{**r, "_kind": "item"} for r in store.pending_items()]
    return rows


def _set_result(r, st, score, ht=None):
    if r["_kind"] == "pred":
        store.set_result(r["pid"], st, score, ht)
    else:
        store.item_result(r["id"], st, score, ht)


def _settle_demo(lams=None):
    now = _iso(_now())
    for r in _due_rows():
        if r["kickoff"] > now:
            continue
        lam = (lams or {}).get(r["event_id"], (1.45, 1.15))
        h, a, ht = demo.simulate_score(r["event_id"], lam)
        st = store.settle_one(r["code"], h, a, ht)
        _set_result(r, st or "sonuçsuz", f"{h}-{a}", f"{ht[0]}-{ht[1]}")
    store.refresh_coupon_states()


def _halftimes(sport_key: str, rows: list[dict]) -> dict:
    """İlk yarı skoru gereken kayıtlar için API-Football fikstürlerinden (event_id -> (h, a))."""
    info = describe(sport_key, sport_key)
    if not info["af_id"] or not settings()["football_key"]:
        return {}
    days = sorted(r["kickoff"][:10] for r in rows)
    try:
        season = services.af_current_season(info["af_id"])
        fx = services.af_fixtures(info["af_id"], season, days[0], days[-1])
    except ServiceError:
        return {}
    teams = [{"team": {"name": f["teams"]["home"]["name"]}, "fx": f} for f in fx]
    match = make_matcher(teams)
    out = {}
    for r in rows:
        t = match(r["home"])
        if t and t["fx"]["fixture"]["date"][:10] == r["kickoff"][:10]:
            ht = t["fx"].get("score", {}).get("halftime") or {}
            if ht.get("home") is not None:
                out[r["event_id"]] = (ht["home"], ht["away"])
    return out


@app.post("/api/settle")
def settle(refresh: bool = False, live: bool = False):
    """live=true: kullanıcı açıkça istedi; kayıtlı modda da skorlar bir kez çekilir (lig başına ~2 kredi, 6 saat önbellek)."""
    tok = services.ALLOW_LIVE.set(live)
    try:
        return _settle(refresh)
    finally:
        services.ALLOW_LIVE.reset(tok)


def _settle(refresh: bool = False):
    demo_on = services.demo_mode()
    store.use(demo_on)
    if demo_on:
        _settle_demo()
        return {"settled": "demo", "errors": []}
    if services.offline():
        return {"settled": 0, "errors": ["Kayıtlı veri modunda sonuçlar güncellenmez (kredi harcamamak için). "
                                         "Sonuçları almak için sağ üstten Canlı moda geçin."], "quota": QUOTA}
    now = _now()
    due = [r for r in _due_rows() if r["kickoff"] < _iso(now - timedelta(hours=2, minutes=15))]
    by_sport: dict[str, list] = {}
    for r in due:
        by_sport.setdefault(r["sport_key"], []).append(r)
    done, errors = 0, []
    for sport, rows in by_sport.items():
        try:
            scores = {e["id"]: e for e in services.odds_scores(sport, refresh)}
        except ServiceError as e:
            errors.append(f"{sport}: {e}")
            continue
        need_ht = [r for r in rows if r["code"].startswith("İY")]
        hts = _halftimes(sport, need_ht) if need_ht else {}
        for r in rows:
            ev = scores.get(r["event_id"])
            old = r["kickoff"] < _iso(now - timedelta(days=3))
            if not ev or not ev.get("completed") or not ev.get("scores"):
                if old:
                    _set_result(r, "sonuçsuz", None)
                continue
            sc = {s["name"]: int(float(s["score"])) for s in ev["scores"]}
            h, a = sc.get(ev["home_team"]), sc.get(ev["away_team"])
            if h is None or a is None:
                continue
            ht = hts.get(r["event_id"])
            st = store.settle_one(r["code"], h, a, ht)
            if st is None:
                if old:
                    _set_result(r, "sonuçsuz", f"{h}-{a}")
                continue
            _set_result(r, st, f"{h}-{a}", f"{ht[0]}-{ht[1]}" if ht else None)
            done += 1
    store.refresh_coupon_states()
    return {"settled": done, "errors": errors, "quota": QUOTA}


# ---------------------------------------------------------------- kuponlar
class CouponIn(BaseModel):
    name: str | None = None
    stake: float | None = None
    odds: float | None = None
    iddaa_no: str | None = None
    note: str | None = None
    status: str | None = None


class ItemIn(BaseModel):
    event_id: str
    sport_key: str
    league: str = ""
    home: str
    away: str
    kickoff: str
    market: str
    code: str
    label: str
    prob: float
    price: float | None = None
    fair: float | None = None
    mac_kodu: str | None = None
    mbs: int | None = None


class ItemPatch(BaseModel):
    price: float | None = None
    mac_kodu: str | None = None
    mbs: int | None = None


def _coupons_payload():
    return {"coupons": store.coupons(), "summary": store.coupon_summary(), "demo": services.demo_mode()}


@app.get("/api/coupons")
def list_coupons():
    store.use(services.demo_mode())
    return _coupons_payload()


@app.post("/api/coupons")
def new_coupon(c: CouponIn):
    store.use(services.demo_mode())
    n = len([x for x in store.coupons(False)]) + 1
    cid = store.coupon_create((c.name or "").strip() or f"Kupon {n}")
    return {**_coupons_payload(), "created": cid}


@app.patch("/api/coupons/{cid}")
def edit_coupon(cid: int, c: CouponIn):
    store.use(services.demo_mode())
    cp = store.coupon_get(cid)
    if not cp:
        raise HTTPException(404, "Kupon bulunamadı")
    data = {k: v for k, v in c.model_dump().items() if v is not None}
    if data.get("status") == "oynandi":
        if cp["status"] != "taslak":
            raise HTTPException(400, "Bu kupon zaten oynanmış.")
        if not cp["items"]:
            raise HTTPException(400, "Kupon boş.")
        stake = data.get("stake", cp["stake"])
        if not stake or stake <= 0:
            raise HTTPException(400, "Oynadığınız tutarı girin.")
        started = [i for i in cp["items"] if i["kickoff"] <= _iso(_now())]
        if started:
            raise HTTPException(400, f"{started[0]['home']} – {started[0]['away']} başlamış; başlamış maç kupona eklenemez.")
        data["played"] = time.time()
    elif "status" in data and data["status"] not in ("taslak", "iptal"):
        raise HTTPException(400, "Bu durum elle seçilemez; sonuçlar maç bitince işlenir.")
    if cp["status"] != "taslak" and set(data) - {"name", "note", "iddaa_no", "odds", "status"}:
        raise HTTPException(400, "Oynanmış kuponun tutarı değiştirilemez.")
    store.coupon_update(cid, **data)
    return _coupons_payload()


@app.delete("/api/coupons/{cid}")
def remove_coupon(cid: int):
    store.use(services.demo_mode())
    store.coupon_delete(cid)
    return _coupons_payload()


@app.post("/api/coupons/{cid}/items")
def add_item(cid: int, it: ItemIn):
    store.use(services.demo_mode())
    cp = store.coupon_get(cid)
    if not cp:
        raise HTTPException(404, "Kupon bulunamadı")
    if cp["status"] != "taslak":
        raise HTTPException(400, "Oynanmış kupona seçim eklenemez. Yeni bir kupon açın.")
    if not store.item_add(cid, it.model_dump()):
        raise HTTPException(409, "Bu maçtan kuponda zaten bir seçim var.")
    return _coupons_payload()


@app.patch("/api/coupon-items/{iid}")
def edit_item(iid: int, p: ItemPatch):
    store.use(services.demo_mode())
    store.item_update(iid, **{k: v for k, v in p.model_dump().items() if v is not None or k in p.model_fields_set})
    return _coupons_payload()


@app.delete("/api/coupon-items/{iid}")
def remove_item(iid: int):
    store.use(services.demo_mode())
    store.item_delete(iid)
    return _coupons_payload()


@app.get("/api/history")
def history(days: int = 90):
    demo_on = services.demo_mode()
    store.use(demo_on)
    flag = store.DATA / "demo_seeded"
    if demo_on and not flag.exists():
        _seed_demo_history()
        flag.touch()
    return {**store.history(days), "demo": demo_on}


# ---------------------------------------------------------------- sakatlık / kadro / API-Football tahmini
@app.get("/api/extra/{key}/{event_id}")
def extra(key: str, event_id: str, home: str, away: str, kickoff: str):
    tok = services.ALLOW_LIVE.set(True)  # kullanıcının açıkça istediği tek seferlik bilgi
    try:
        return _extra(key, event_id, home, away, kickoff)
    finally:
        services.ALLOW_LIVE.reset(tok)


def _extra(key, event_id, home, away, kickoff):
    if services.demo_mode():
        return demo.demo_extra(event_id, home, away)
    info = describe(key, key)
    if not info["af_id"]:
        raise HTTPException(404, "Bu lig istatistik servisine eşlenmemiş.")
    if not settings()["football_key"]:
        raise HTTPException(400, "API-Football anahtarı girilmemiş.")
    try:
        season = services.af_current_season(info["af_id"])
        d = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
        fx = services.af_fixtures(info["af_id"], season, (d - timedelta(days=1)).date().isoformat(),
                                  (d + timedelta(days=1)).date().isoformat())
    except ServiceError as e:
        raise HTTPException(502, str(e))
    mh = make_matcher([{"team": {"name": f["teams"]["home"]["name"]}, "fx": f} for f in fx])
    t = mh(home)
    if not t or not make_matcher([{"team": {"name": t["fx"]["teams"]["away"]["name"]}}])(away):
        raise HTTPException(404, "Maç API-Football fikstüründe bulunamadı.")
    near = d - _now() < timedelta(hours=2)
    return {"fixture": t["fx"]["fixture"]["id"], **services.af_fixture_extra(t["fx"]["fixture"]["id"], near)}


@app.middleware("http")
async def no_cache(request, call_next):
    """Tarayıcı eski arayüz dosyalarını saklamasın: her güncelleme hemen görünsün."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


# ---------------------------------------------------------------- geriye dönük test
@app.get("/api/tune")
def tune_list():
    from . import tune
    return {"saved": tune.load()}


@app.post("/api/tune")
def tune_run(keys: str, refresh: bool = False):
    """Seçilen ligler için ayarları ESPN sonuçlarıyla öğrenir (kredi harcamaz)."""
    from . import espn, tune
    if services.demo_mode():
        raise HTTPException(400, "Otomatik ayar gerçek sonuçlarla çalışır; demo modundan çıkın.")
    out = {}
    for key in [k for k in keys.split(",") if k][:20]:
        if key not in espn.SLUGS:
            out[key] = {"error": "Bu lig için sonuç kaynağı yok"}
            continue
        try:
            out[key] = tune.tune_league(key, refresh)
        except (ValueError, espn.EspnError) as e:
            out[key] = {"error": str(e)}
    return {"results": out}


@app.get("/api/backtest/options")
def backtest_options():
    from . import backtest
    return {"leagues": [{"div": k, "country": c, "name": n} for k, (c, n) in backtest.DIVS.items()],
            "seasons": backtest.season_codes(6), "stakes": backtest.STAKE_SOURCES, "odds_to_div": backtest.ODDS_TO_DIV,
            "saved": backtest.available(), "base": backtest.BASE, "sources": backtest.SOURCES, "models": backtest.MODELS,
            "has_football": bool(settings()["football_key"])}


@app.post("/api/backtest/upload")
async def backtest_upload(request: Request):
    """Tarayıcıdan indirilen football-data CSV dosyalarını ekler (ham dosya gövdesi)."""
    from . import backtest
    raw = await request.body()
    if not raw or len(raw) > 5_000_000:
        raise HTTPException(400, "Dosya boş ya da çok büyük.")
    try:
        return backtest.import_csv(raw)
    except ServiceError as e:
        raise HTTPException(400, str(e))


@app.get("/api/backtest")
def run_backtest(div: str, seasons: str, stake: str = "avg", weight: float = 0.6, goals: bool = True,
                 table: bool = True, form: bool = True, fs: float = 1.0, ts: float = 1.0, source: str = "fd",
                 model: str = "dc"):
    """football-data.co.uk ücretsiz CSV'leriyle test. API kredisi harcamaz. Sakatlık geçmiş veride yoktur."""
    from . import backtest
    codes = [c for c in seasons.split(",") if c][:8]
    if div not in backtest.DIVS or not codes:
        raise HTTPException(400, "Lig ve en az bir sezon seçin.")
    crit = _crit(goals, table, form, False, fs, ts, 1.0)
    if source == "af" and not settings()["football_key"]:
        raise HTTPException(400, "API-Football kaynağı için Ayarlar'dan API-Football anahtarını girin.")
    tok = services.ALLOW_LIVE.set(True)  # kullanıcının açıkça başlattığı test; sezon başına en fazla 1 istek
    try:
        res = backtest.run(div, codes, min(1.0, max(0.0, weight)), crit,
                           stake if stake in backtest.STAKE_SOURCES else "avg", source=source if source in backtest.SOURCES else "fd",
                           model=model if model in backtest.MODELS else "dc")
    finally:
        services.ALLOW_LIVE.reset(tok)
    if not res["predicted"]:
        raise HTTPException(502, "; ".join(res["messages"]) or "Seçilen sezonlarda tahmin edilecek maç bulunamadı.")
    return res


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
