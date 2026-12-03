"""Dixon-Coles gol modeli.

Her takım için hücum ve savunma gücü, ligin ev sahibi avantajı ve düşük skor düzeltmesi (rho),
geçmiş maçlardan ağırlıklı en çok olabilirlik ile bulunur. Yeni maçlar eskilerden daha ağırdır
(zaman azalması); önceki sezonlar da hesaba katılır. Dış kütüphane gerektirmez.
"""
from __future__ import annotations

import math
from datetime import datetime

XI = 0.0019      # günlük azalma: ~1 yıl önceki maç yarı ağırlıkta
PRIOR = 5.0      # az maçı olan takımı lig ortalamasına çeken sanal maç sayısı


def _tau(h, a, lh, la, rho):
    if h == 0 and a == 0:
        return 1 - lh * la * rho
    if h == 0 and a == 1:
        return 1 + lh * rho
    if h == 1 and a == 0:
        return 1 + la * rho
    if h == 1 and a == 1:
        return 1 - rho
    return 1.0


class DixonColes:
    def __init__(self, att, dfn, home, rho, avg, n):
        self.att, self.dfn, self.home, self.rho, self.avg, self.n = att, dfn, home, rho, avg, n

    def lambdas(self, h: str, a: str) -> tuple[float, float] | None:
        if h not in self.att or a not in self.att:
            return None
        return (self.att[h] * self.dfn[a] * self.home, self.att[a] * self.dfn[h])

    def known(self, team: str, min_w: float = 3.0) -> bool:
        return self.n.get(team, 0) >= min_w


def fit(matches: list[dict], on: datetime, xi: float = XI, iters: int = 40) -> DixonColes | None:
    """matches: {'date','home','away','h','a'} — yalnızca `on` tarihinden önceki maçlar kullanılır."""
    rows = []
    for m in matches:
        if m["date"] >= on:
            continue
        w = math.exp(-xi * (on - m["date"]).days)
        if w > 0.02:
            rows.append((m["home"], m["away"], m["h"], m["a"], w))
    if len(rows) < 30:
        return None
    teams = sorted({r[0] for r in rows} | {r[1] for r in rows})
    W = sum(r[4] for r in rows)
    avg = sum(r[4] * (r[2] + r[3]) for r in rows) / (2 * W)  # takım başına maç başı gol
    att = {t: 1.0 for t in teams}
    dfn = {t: 1.0 for t in teams}
    home = max(1.0, sum(r[4] * r[2] for r in rows) / max(1e-9, sum(r[4] * r[3] for r in rows)))
    nw = {t: 0.0 for t in teams}
    for h, a, *_, w in rows:
        nw[h] += w
        nw[a] += w
    base = math.sqrt(avg)
    for t in teams:  # başlangıç ölçeği: gol = att*dfn
        att[t] = dfn[t] = base
    for _ in range(iters):
        # hücum: atılan gol / beklenen (rakip savunması x ev avantajı)
        num = {t: PRIOR * avg for t in teams}
        den = {t: PRIOR * base for t in teams}
        for h, a, gh, ga, w in rows:
            num[h] += w * gh
            den[h] += w * dfn[a] * home
            num[a] += w * ga
            den[a] += w * dfn[h]
        att = {t: num[t] / den[t] for t in teams}
        num = {t: PRIOR * avg for t in teams}
        den = {t: PRIOR * base for t in teams}
        for h, a, gh, ga, w in rows:
            num[a] += w * gh
            den[a] += w * att[h] * home
            num[h] += w * ga
            den[h] += w * att[a]
        dfn = {t: num[t] / den[t] for t in teams}
        hn = sum(w * gh for _, _, gh, _, w in rows)
        hd = sum(w * att[h] * dfn[a] for h, a, _, _, w in rows)
        home = hn / hd if hd else 1.0
    # rho: düşük skorların (0-0, 1-0, 0-1, 1-1) düzeltmesi, ızgara araması
    best, best_ll = 0.0, -1e18
    low = [(att[h] * dfn[a] * home, att[a] * dfn[h], gh, ga, w) for h, a, gh, ga, w in rows if gh <= 1 and ga <= 1]
    for r100 in range(-20, 11):
        rho = r100 / 100
        ll = 0.0
        ok = True
        for lh, la, gh, ga, w in low:
            t = _tau(gh, ga, lh, la, rho)
            if t <= 0:
                ok = False
                break
            ll += w * math.log(t)
        if ok and ll > best_ll:
            best, best_ll = rho, ll
    return DixonColes(att, dfn, home, best, avg, nw)


def score_matrix_dc(lh: float, la: float, rho: float, n: int = 10) -> list[list[float]]:
    ph = [math.exp(-lh) * lh ** i / math.factorial(i) for i in range(n + 1)]
    pa = [math.exp(-la) * la ** j / math.factorial(j) for j in range(n + 1)]
    m = [[ph[i] * pa[j] * _tau(i, j, lh, la, rho) for j in range(n + 1)] for i in range(n + 1)]
    s = sum(map(sum, m))
    return [[v / s for v in row] for row in m]
