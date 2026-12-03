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
