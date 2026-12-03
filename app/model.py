"""Analiz motoru: oranlardan olasılık, Poisson modeli, birleşik tahmin ve değer hesabı."""
from __future__ import annotations

import math
from collections import Counter
from statistics import mean

MAX_GOALS = 10


# ---------------------------------------------------------------- oranlar
def fair_probs(prices: list[float], method: str = "shin") -> list[float]:
    """Bahis sitesinin kâr payını ayıklar.

    shin: Shin yöntemi. Siteler kâr payını en çok sürpriz (yüksek oranlı) seçeneklere yükler;
    bu yöntem bunu hesaba katar, favorinin olasılığını orantılı yönteme göre biraz yükseltir.
    oran: klasik orantılı yöntem.
    """
    inv = [1.0 / p for p in prices if p and p > 1.0]
    if len(inv) != len(prices):
        return []
    s = sum(inv)
    if method != "shin" or s <= 1.0:
        return [x / s for x in inv]

    def probs(z):
        return [(math.sqrt(z * z + 4 * (1 - z) * q * q / s) - z) / (2 * (1 - z)) for q in inv]
    lo, hi = 0.0, 0.5
    for _ in range(60):  # toplam olasılık 1 olacak şekilde z (içeriden bilgi payı) aranır
        z = (lo + hi) / 2
        if sum(probs(z)) > 1:
            lo = z
        else:
            hi = z
    p = probs((lo + hi) / 2)
    t = sum(p)
    return [x / t for x in p]


# keskin (kâr payı düşük, profesyonel oyuncuların fiyatladığı) siteler ortalamada daha ağır sayılır
SHARP = {"pinnacle": 4.0, "betfair": 2.0, "betfair exchange": 2.0, "matchbook": 2.0, "smarkets": 2.0}


def book_weight(name: str) -> float:
    n = (name or "").lower()
    return next((w for k, w in SHARP.items() if n.startswith(k)), 1.0)


def _wmean(pairs):
    tw = sum(w for _, w in pairs)
    return sum(v * w for v, w in pairs) / tw


def margin(prices: list[float]) -> float:
    return sum(1.0 / p for p in prices) - 1.0


def _h2h_prices(market: dict, home: str, away: str) -> list[float] | None:
    by = {o["name"]: o["price"] for o in market.get("outcomes", [])}
    if home in by and away in by and "Draw" in by:
        return [by[home], by["Draw"], by[away]]
    return None


def _totals(market: dict) -> dict[float, tuple[float, float]]:
    out: dict[float, dict[str, float]] = {}
    for o in market.get("outcomes", []):
        pt = o.get("point")
        if pt is None:
            continue
        out.setdefault(float(pt), {})[o["name"]] = o["price"]
    return {pt: (v["Over"], v["Under"]) for pt, v in out.items() if "Over" in v and "Under" in v}


def market_summary(event: dict) -> dict:
    """Tüm bahis sitelerinden ortalama adil olasılık, en iyi oran ve marj."""
    home, away = event["home_team"], event["away_team"]
    h2h_fair, h2h_rows, best = [], [], [None, None, None]
    tot_rows: dict[float, list] = {}
    for bm in event.get("bookmakers", []):
        row = {"bookmaker": bm.get("title", bm.get("key")), "h2h": None, "totals": {}}
        for m in bm.get("markets", []):
            if m["key"] == "h2h":
                pr = _h2h_prices(m, home, away)
                if pr:
                    fp = fair_probs(pr)
                    if fp:
                        h2h_fair.append((fp, book_weight(row["bookmaker"])))
                        row["h2h"] = pr
                        row["margin"] = round(margin(pr) * 100, 2)
                        for i, p in enumerate(pr):
                            if best[i] is None or p > best[i]["price"]:
                                best[i] = {"price": p, "bookmaker": row["bookmaker"]}
            elif m["key"] == "totals":
                for pt, (ov, un) in _totals(m).items():
                    tot_rows.setdefault(pt, []).append((ov, un, row["bookmaker"]))
                    row["totals"][str(pt)] = [ov, un]
        if row["h2h"] or row["totals"]:
            h2h_rows.append(row)

    res: dict = {"bookmakers": h2h_rows, "count": len(h2h_rows)}
    if h2h_fair:
        res["h2h"] = {
            "fair": [_wmean([(x[i], w) for x, w in h2h_fair]) for i in range(3)],
            "sharp": next((r["bookmaker"] for r in h2h_rows if r.get("h2h") and book_weight(r["bookmaker"]) > 1), None),
            "best": best,
            "avg_margin": round(mean(r["margin"] for r in h2h_rows if r.get("margin") is not None), 2),
        }
    if tot_rows:
        # en çok sitenin verdiği çizgi; eşitlikte 2.5'e en yakın olan
        line = max(tot_rows, key=lambda p: (len(tot_rows[p]), -abs(p - 2.5)))
        rows = tot_rows[line]
        fair_over = _wmean([(fair_probs([o, u])[0], book_weight(b)) for o, u, b in rows])
        bo = max(rows, key=lambda r: r[0])
        bu = max(rows, key=lambda r: r[1])
        res["totals"] = {
            "line": line,
            "fair": [fair_over, 1 - fair_over],
            "best": [{"price": bo[0], "bookmaker": bo[2]}, {"price": bu[1], "bookmaker": bu[2]}],
            "lines": sorted(tot_rows),
        }
    return res


# ---------------------------------------------------------------- Poisson
def _pois(k: int, lam: float) -> float:
    return math.exp(-lam) * lam**k / math.factorial(k)


def score_matrix(lh: float, la: float, n: int = MAX_GOALS) -> list[list[float]]:
    ph = [_pois(i, lh) for i in range(n + 1)]
    pa = [_pois(j, la) for j in range(n + 1)]
    return [[ph[i] * pa[j] for j in range(n + 1)] for i in range(n + 1)]


def matrix_markets(m: list[list[float]], line: float = 2.5) -> dict:
    n = len(m)
    hw = sum(m[i][j] for i in range(n) for j in range(n) if i > j)
    dr = sum(m[i][i] for i in range(n))
    aw = sum(m[i][j] for i in range(n) for j in range(n) if i < j)
    over = sum(m[i][j] for i in range(n) for j in range(n) if i + j > line)
    btts = sum(m[i][j] for i in range(1, n) for j in range(1, n))
    tot = hw + dr + aw
    scores = sorted(((m[i][j], f"{i}-{j}") for i in range(6) for j in range(6)), reverse=True)[:6]
    return {
        "h2h": [hw / tot, dr / tot, aw / tot],
        "over": over / tot,
        "btts": btts / tot,
        "top_scores": [{"score": s, "p": p / tot} for p, s in scores],
        "grid": [[round(m[i][j] / tot, 4) for j in range(6)] for i in range(6)],
    }


HT_SHARE = 0.45  # gollerin yaklaşık %45'i ilk yarıda atılır


def halftime_markets(lh: float, la: float) -> dict:
    """İlk yarı / maç sonucu ve ilk yarı gol olasılıkları.

    İlk ve ikinci yarı golleri ayrı Poisson süreçleri sayılır (ilk yarı payı HT_SHARE).
    """
    n = 7
    h1 = score_matrix(lh * HT_SHARE, la * HT_SHARE, n)
    h2 = score_matrix(lh * (1 - HT_SHARE), la * (1 - HT_SHARE), n)

    def res(a, b):
        return "1" if a > b else "X" if a == b else "2"

    htft: dict[str, float] = {}
    for i in range(n + 1):
        for j in range(n + 1):
            p1 = h1[i][j]
            if p1 < 1e-7:
                continue
            ht = res(i, j)
            for k in range(n + 1):
                for m in range(n + 1):
                    p = p1 * h2[k][m]
                    if p < 1e-9:
                        continue
                    key = f"{ht}/{res(i + k, j + m)}"
                    htft[key] = htft.get(key, 0.0) + p
    tot = sum(htft.values())
    htft = {k: v / tot for k, v in htft.items()}
    t1 = sum(h1[i][j] for i in range(n + 1) for j in range(n + 1))
    ht_goals = [sum(h1[i][j] for i in range(n + 1) for j in range(n + 1) if i + j == g) / t1 for g in range(3)]
    ht_res = [sum(v for k, v in htft.items() if k.startswith(r + "/")) for r in "1X2"]
    return {
        "htft": {k: round(v, 5) for k, v in sorted(htft.items(), key=lambda x: -x[1])},
        "ht_over05": 1 - ht_goals[0], "ht_over15": 1 - ht_goals[0] - ht_goals[1], "ht_h2h": ht_res,
    }


def _shrink(raw: float, n: int, k: float = 4.0) -> float:
    """Az maç oynanmışsa gücü lig ortalamasına (1.0) doğru çeker."""
    return (n * raw + k) / (n + k)


def league_profile(standings: list[dict]) -> dict | None:
    hg = sum(t["home"]["goals"]["for"] for t in standings)
    ag = sum(t["away"]["goals"]["for"] for t in standings)
    hp = sum(t["home"]["played"] for t in standings)
    ap = sum(t["away"]["played"] for t in standings)
    if hp < 5 or ap < 5:
        return None
    return {"home_avg": hg / hp, "away_avg": ag / ap}


def team_lambdas(home: dict, away: dict, prof: dict) -> tuple[float, float]:
    """Ev/deplasman hücum-savunma güçlerinden beklenen goller."""
    H, A = prof["home_avg"], prof["away_avg"]

    def rate(goals: float, played: int, base: float) -> float:
        return _shrink((goals / played) / base if played else 1.0, played)

    hp, ap = home["home"]["played"], away["away"]["played"]
    att_h = rate(home["home"]["goals"]["for"], hp, H)
    def_h = rate(home["home"]["goals"]["against"], hp, A)
    att_a = rate(away["away"]["goals"]["for"], ap, A)
    def_a = rate(away["away"]["goals"]["against"], ap, H)
    return max(0.15, att_h * def_a * H), max(0.15, att_a * def_h * A)


def implied_lambdas(h2h_fair: list[float], over_fair: float | None, line: float = 2.5) -> tuple[float, float]:
    """İstatistik yoksa: oranlarla en iyi örtüşen Poisson parametrelerini bulur."""
    best, err = (1.4, 1.1), 1e9
    for t10 in range(10, 51):  # toplam gol 1.0-5.0
        tot = t10 / 10
        for s100 in range(15, 86, 2):  # ev payı
            lh, la = tot * s100 / 100, tot * (1 - s100 / 100)
            mk = matrix_markets(score_matrix(lh, la, 8), line)
            e = (mk["h2h"][0] - h2h_fair[0]) ** 2 + (mk["h2h"][2] - h2h_fair[2]) ** 2
            if over_fair is not None:
                e += (mk["over"] - over_fair) ** 2
            else:
                e += 0.002 * (tot - 2.6) ** 2  # çizgi yoksa tipik gol ortalamasına hafif çekim
            if e < err:
                best, err = (lh, la), e
    return best


# ---------------------------------------------------------------- birleşik tahmin
def form_points(form: str | None) -> float | None:
    if not form:
        return None
    pts = {"W": 3, "D": 1, "L": 0}
    f = [pts[c] for c in form[-5:] if c in pts]
    return round(sum(f) / (3 * len(f)), 3) if f else None


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _pct(x):
    return f"%{x * 100:.0f}"


def injury_weight(items: list[dict]) -> float:
    """Oynamayacak = 1, şüpheli = 0.5."""
    return sum(1.0 if (i.get("type") or "").startswith("Missing") else 0.5 for i in items)


DEFAULT_CRIT = {"goals": True, "table": True, "form": True, "injuries": False, "auto": True, "fs": 1.0, "ts": 1.0, "is": 1.0}
CRIT_NAMES = {"goals": "sezon gol ortalamaları", "table": "puan durumu", "form": "son 5 maç formu", "injuries": "sakatlık ve cezalar"}


def make_crit(**kw) -> dict:
    c = dict(DEFAULT_CRIT)
    for k, v in kw.items():
        if k in c and v is not None:
            c[k] = bool(v) if isinstance(DEFAULT_CRIT[k], bool) else _clamp(float(v), 0.0, 2.0)
    return c


def adjustments(st_h, st_a, inj_h, inj_a, crit=None):
    """Seçili kriterlere göre (form, puan ortalaması, sakatlık) gol beklentisi çarpanları."""
    crit = crit or DEFAULT_CRIT
    mh = ma = 1.0
    notes = []
    fh, fa = form_points(st_h.get("form")) if st_h else None, form_points(st_a.get("form")) if st_a else None
    if crit["form"] and crit["fs"] > 0 and fh is not None and fa is not None:
        g, cap = 0.16 * crit["fs"], 0.08 * crit["fs"]
        kh, ka = _clamp(1 + g * (fh - 0.45), 1 - cap, 1 + cap), _clamp(1 + g * (fa - 0.45), 1 - cap, 1 + cap)
        mh, ma = mh * kh, ma * ka
        notes.append(("form", kh, ka))
    if crit["table"] and crit["ts"] > 0 and st_h and st_a and st_h["all"]["played"] and st_a["all"]["played"]:
        d = st_h["points"] / st_h["all"]["played"] - st_a["points"] / st_a["all"]["played"]
        cap = 0.06 * crit["ts"]
        k = _clamp(1 + 0.04 * crit["ts"] * d, 1 - cap, 1 + cap)
        mh, ma = mh * k, ma / k
        notes.append(("puan", k, 1 / k))
    if crit["injuries"] and crit["is"] > 0 and inj_h is not None and inj_a is not None:
        wh, wa = injury_weight(inj_h) * crit["is"], injury_weight(inj_a) * crit["is"]
        ah, aa = max(0.85, 1 - 0.025 * wh), max(0.85, 1 - 0.025 * wa)   # eksik oyuncu hücumu zayıflatır
        dh, da = min(1.08, 1 + 0.012 * wh), min(1.08, 1 + 0.012 * wa)   # ve rakibin işini kolaylaştırır
        mh, ma = mh * ah * da, ma * aa * dh
        notes.append(("sakatlık", ah * da, aa * dh))
    return mh, ma, notes


def explain(home, away, mkt, st_h, st_a, prof, inj_h, inj_a, lh, la, source, notes, pm, crit=None):
    """Maç panelinde gösterilecek kısa gerekçeler (yalnızca seçili kriterler)."""
    crit = crit or DEFAULT_CRIT
    out = []
    if "h2h" in mkt:
        f = mkt["h2h"]["fair"]
        sharp = mkt["h2h"].get("sharp")
        out.append({"k": "Piyasa", "t": f"{mkt['count']} bahis sitesinin kâr payı (Shin yöntemiyle) ayıklanmış ortalaması"
                                         f"{f', {sharp} daha ağır sayıldı' if sharp else ''}: "
                                         f"ev {_pct(f[0])}, beraberlik {_pct(f[1])}, deplasman {_pct(f[2])}."})
    if st_h and st_a and prof:
        hh, aa = st_h["home"], st_a["away"]
        if crit["goals"]:
            out.append({"k": "Sezon", "t": f"{home} bu sezon evde {hh['played']} maçta maç başı {hh['goals']['for'] / max(1, hh['played']):.1f} gol attı, "
                                       f"{hh['goals']['against'] / max(1, hh['played']):.1f} yedi. {away} deplasmanda {aa['played']} maçta "
                                       f"{aa['goals']['for'] / max(1, aa['played']):.1f} attı, {aa['goals']['against'] / max(1, aa['played']):.1f} yedi "
                                       f"(lig ortalaması: ev {prof['home_avg']:.2f}, deplasman {prof['away_avg']:.2f})."})

        def rec(t):
            a = t["all"]
            ppg = t["points"] / a["played"] if a["played"] else 0
            return f"{t.get('rank', '?')}. sıra, {t.get('points')} puan ({a.get('win', 0)}G {a.get('draw', 0)}B {a.get('lose', 0)}M, maç başı {ppg:.2f})"
        if crit["table"]:
            out.append({"k": "Puan durumu", "t": f"{home}: {rec(st_h)}. {away}: {rec(st_a)}."})
        if crit["form"] and st_h.get("form") and st_a.get("form"):
            tr = str.maketrans("WDL", "GBM")
            out.append({"k": "Form", "t": f"Son 5 maç: {home} {st_h['form'][-5:].translate(tr)}, "
                                          f"{away} {st_a['form'][-5:].translate(tr)} (G galibiyet, B beraberlik, M mağlubiyet)."})
    if source == "dixon-coles" and crit["goals"]:
        out.append({"k": "Dixon-Coles", "t": f"Son bir yılın maçlarından (yeniler daha ağır) hesaplanan hücum-savunma güçlerine göre "
                                             f"beklenen gol: {home} {lh:.2f}, {away} {la:.2f}."})
    if not crit["injuries"]:
        pass
    elif inj_h is None or inj_a is None:
        out.append({"k": "Sakatlık", "t": "Sakatlık verisi alınamadı (API-Football anahtarı ya da kota)."})
    else:
        def lst(items):
            miss = [i["name"] for i in items if (i.get("type") or "").startswith("Missing")]
            q = [i["name"] for i in items if not (i.get("type") or "").startswith("Missing")]
            parts = []
            if miss:
                parts.append(f"{len(miss)} eksik ({', '.join(miss[:4])}{'…' if len(miss) > 4 else ''})")
            if q:
                parts.append(f"{len(q)} şüpheli")
            return ", ".join(parts) or "eksik yok"
        out.append({"k": "Sakatlık", "t": f"{home}: {lst(inj_h)}. {away}: {lst(inj_a)}."})
    if notes:
        eff = []
        names = {"form": "form", "puan": "puan ortalaması", "sakatlık": "sakatlıklar"}
        for n, a, b in notes:
            if abs(a - 1) >= 0.01 or abs(b - 1) >= 0.01:
                eff.append(f"{names[n]} ev {(a - 1) * 100:+.0f}% / dep {(b - 1) * 100:+.0f}%")
        if eff:
            out.append({"k": "Düzeltme", "t": "Gol beklentisine etkisi: " + "; ".join(eff) + "."})
    if source == "oran":
        out.append({"k": "Model", "t": "Gol beklentisi oranlardan türetildi" + (
            " (sezon gol ortalamaları kriteri kapalı)." if not crit["goals"] else " (bu maç için takım istatistiği eşlenemedi).")})
    off = [CRIT_NAMES[k] for k in ("goals", "table", "form", "injuries") if not crit[k]]
    if off:
        out.append({"k": "Kapalı", "t": "Hesaba katılmayan kriterler: " + ", ".join(off) + "."})
    top = pm["top_scores"][0]
    out.append({"k": "Sonuç", "t": f"Gol beklentisi {home} {lh:.2f} – {away} {la:.2f}. En olası skor {top['score']} ({_pct(top['p'])})."})
    return out


def analyse(event: dict, standings: dict[str, dict] | None, prof: dict | None,
            match_team=None, weight_market: float = 0.6, injuries=None, crit=None, ht: bool = True,
            dc: tuple | None = None) -> dict:
    """dc=(lh, la, rho): Dixon-Coles gol beklentileri verilirse sezon ortalamaları yerine onlar kullanılır."""
    crit = crit or DEFAULT_CRIT
    home, away = event["home_team"], event["away_team"]
    mkt = market_summary(event)
    line = mkt.get("totals", {}).get("line", 2.5)

    st_h = st_a = None
    if standings and prof and match_team:
        st_h, st_a = match_team(home), match_team(away)

    inj_h = injuries(home) if injuries and crit["injuries"] else None
    inj_a = injuries(away) if injuries and crit["injuries"] else None
    notes = []
    source = "istatistik"
    has_stats = bool(st_h and st_a and st_h["home"]["played"] and st_a["away"]["played"])
    rho = 0.0
    if dc and crit["goals"]:
        lh, la, rho = dc
        source = "dixon-coles"
    elif has_stats and crit["goals"]:
        lh, la = team_lambdas(st_h, st_a, prof)
    elif "h2h" in mkt:
        lh, la = implied_lambdas(mkt["h2h"]["fair"], mkt.get("totals", {}).get("fair", [None])[0], line)
        source = "oran"
    else:
        return {"id": event["id"], "home": home, "away": away, "time": event["commence_time"],
                "market": mkt, "error": "Bu maç için oran yok"}

    if has_stats or crit["injuries"]:
        mh, ma, notes = adjustments(st_h if has_stats else None, st_a if has_stats else None, inj_h, inj_a, crit)
        lh, la = max(0.15, lh * mh), max(0.15, la * ma)
    if rho:
        from .dc import score_matrix_dc
        pm = matrix_markets(score_matrix_dc(lh, la, rho), line)
    else:
        pm = matrix_markets(score_matrix(lh, la), line)
    if ht:  # geriye dönük testte hız için atlanabilir
        pm.update(halftime_markets(lh, la))
    w = weight_market if (source in ("istatistik", "dixon-coles") or notes) else 1.0
    if "h2h" not in mkt:
        w = 0.0

    def blend(m_p, p_p):
        return m_p if p_p is None else (p_p if m_p is None else w * m_p + (1 - w) * p_p)

    final = {}
    if "h2h" in mkt:
        final["h2h"] = [blend(mkt["h2h"]["fair"][i], pm["h2h"][i]) for i in range(3)]
    else:
        final["h2h"] = pm["h2h"]
    t_fair = mkt.get("totals", {}).get("fair")
    over = blend(t_fair[0] if t_fair else None, pm["over"])
    final["totals"] = [over, 1 - over]
    final["btts"] = pm["btts"]

    picks = build_picks(mkt, final, line, pm)
    _annotate(picks, mkt, pm, source, line)
    value = [p for p in picks if p["edge"] is not None and p["edge"] > 0]
    top = max(value, key=lambda p: p["edge"]) if value else max(picks, key=lambda p: p["prob"])

    def team_info(t):
        if not t:
            return None
        return {"rank": t.get("rank"), "points": t.get("points"), "form": t.get("form"),
                "form_score": form_points(t.get("form")), "played": t["all"]["played"],
                "gf": t["all"]["goals"]["for"], "ga": t["all"]["goals"]["against"]}

    return {
        "id": event["id"], "home": home, "away": away, "time": event["commence_time"],
        "market": mkt, "poisson": {**pm, "lambda": [round(lh, 2), round(la, 2)], "source": source},
        "final": final, "line": line, "picks": picks, "suggestion": top,
        "teams": {"home": team_info(st_h), "away": team_info(st_a)},
        "weight_market": w,
        "why": explain(home, away, mkt, st_h, st_a, prof, inj_h, inj_a, lh, la, source, notes, pm, crit),
        "adjusted": bool(notes),
        "injuries": {"home": inj_h, "away": inj_a},
    }


LABELS = {"1": "Ev sahibi", "X": "Beraberlik", "2": "Deplasman"}


def build_picks(mkt: dict, final: dict, line: float, pm: dict | None = None) -> list[dict]:
    picks = []

    def add(market, code, label, prob, best):
        price = best["price"] if best else None
        edge = price * prob - 1 if price else None
        kelly = edge / (price - 1) if edge and edge > 0 and price > 1 else 0.0
        picks.append({
            "market": market, "code": code, "label": label, "prob": prob,
            "fair_odds": 1 / prob if prob > 0 else None,
            "price": price, "bookmaker": best["bookmaker"] if best else None,
            "edge": edge, "kelly": kelly,
        })

    best = mkt.get("h2h", {}).get("best", [None] * 3)
    for i, code in enumerate(["1", "X", "2"]):
        add("1X2", code, LABELS[code], final["h2h"][i], best[i])
    tb = mkt.get("totals", {}).get("best", [None, None])
    add("Alt/Üst", f"Ü{line}", f"{line} Üst", final["totals"][0], tb[0])
    add("Alt/Üst", f"A{line}", f"{line} Alt", final["totals"][1], tb[1])
    add("KG", "KG+", "Karşılıklı gol var", final["btts"], None)
    add("KG", "KG-", "Karşılıklı gol yok", 1 - final["btts"], None)
    p1, px, p2 = final["h2h"]
    add("Çifte şans", "1X", "Ev sahibi ya da beraberlik", p1 + px, None)
    add("Çifte şans", "X2", "Beraberlik ya da deplasman", px + p2, None)
    add("Çifte şans", "12", "Beraberlik olmaz", p1 + p2, None)
    if pm and "htft" in pm:
        add("İlk yarı", "İY0.5Ü", "İlk yarı 0.5 üst", pm["ht_over05"], None)
        add("İlk yarı", "İY1.5Ü", "İlk yarı 1.5 üst", pm["ht_over15"], None)
        for k, v in pm["htft"].items():
            add("İY/MS", "İYMS:" + k, f"İY/MS {k}", v, None)
        for s in pm["top_scores"][:3]:
            add("Kesin skor", "KS:" + s["score"], f"Kesin skor {s['score']}", s["p"], None)
    return picks


def _annotate(picks, mkt, pm, source, line):
    """Her seçime modelin ve piyasanın ayrı ayrı verdiği olasılığı ekler (uyum kontrolü için)."""
    mk = mkt.get("h2h", {}).get("fair")
    tf = mkt.get("totals", {}).get("fair")
    for p in picks:
        p["source"] = source
        model = market = None
        c = p["code"]
        if p["market"] == "1X2":
            i = "1X2".index(c)
            model, market = pm["h2h"][i], mk[i] if mk else None
        elif p["market"] == "Çifte şans":
            idx = {"1X": (0, 1), "X2": (1, 2), "12": (0, 2)}[c]
            model = sum(pm["h2h"][i] for i in idx)
            market = sum(mk[i] for i in idx) if mk else None
        elif p["market"] == "Alt/Üst" and mkt.get("totals", {}).get("line") == line:
            over = c.startswith("Ü")
            model = pm["over"] if over else 1 - pm["over"]
            market = (tf[0] if over else tf[1]) if tf else None
        p["model_p"], p["market_p"] = model, market
        p["agree"] = (source != "oran" and model is not None and market is not None
                      and abs(model - market) <= 0.10)


def most_common(xs):
    return Counter(xs).most_common(1)[0][0] if xs else None


# ---------------------------------------------------------------- günün tahminleri
TIERS = [
    # ad, açıklama, oran aralığı, en düşük olasılık, en düşük değer (None: şart yok), sıralama
    ("güvenli", "Yüksek olasılık, düşük oran", (1.20, 1.65), 0.68, -0.03, "prob"),
    ("orta", "Dengeli olasılık ve oran", (1.65, 2.40), 0.48, -0.02, "edge"),
    ("yüksek", "Yüksek oran, pozitif değer", (2.40, 7.00), 0.18, 0.03, "edge"),
]
DAILY_MARKETS = {"1X2", "Alt/Üst", "KG", "Çifte şans", "İlk yarı"}


def daily_picks(rows: list[tuple[dict, dict]], per_tier: int = 5, require_price: bool = True,
                strict: bool = False) -> dict:
    """rows: (lig bilgisi, analiz edilmiş maç). Her seviyeden en iyi seçimleri döndürür.

    strict: yalnızca istatistik modeli olan maçlar; güvenli ve orta seviyede ayrıca model ile
    piyasanın ikisi de seçimi ayrı ayrı yeterince olası bulmalı (iki bağımsız kaynak uyuşmalı).
    """
    used, out = set(), {}
    for name, desc, (lo, hi), pmin, emin, sort in TIERS:
        cands = []
        for lg, m in rows:
            if m.get("error"):
                continue
            for p in m["picks"]:
                if p["market"] not in DAILY_MARKETS:
                    continue
                odds = p["price"] or p["fair_odds"]
                if not odds or not lo <= odds <= hi or p["prob"] < pmin:
                    continue
                if name == "yüksek" and require_price and not p["price"]:
                    continue  # değer ancak gerçek oranla ölçülür
                if p["edge"] is not None and p["edge"] < emin:
                    continue
                if strict:
                    if p.get("source", "oran") == "oran":
                        continue
                    if name != "yüksek" and p.get("model_p") is not None and p.get("market_p") is not None \
                            and (not p["agree"] or min(p["model_p"], p["market_p"]) < pmin - 0.03):
                        continue
                score = p["prob"] if sort == "prob" else (p["edge"] if p["edge"] is not None else p["prob"] - 0.6)
                cands.append((score, lg, m, p))
        cands.sort(key=lambda x: -x[0])
        picked = []
        for _, lg, m, p in cands:
            if m["id"] in used:
                continue
            used.add(m["id"])
            picked.append({"league": lg, "match": {k: m[k] for k in ("id", "home", "away", "time")},
                           "pick": {**p, "fair": p["fair_odds"]}, "tier": name})
            if len(picked) >= per_tier:
                break
        out[name] = {"desc": desc, "range": [lo, hi], "items": picked}
    return out
