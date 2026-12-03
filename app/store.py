"""Tahmin kaydı ve sonuçlandırma (SQLite)."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
DB = DATA / "oran.db"


def use(demo: bool) -> None:
    """Demo kayıtları gerçek kayıtlarla karışmasın diye ayrı dosyada tutulur."""
    global DB
    DB = DATA / ("demo.db" if demo else "oran.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (
  pid TEXT PRIMARY KEY, event_id TEXT, sport_key TEXT, league TEXT, home TEXT, away TEXT,
  kickoff TEXT, market TEXT, code TEXT, label TEXT, prob REAL, price REAL, fair REAL,
  bookmaker TEXT, edge REAL, tier TEXT, source TEXT, created REAL,
  status TEXT DEFAULT 'bekliyor', score TEXT, ht_score TEXT, settled REAL
);
CREATE INDEX IF NOT EXISTS ix_status ON predictions(status);
"""


@contextmanager
def conn():
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    try:
        yield c
        c.commit()
    finally:
        c.close()


FIELDS = ["event_id", "sport_key", "league", "home", "away", "kickoff", "market", "code", "label",
          "prob", "price", "fair", "bookmaker", "edge", "tier", "source"]


def add(items: list[dict], allow_past: bool = False) -> int:
    """Aynı maç + aynı seçim ikinci kez kaydedilmez. Başlamış maçlar kaydedilmez."""
    now = datetime.now(timezone.utc).isoformat()
    n = 0
    with conn() as c:
        for it in items:
            if not it.get("kickoff") or (not allow_past and it["kickoff"] < now[:19]):
                continue
            pid = f"{it['event_id']}|{it['code']}"
            vals = [it.get(f) for f in FIELDS]
            cur = c.execute(f"INSERT OR IGNORE INTO predictions (pid,{','.join(FIELDS)},created) "
                            f"VALUES (?,{','.join('?' * len(FIELDS))},?)", [pid, *vals, it.get("created") or time.time()])
            n += cur.rowcount
    return n


def delete(pid: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM predictions WHERE pid=?", (pid,))


def pending() -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM predictions WHERE status='bekliyor'")]


def set_result(pid: str, status: str, score: str | None, ht: str | None = None) -> None:
    with conn() as c:
        c.execute("UPDATE predictions SET status=?, score=?, ht_score=?, settled=? WHERE pid=?",
                  (status, score, ht, time.time(), pid))


# ---------------------------------------------------------------- sonuçlandırma
def _res(h: int, a: int) -> str:
    return "1" if h > a else "X" if h == a else "2"


def settle_one(code: str, h: int, a: int, ht: tuple[int, int] | None = None) -> str | None:
    """'kazandı', 'kaybetti', 'iade' ya da (veri yetersizse) None döndürür."""
    win = lambda ok: "kazandı" if ok else "kaybetti"  # noqa: E731
    r, tot = _res(h, a), h + a
    if code in ("1", "X", "2"):
        return win(r == code)
    if code in ("1X", "X2", "12"):
        return win(r in code)
    if code == "KG+":
        return win(h > 0 and a > 0)
    if code == "KG-":
        return win(not (h > 0 and a > 0))
    if code[0] in "ÜA":
        line = float(code[1:])
        if tot == line:
            return "iade"
        return win(tot > line if code[0] == "Ü" else tot < line)
    if code.startswith("KS:"):
        x, y = code[3:].split("-")
        return win(h == int(x) and a == int(y))
    if code.startswith(("İY", "İYMS:")):
        if ht is None:
            return None
        if code.startswith("İYMS:"):
            want = code[5:]
            return win(f"{_res(*ht)}/{r}" == want)
        line = float(code[2:-1])
        return win(sum(ht) > line)
    return None


def count() -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]


def history(days: int = 90) -> dict:
    since = time.time() - days * 86400
    with conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM predictions WHERE created>=? ORDER BY kickoff DESC", (since,))]
    done = sorted([r for r in rows if r["status"] in ("kazandı", "kaybetti", "iade")], key=lambda r: r["kickoff"])

    def summary(rs):
        bets = [r for r in rs if r["status"] != "iade"]
        won = [r for r in bets if r["status"] == "kazandı"]
        profit = sum((r["price"] or r["fair"]) - 1 for r in won) - (len(bets) - len(won))
        exp = sum(r["prob"] for r in bets)
        return {"n": len(bets), "won": len(won), "hit": len(won) / len(bets) if bets else None,
                "expected_hit": exp / len(bets) if bets else None,
                "profit": round(profit, 2), "roi": profit / len(bets) if bets else None}

    curve, acc = [], 0.0
    for r in done:
        if r["status"] == "kazandı":
            acc += (r["price"] or r["fair"]) - 1
        elif r["status"] == "kaybetti":
            acc -= 1
        curve.append({"t": r["kickoff"], "v": round(acc, 2)})

    def group(key):
        out = {}
        for r in done:
            out.setdefault(r[key] or "—", []).append(r)
        return {k: summary(v) for k, v in out.items()}

    return {"rows": rows, "total": summary(done), "curve": curve, "by_tier": group("tier"),
            "by_market": group("market"), "by_source": group("source"),
            "pending": sum(1 for r in rows if r["status"] == "bekliyor")}


# ---------------------------------------------------------------- kuponlar
COUPON_SCHEMA = """
CREATE TABLE IF NOT EXISTS coupons (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, status TEXT DEFAULT 'taslak',
  stake REAL, odds REAL, iddaa_no TEXT, note TEXT, created REAL, played REAL, settled REAL, payout REAL
);
CREATE TABLE IF NOT EXISTS coupon_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, coupon_id INTEGER, event_id TEXT, sport_key TEXT, league TEXT,
  home TEXT, away TEXT, kickoff TEXT, market TEXT, code TEXT, label TEXT, prob REAL, price REAL, fair REAL,
  mac_kodu TEXT, mbs INTEGER, status TEXT DEFAULT 'bekliyor', score TEXT, ht_score TEXT,
  UNIQUE(coupon_id, event_id)
);
"""
COUPON_STATES = ("taslak", "oynandi", "kazandi", "kaybetti", "iptal")


@contextmanager
def cconn():
    with conn() as c:
        c.executescript(COUPON_SCHEMA)
        yield c


def coupons(include_items: bool = True) -> list[dict]:
    with cconn() as c:
        cs = [dict(r) for r in c.execute("SELECT * FROM coupons ORDER BY (status='taslak') DESC, id DESC")]
        if include_items:
            items = [dict(r) for r in c.execute("SELECT * FROM coupon_items ORDER BY kickoff")]
            by: dict[int, list] = {}
            for it in items:
                by.setdefault(it["coupon_id"], []).append(it)
            for cp in cs:
                cp["items"] = by.get(cp["id"], [])
    return cs


def coupon_create(name: str) -> int:
    with cconn() as c:
        cur = c.execute("INSERT INTO coupons (name, created) VALUES (?, ?)", (name, time.time()))
        return cur.lastrowid


def coupon_get(cid: int) -> dict | None:
    return next((x for x in coupons() if x["id"] == cid), None)


def coupon_update(cid: int, **kw) -> None:
    allowed = {"name", "status", "stake", "odds", "iddaa_no", "note", "played", "settled", "payout"}
    sets = {k: v for k, v in kw.items() if k in allowed}
    if not sets:
        return
    with cconn() as c:
        c.execute(f"UPDATE coupons SET {', '.join(k + '=?' for k in sets)} WHERE id=?", [*sets.values(), cid])


def coupon_delete(cid: int) -> None:
    with cconn() as c:
        c.execute("DELETE FROM coupon_items WHERE coupon_id=?", (cid,))
        c.execute("DELETE FROM coupons WHERE id=?", (cid,))


ITEM_FIELDS = ["event_id", "sport_key", "league", "home", "away", "kickoff", "market", "code", "label",
               "prob", "price", "fair", "mac_kodu", "mbs"]


def item_add(cid: int, it: dict) -> bool:
    """Aynı maçtan ikinci seçim eklenmez (iddaa'da bir kupona aynı maç bir kez girer)."""
    with cconn() as c:
        cur = c.execute(f"INSERT OR IGNORE INTO coupon_items (coupon_id,{','.join(ITEM_FIELDS)}) "
                        f"VALUES (?,{','.join('?' * len(ITEM_FIELDS))})", [cid, *[it.get(f) for f in ITEM_FIELDS]])
        return cur.rowcount > 0


def item_update(iid: int, **kw) -> None:
    sets = {k: v for k, v in kw.items() if k in ("price", "mac_kodu", "mbs")}
    if sets:
        with cconn() as c:
            c.execute(f"UPDATE coupon_items SET {', '.join(k + '=?' for k in sets)} WHERE id=?", [*sets.values(), iid])


def item_delete(iid: int) -> None:
    with cconn() as c:
        c.execute("DELETE FROM coupon_items WHERE id=?", (iid,))


def pending_items() -> list[dict]:
    """Oynanmış kuponlardaki sonuçlanmamış seçimler."""
    with cconn() as c:
        return [dict(r) for r in c.execute(
            "SELECT i.* FROM coupon_items i JOIN coupons k ON k.id=i.coupon_id "
            "WHERE k.status='oynandi' AND i.status='bekliyor'")]


def item_result(iid: int, status: str, score: str | None, ht: str | None = None) -> None:
    with cconn() as c:
        c.execute("UPDATE coupon_items SET status=?, score=?, ht_score=? WHERE id=?", (status, score, ht, iid))


def refresh_coupon_states() -> None:
    """Seçimleri sonuçlanan oynanmış kuponların durumunu ve ödemesini hesaplar."""
    for cp in coupons():
        if cp["status"] != "oynandi" or not cp["items"]:
            continue
        st = [i["status"] for i in cp["items"]]
        if "kaybetti" in st:
            coupon_update(cp["id"], status="kaybetti", payout=0.0, settled=time.time())
        elif all(s in ("kazandı", "iade", "sonuçsuz") for s in st):
            mult = 1.0
            for i in cp["items"]:
                if i["status"] == "kazandı":
                    mult *= i["price"] or i["fair"] or 1.0
            # kullanıcı toplam oranı elle girdiyse ve hiç iade yoksa onu kullan (iddaa'daki gerçek oran)
            if cp["odds"] and all(s == "kazandı" for s in st):
                mult = cp["odds"]
            coupon_update(cp["id"], status="kazandi", payout=round((cp["stake"] or 0) * mult, 2), settled=time.time())


def coupon_summary() -> dict:
    played = [c for c in coupons(False) if c["status"] in ("oynandi", "kazandi", "kaybetti")]
    done = [c for c in played if c["status"] in ("kazandi", "kaybetti")]
    staked = sum(c["stake"] or 0 for c in done)
    ret = sum(c["payout"] or 0 for c in done)
    return {"played": len(played), "open": len(played) - len(done), "won": sum(c["status"] == "kazandi" for c in done),
            "lost": sum(c["status"] == "kaybetti" for c in done), "staked": round(staked, 2),
            "returned": round(ret, 2), "profit": round(ret - staked, 2),
            "pending_stake": round(sum(c["stake"] or 0 for c in played if c["status"] == "oynandi"), 2)}
