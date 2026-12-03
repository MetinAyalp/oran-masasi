"""Testler için football-data.co.uk biçiminde örnek sezon CSV'si üretir (gerçek veri değildir)."""
import math
import random
from datetime import date, timedelta

from app.model import fair_probs, matrix_markets, score_matrix


def _pois(rnd, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rnd.random()
        if p <= L:
            return k
        k += 1


def season_csv(seed="T1", teams=18, start=date(2024, 8, 10), results=None):
    """seed: takım güçleri; results: sonuçların rastgeleliği (aynı lig, farklı sezon için farklı verin)."""
    srnd = random.Random(seed)
    names = [f"Takım {chr(65 + i)}" for i in range(teams)]
    att = {n: srnd.uniform(0.7, 1.4) for n in names}
    dfn = {n: srnd.uniform(0.7, 1.3) for n in names}
    rnd = random.Random(f"{seed}-{results}") if results is not None else srnd
    fixtures = [(h, a) for h in names for a in names if h != a]
    rnd.shuffle(fixtures)
    head = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HTR,PSH,PSD,PSA,AvgH,AvgD,AvgA,MaxH,MaxD,MaxA,P>2.5,P<2.5,Avg>2.5,Avg<2.5,Max>2.5,Max<2.5"
    lines = [head]
    for i, (h, a) in enumerate(fixtures):
        d = start + timedelta(days=i // (teams // 2) * 7)
        lh, la = att[h] * dfn[a] * 1.5, att[a] * dfn[h] * 1.15
        mk = matrix_markets(score_matrix(lh, la))
        def odds(ps, mg):
            return [round(1 / (p * mg), 2) for p in ps]
        noisy = fair_probs([1 / max(.02, p * rnd.uniform(.95, 1.05)) for p in mk["h2h"]])
        pin, avg, mx = odds(noisy, 1.03), odds(noisy, 1.06), odds(noisy, 1.01)
        ov = mk["over"]
        h1, a1 = _pois(rnd, lh * .45), _pois(rnd, la * .45)
        fh, fa = h1 + _pois(rnd, lh * .55), a1 + _pois(rnd, la * .55)
        r = "H" if fh > fa else "D" if fh == fa else "A"
        hr = "H" if h1 > a1 else "D" if h1 == a1 else "A"
        lines.append(",".join(map(str, ["T1", d.strftime("%d/%m/%Y"), h, a, fh, fa, r, h1, a1, hr, *pin, *avg, *mx,
                                         round(1 / (ov * 1.03), 2), round(1 / ((1 - ov) * 1.03), 2),
                                         round(1 / (ov * 1.06), 2), round(1 / ((1 - ov) * 1.06), 2),
                                         round(1 / (ov * 1.01), 2), round(1 / ((1 - ov) * 1.01), 2)])))
    return "\n".join(lines) + "\n"
