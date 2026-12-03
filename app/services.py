"""Dış servis istemcileri, disk önbelleği ve ayarlar."""
from __future__ import annotations

import hashlib
import json
import os
import time
from contextvars import ContextVar
from datetime import date
from pathlib import Path

import httpx
from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
CACHE = ROOT / "cache"
CACHE.mkdir(exist_ok=True)

ODDS_BASE = "https://api.the-odds-api.com/v4"
AF_BASE = "https://v3.football.api-sports.io"

QUOTA_FILE = CACHE / "quota.json"
try:
    QUOTA = json.loads(QUOTA_FILE.read_text("utf-8"))
except Exception:
    QUOTA = {"odds": None, "football": None}


def _save_quota():
    try:
        QUOTA_FILE.write_text(json.dumps(QUOTA), "utf-8")
    except Exception:
        pass


class ServiceError(Exception):
    pass


def settings() -> dict:
    env = {**os.environ, **{k: v for k, v in (dotenv_values(ENV) if ENV.exists() else {}).items() if v is not None}}

    def num(k, d):
        try:
            return max(1, int(env.get(k) or d))
        except ValueError:
            return d

    return {
        "odds_key": (env.get("ODDS_API_KEY") or "").strip(),
        "football_key": (env.get("API_FOOTBALL_KEY") or "").strip(),
        "regions": (env.get("ODDS_REGIONS") or "eu").strip(),
        "odds_ttl": num("ODDS_CACHE_MINUTES", 120),
        "odds_reserve": num("ODDS_RESERVE", 50),
        "injuries": (env.get("USE_INJURIES") or "1").strip().lower() not in ("0", "false", "hayir"),
        "football_reserve": num("FOOTBALL_RESERVE", 10),
        "stats_ttl": num("STATS_CACHE_HOURS", 12),
        "data_mode": (env.get("DATA_MODE") or "kayitli").strip().lower(),
    }


def save_settings(data: dict) -> None:
    ENV.touch(exist_ok=True)
    names = {"odds_key": "ODDS_API_KEY", "football_key": "API_FOOTBALL_KEY", "regions": "ODDS_REGIONS",
             "odds_ttl": "ODDS_CACHE_MINUTES", "stats_ttl": "STATS_CACHE_HOURS",
             "odds_reserve": "ODDS_RESERVE", "football_reserve": "FOOTBALL_RESERVE", "injuries": "USE_INJURIES",
             "data_mode": "DATA_MODE"}
    for k, env in names.items():
        if k in data and data[k] is not None:
            set_key(str(ENV), env, str(data[k]).strip(), quote_mode="never")


MODES = ("demo", "kayitli", "canli")
# Kayıtlı modda tek bir isteğin canlı veri çekmesine izin verir ("bir kez canlı çek" düğmesi)
ALLOW_LIVE: ContextVar[bool] = ContextVar("allow_live", default=False)


class NoSnapshot(ServiceError):
    """Kayıtlı modda istenen veri daha önce hiç çekilmemiş."""


def data_mode() -> str:
    """demo: örnek veri; kayitli: yalnızca daha önce çekilmiş veri (kredi harcamaz); canli: servisten günceller."""
    s = settings()
    if not s["odds_key"]:
        return "demo"
    return s["data_mode"] if s["data_mode"] in MODES else "kayitli"


def demo_mode() -> bool:
    return data_mode() == "demo"


def offline() -> bool:
    return data_mode() == "kayitli" and not ALLOW_LIVE.get()


# ---------------------------------------------------------------- önbellek
def _cpath(name: str) -> Path:
    return CACHE / (hashlib.sha1(name.encode()).hexdigest()[:20] + ".json")


def cached(name: str, ttl_seconds: float, fn, refresh: bool = False):
    p = _cpath(name)
    if offline():  # kayıtlı mod: süresi dolmuş olsa da kayıtlı veriyi kullan, asla istek atma
        if p.exists():
            try:
                data = json.loads(p.read_text("utf-8"))
                return data["v"], data["t"]
            except Exception:
                pass
        raise NoSnapshot("Bu veri için kayıt yok. Kayıtlı modda istek atılmaz; bir kez canlı çekmeniz gerekir.")
    if not refresh and p.exists():
        try:
            data = json.loads(p.read_text("utf-8"))
            if time.time() - data["t"] < ttl_seconds:
                return data["v"], data["t"]
        except Exception:
            pass
    try:
        v = fn()
    except ServiceError:
        # servis hata verirse eski veriyi göster
        if p.exists():
            data = json.loads(p.read_text("utf-8"))
            return data["v"], data["t"]
        raise
    t = time.time()
    p.write_text(json.dumps({"t": t, "v": v}, ensure_ascii=False), "utf-8")
    return v, t


# ---------------------------------------------------------------- The Odds API
def _guard(name: str, reserve: int, label: str):
    q = QUOTA.get(name) or {}
    try:
        rem = int(float(q.get("remaining")))
    except (TypeError, ValueError):
        return
    if rem <= reserve:
        raise ServiceError(f"{label} kredi koruması: kalan {rem}, sınır {reserve}. Yeni istek atılmadı; "
                           "önbellekteki veriler gösteriliyor. Sınırı Ayarlar'dan değiştirebilirsiniz.")


def _odds_get(path: str, free: bool = False, **params):
    s = settings()
    if not s["odds_key"]:
        raise ServiceError("The Odds API anahtarı girilmemiş.")
    if not free:
        if offline():
            raise NoSnapshot("Kayıtlı veri modunda The Odds API'ye istek atılmaz.")
        _guard("odds", s["odds_reserve"], "The Odds API")
    try:
        r = httpx.get(f"{ODDS_BASE}{path}", params={"apiKey": s["odds_key"], **params}, timeout=20)
    except httpx.HTTPError as e:
        raise ServiceError(f"The Odds API'ye ulaşılamadı: {e}") from e
    rem = r.headers.get("x-requests-remaining")
    if rem is not None:
        QUOTA["odds"] = {"remaining": rem, "used": r.headers.get("x-requests-used"), "t": time.time()}
        _save_quota()
    if r.status_code == 401:
        raise ServiceError("The Odds API anahtarı geçersiz.")
    if r.status_code == 429:
        raise ServiceError("The Odds API kotası doldu.")
    if r.status_code >= 400:
        raise ServiceError(f"The Odds API hatası ({r.status_code}): {r.text[:200]}")
    return r.json()


def odds_sports():
    data = _odds_get("/sports/", free=True)
    return [s for s in data if s.get("group") == "Soccer" and not s.get("has_outrights")]


def odds_events(sport_key: str):
    s = settings()
    return _odds_get(f"/sports/{sport_key}/odds/", regions=s["regions"], markets="h2h,totals",
                     oddsFormat="decimal", dateFormat="iso")


def odds_scores(sport_key: str, refresh: bool = False):
    """Son 3 günün biten maç skorları (2 kredi). 6 saat önbellek."""
    v, _ = cached(f"scores:{sport_key}", 6 * 3600, lambda: _odds_get(f"/sports/{sport_key}/scores/", daysFrom=3,
                                                                 dateFormat="iso"), refresh)
    return v


# ---------------------------------------------------------------- API-Football
def _af_get(path: str, free: bool = False, **params):
    s = settings()
    if not s["football_key"]:
        raise ServiceError("API-Football anahtarı girilmemiş.")
    if not free and offline():
        raise NoSnapshot("Kayıtlı veri modunda API-Football'a istek atılmaz.")
    if not free and (QUOTA.get("football") or {}).get("day") == date.today().isoformat():  # günlük kota her gün sıfırlanır
        _guard("football", s["football_reserve"], "API-Football")
    try:
        r = httpx.get(f"{AF_BASE}{path}", params=params, headers={"x-apisports-key": s["football_key"]}, timeout=20)
    except httpx.HTTPError as e:
        raise ServiceError(f"API-Football'a ulaşılamadı: {e}") from e
    rem = r.headers.get("x-ratelimit-requests-remaining")
    if rem is not None:
        QUOTA["football"] = {"remaining": rem, "limit": r.headers.get("x-ratelimit-requests-limit"),
                             "day": date.today().isoformat(), "t": time.time()}
        _save_quota()
    if r.status_code >= 400:
        raise ServiceError(f"API-Football hatası ({r.status_code})")
    js = r.json()
    errs = js.get("errors")
    if errs:
        msg = "; ".join(f"{v}" for v in (errs.values() if isinstance(errs, dict) else errs))
        raise ServiceError(f"API-Football: {msg}")
    return js.get("response", [])


def af_current_season(league_id: int) -> int:
    def fetch():
        resp = _af_get("/leagues", id=league_id, current="true")
        for item in resp:
            for s in item.get("seasons", []):
                if s.get("current"):
                    return s["year"]
        raise ServiceError("Güncel sezon bulunamadı")

    try:
        v, _ = cached(f"season:{league_id}", 7 * 86400, fetch)
        return v
    except ServiceError:
        d = date.today()
        return d.year if d.month >= 7 else d.year - 1


def af_standings(league_id: int, refresh: bool = False):
    s = settings()
    season = af_current_season(league_id)

    def fetch():
        resp = _af_get("/standings", league=league_id, season=season)
        if not resp:
            return []
        groups = resp[0]["league"]["standings"]
        return [t for g in groups for t in g]

    v, t = cached(f"standings:{league_id}:{season}", s["stats_ttl"] * 3600, fetch, refresh)
    return v, t, season


def af_fixtures(league_id: int, season: int, frm: str, to: str):
    """Bir ligin tarih aralığındaki maçları (fikstür numarası, ilk yarı skoru için). 6 saat önbellek."""
    v, _ = cached(f"fixtures:{league_id}:{season}:{frm}:{to}", 6 * 3600,
                  lambda: _af_get("/fixtures", league=league_id, season=season, **{"from": frm, "to": to}))
    return v


def af_fixture_extra(fixture_id: int, near_kickoff: bool):
    """Sakatlıklar, API-Football'un kendi tahmini ve (maça 2 saatten az varsa) ilk 11'ler."""
    out = {}
    for name, path, ttl in (("injuries", "/injuries", 6 * 3600), ("prediction", "/predictions", 12 * 3600)):
        try:
            out[name], _ = cached(f"{name}:{fixture_id}", ttl, lambda p=path: _af_get(p, fixture=fixture_id))
        except ServiceError as e:
            out[name + "_error"] = str(e)
    if near_kickoff:
        try:
            out["lineups"], _ = cached(f"lineups:{fixture_id}", 900, lambda: _af_get("/fixtures/lineups", fixture=fixture_id))
        except ServiceError as e:
            out["lineups_error"] = str(e)
    return out


def af_injuries_on(league_id: int, season: int, day: str):
    """Bir ligin belirli bir gündeki maçları için bildirilen sakatlık ve cezalar (1 istek, 6 saat önbellek)."""
    v, _ = cached(f"inj:{league_id}:{season}:{day}", 6 * 3600,
                  lambda: _af_get("/injuries", league=league_id, season=season, date=day))
    return v


def refresh_quota() -> dict:
    """Kalan istek haklarını kota harcamadan okur: The Odds API'de lig listesi, API-Football'da /status ücretsizdir."""
    s, errors = settings(), {}
    if s["odds_key"]:
        try:
            _odds_get("/sports/", free=True)
        except ServiceError as e:
            errors["odds"] = str(e)
    if s["football_key"]:
        try:
            st = _af_get("/status", free=True)
            req = (st or {}).get("requests") or {}
            if "limit_day" in req:
                QUOTA["football"] = {"remaining": str(int(req["limit_day"]) - int(req.get("current", 0))),
                                     "limit": str(req["limit_day"]), "used": str(req.get("current", 0)),
                                     "day": date.today().isoformat(), "t": time.time(),
                                     "plan": ((st.get("subscription") or {}).get("plan"))}
                _save_quota()
        except ServiceError as e:
            errors["football"] = str(e)
    return errors
