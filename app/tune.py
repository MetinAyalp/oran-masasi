"""Her lig için otomatik ayar.

Ligin son bir yıllık sonuçları (ESPN) üzerinde ileriye dönük test yapılır: her hafta yalnızca o
haftadan ÖNCEKİ maçlarla model kurulur ve o haftanın maçları tahmin edilir. Farklı ayarlar
(eski maçların ağırlığı, form ve puan durumu etkisi) aynı maçlarda yarıştırılır; en düşük hatayı
(log kaybı) veren ayar lig için kaydedilir. Kredi harcamaz.
"""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timedelta, timezone

from . import backtest, dc as dcm, espn
from .model import adjustments, make_crit, matrix_markets
from .store import DATA

FILE = DATA / "lig_ayarlari.json"
XIS = [0.0, 0.001, 0.0019, 0.003, 0.005]     # günlük azalma (0 = tüm maçlar eşit)
STRENGTHS = [0.0, 1.0, 2.0]                 # form ve puan durumu etkisi
TEST_DAYS = 210
MIN_MATCHES = 60


def load() -> dict:
    try:
        return json.loads(FILE.read_text("utf-8"))
    except Exception:
        return {}


def get(key: str) -> dict | None:
    return load().get(key)


def _save(key: str, v: dict):
    DATA.mkdir(exist_ok=True)
    allv = load()
    allv[key] = v
    FILE.write_text(json.dumps(allv, ensure_ascii=False, indent=1), "utf-8")


def _probs(lh, la, rho):
    m = matrix_markets(dcm.score_matrix_dc(lh, la, rho, 8))
    return m["h2h"], m["over"]


def evaluate(matches: list[dict], season_start: str | None, today: datetime) -> dict:
    """Tüm ayar birleşimlerini aynı maçlarda dener: {(xi, fs, ts): ölçüler}."""
    test_from = today - timedelta(days=TEST_DAYS)
    ss = datetime.fromisoformat(season_start) if season_start else None
    weeks: dict = {}
    for m in matches:
        if m["date"] >= test_from:
            weeks.setdefault(m["date"].date() - timedelta(days=m["date"].weekday()), []).append(m)
    # sezon içi puan durumu: her maç için o ana kadarki tablo (sonuç tahminden sonra eklenir)
    tables: dict = {}
    state = {}
    for m in matches:
        sk = "cur" if ss and m["date"] >= ss else "prev"
        rows = tables.setdefault(sk, {})
        h, a = rows.get(m["home"]), rows.get(m["away"])
        if m["date"] >= test_from and h and a and h["home"]["played"] and a["away"]["played"] \
                and h["all"]["played"] >= 4 and a["all"]["played"] >= 4:
            backtest._ranked(rows)
            state[id(m)] = (json.loads(json.dumps(h)), json.loads(json.dumps(a)))
        backtest._add(rows, m)

    combos = [(fs, ts) for fs in STRENGTHS for ts in STRENGTHS]
    acc: dict = {}
    for xi in XIS:
        per = {c: [0, 0.0, 0, 0.0, 0] for c in combos}   # n, ll1x2, doğru, llOU, doğruOU
        ids = None
        for wk in sorted(weeks):
            f = dcm.fit(matches, datetime(wk.year, wk.month, wk.day), xi=xi, iters=25)
            if not f:
                continue
            for m in weeks[wk]:
                if not (f.known(m["home"]) and f.known(m["away"])):
                    continue
                lh0, la0 = f.lambdas(m["home"], m["away"])
                o = 0 if m["h"] > m["a"] else 1 if m["h"] == m["a"] else 2
                over = m["h"] + m["a"] > 2.5
                st = state.get(id(m))
                for fs, ts in combos:
                    lh, la = lh0, la0
                    if st and (fs or ts):
                        crit = make_crit(form=fs > 0, table=ts > 0, injuries=False, fs=fs, ts=ts)
                        mh, ma, _ = adjustments(st[0], st[1], None, None, crit)
                        lh, la = max(.15, lh * mh), max(.15, la * ma)
                    p, po = _probs(lh, la, f.rho)
                    r = per[(fs, ts)]
                    r[0] += 1
                    r[1] -= math.log(max(p[o], 1e-6))
                    r[2] += int(max(range(3), key=lambda i: p[i]) == o)
                    r[3] -= math.log(max(po if over else 1 - po, 1e-6))
                    r[4] += int((po > .5) == over)
        for c, r in per.items():
            if r[0]:
                acc[(xi, *c)] = {"n": r[0], "ll": r[1] / r[0], "acc": r[2] / r[0],
                                 "ll_ou": r[3] / r[0], "acc_ou": r[4] / r[0]}
    return acc


def tune_league(key: str, refresh: bool = False, today: datetime | None = None) -> dict:
    today = today or datetime.now(timezone.utc).replace(tzinfo=None)
    r = espn.results(key, refresh, today=today.date())
    if not r:
        raise ValueError("Bu lig için sonuç verisi yok")
    res = evaluate(r["matches"], r["season_start"], today)
    if not res:
        raise ValueError("Ayar için yeterli maç yok")
    score = lambda v: v["ll"] + v["ll_ou"]  # noqa: E731
    default = res.get((dcm.XI, 1.0, 1.0))
    best_k = min(res, key=lambda k: score(res[k]))
    best = res[best_k]
    out = {
        "xi": best_k[0], "fs": best_k[1], "ts": best_k[2], "n": best["n"],
        "best": {k: round(v, 4) for k, v in best.items() if k != "n"},
        "default": {k: round(v, 4) for k, v in default.items() if k != "n"} if default else None,
        "at": time.time(), "enough": best["n"] >= MIN_MATCHES,
    }
    if out["enough"]:
        _save(key, out)
    return out
