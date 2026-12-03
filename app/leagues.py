"""The Odds API lig anahtarlarını API-Football lig numaralarına eşler.

Listede olmayan bir lig de uygulamada görünür; yalnızca istatistik modeli yerine
oranlardan türetilen model kullanılır. Yeni lig eklemek için bu sözlüğe satır ekleyin.
"""
import re
import unicodedata
from difflib import SequenceMatcher

# odds_api_key: (api_football_league_id, ülke, Türkçe ad)
LEAGUES = {
    "soccer_turkey_super_league": (203, "Türkiye", "Süper Lig"),
    "soccer_epl": (39, "İngiltere", "Premier Lig"),
    "soccer_efl_champ": (40, "İngiltere", "Championship"),
    "soccer_england_league1": (41, "İngiltere", "League One"),
    "soccer_england_league2": (42, "İngiltere", "League Two"),
    "soccer_spain_la_liga": (140, "İspanya", "La Liga"),
    "soccer_spain_segunda_division": (141, "İspanya", "La Liga 2"),
    "soccer_italy_serie_a": (135, "İtalya", "Serie A"),
    "soccer_italy_serie_b": (136, "İtalya", "Serie B"),
    "soccer_germany_bundesliga": (78, "Almanya", "Bundesliga"),
    "soccer_germany_bundesliga2": (79, "Almanya", "2. Bundesliga"),
    "soccer_germany_liga3": (80, "Almanya", "3. Liga"),
    "soccer_france_ligue_one": (61, "Fransa", "Ligue 1"),
    "soccer_france_ligue_two": (62, "Fransa", "Ligue 2"),
    "soccer_netherlands_eredivisie": (88, "Hollanda", "Eredivisie"),
    "soccer_portugal_primeira_liga": (94, "Portekiz", "Primeira Liga"),
    "soccer_belgium_first_div": (144, "Belçika", "Pro League"),
    "soccer_spl": (179, "İskoçya", "Premiership"),
    "soccer_greece_super_league": (197, "Yunanistan", "Super League"),
    "soccer_switzerland_superleague": (207, "İsviçre", "Super League"),
    "soccer_austria_bundesliga": (218, "Avusturya", "Bundesliga"),
    "soccer_denmark_superliga": (119, "Danimarka", "Superliga"),
    "soccer_norway_eliteserien": (103, "Norveç", "Eliteserien"),
    "soccer_sweden_allsvenskan": (113, "İsveç", "Allsvenskan"),
    "soccer_sweden_superettan": (114, "İsveç", "Superettan"),
    "soccer_finland_veikkausliiga": (244, "Finlandiya", "Veikkausliiga"),
    "soccer_poland_ekstraklasa": (106, "Polonya", "Ekstraklasa"),
    "soccer_league_of_ireland": (357, "İrlanda", "Premier Division"),
    "soccer_russia_premier_league": (235, "Rusya", "Premier Liga"),
    "soccer_usa_mls": (253, "ABD", "MLS"),
    "soccer_mexico_ligamx": (262, "Meksika", "Liga MX"),
    "soccer_brazil_campeonato": (71, "Brezilya", "Série A"),
    "soccer_brazil_serie_b": (72, "Brezilya", "Série B"),
    "soccer_argentina_primera_division": (128, "Arjantin", "Liga Profesional"),
    "soccer_chile_campeonato": (265, "Şili", "Primera División"),
    "soccer_japan_j_league": (98, "Japonya", "J1 League"),
    "soccer_korea_kleague1": (292, "Güney Kore", "K League 1"),
    "soccer_china_superleague": (169, "Çin", "Super League"),
    "soccer_australia_aleague": (188, "Avustralya", "A-League"),
    "soccer_saudi_arabia_pro_league": (307, "Suudi Arabistan", "Pro League"),
    "soccer_uefa_champs_league": (2, "Avrupa", "Şampiyonlar Ligi"),
    "soccer_uefa_europa_league": (3, "Avrupa", "Avrupa Ligi"),
    "soccer_uefa_europa_conference_league": (848, "Avrupa", "Konferans Ligi"),
    "soccer_conmebol_copa_libertadores": (13, "Güney Amerika", "Copa Libertadores"),
}

COUNTRY_GUESS = {
    "epl": "İngiltere", "england": "İngiltere", "efl": "İngiltere", "fa_cup": "İngiltere",
    "spain": "İspanya", "italy": "İtalya", "germany": "Almanya", "france": "Fransa",
    "turkey": "Türkiye", "netherlands": "Hollanda", "portugal": "Portekiz", "belgium": "Belçika",
    "spl": "İskoçya", "greece": "Yunanistan", "switzerland": "İsviçre", "austria": "Avusturya",
    "denmark": "Danimarka", "norway": "Norveç", "sweden": "İsveç", "finland": "Finlandiya",
    "poland": "Polonya", "ireland": "İrlanda", "russia": "Rusya", "usa": "ABD", "mexico": "Meksika",
    "brazil": "Brezilya", "argentina": "Arjantin", "chile": "Şili", "japan": "Japonya",
    "korea": "Güney Kore", "china": "Çin", "australia": "Avustralya", "saudi": "Suudi Arabistan",
    "uefa": "Avrupa", "conmebol": "Güney Amerika", "fifa": "Dünya", "africa": "Afrika",
}


def describe(key: str, title: str) -> dict:
    if key in LEAGUES:
        lid, country, name = LEAGUES[key]
        return {"key": key, "name": name, "country": country, "af_id": lid, "title": title}
    country = next((c for k, c in COUNTRY_GUESS.items() if k in key), "Diğer")
    return {"key": key, "name": title, "country": country, "af_id": None, "title": title}


# ---------------------------------------------------------------- takım adı eşleme
_STOP = {"fc", "cf", "afc", "sc", "ac", "as", "sk", "fk", "cd", "ud", "sd", "rc", "club", "de",
         "the", "calcio", "sport", "sporting", "football", "futbol", "kulubu", "jk", "if", "bk", "ssc"}
_ALIAS = {
    "manchester united": "man united", "manchester city": "man city", "wolverhampton wanderers": "wolves",
    "tottenham hotspur": "tottenham", "nottingham forest": "nottm forest", "brighton and hove albion": "brighton",
    "paris saint germain": "psg", "internazionale": "inter", "bayern munchen": "bayern munich",
    "borussia monchengladbach": "monchengladbach", "atletico madrid": "atletico madrid",
}


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = " ".join(w for w in s.split() if w not in _STOP)
    return _ALIAS.get(s, s)


def make_matcher(teams: list[dict]):
    """Oran servisindeki takım adını puan tablosundaki takıma eşleyen fonksiyon döndürür."""
    idx = [(norm(t["team"]["name"]), t) for t in teams]
    cache: dict[str, dict | None] = {}

    def match(name: str):
        if name in cache:
            return cache[name]
        n = norm(name)
        best, score = None, 0.0
        for cand, t in idx:
            if cand == n:
                best, score = t, 1.0
                break
            r = SequenceMatcher(None, n, cand).ratio()
            a, b = set(n.split()), set(cand.split())
            if a and b and (a <= b or b <= a):
                r = max(r, 0.85)
            if r > score:
                best, score = t, r
        cache[name] = best if score >= 0.62 else None
        return cache[name]

    return match
