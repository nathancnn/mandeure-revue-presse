#!/usr/bin/env python3
"""Collecte les nouveaux articles sur Mandeure et met a jour data.js.

Sources, toutes publiques (flux RSS / plans de site) :
  - Est Republicain : flux RSS par rubrique + plan de site quotidien
  - ToutMontbeliard, maCommune.info, Le Trois : flux de recherche WordPress
  - Bing Actualites : flux RSS (liens directs)
  - Google Actualites : flux RSS (decouverte large, liens resolus ensuite)
On garde titre, date, source et lien. Aucun texte d'article n'est copie.
"""
import difflib
import html
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DATA = "data.js"
START = "2024-08-18"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
DRY = "--dry" in sys.argv
ER = "https://www.estrepublicain.fr"

MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
          "septembre", "octobre", "novembre", "décembre"]

SOURCES = {
    "estrepublicain.fr": "Est Républicain",
    "toutmontbeliard.com": "ToutMontbéliard.com",
    "macommune.info": "maCommune.info",
    "ici.fr": "ICI (ex-France Bleu)",
    "letrois.info": "Le Trois",
    "hebdo25.fr": "Hebdo 25",
    "francetvinfo.fr": "France 3 Bourgogne-Franche-Comté",
    "ouest-france.fr": "Ouest-France",
    "lerepairedesmotards.com": "Le Repaire des Motards",
    "largus.fr": "L'Argus",
    "lesechos.fr": "Les Échos",
}
# nom de source tel qu'ecrit par Google / Bing -> domaine
SOURCE_ALIASES = {
    "l'est republicain": "estrepublicain.fr", "est republicain": "estrepublicain.fr",
    "toutmontbeliard": "toutmontbeliard.com", "macommune": "macommune.info",
    "ici": "ici.fr", "france bleu": "ici.fr", "le trois": "letrois.info",
    "hebdo 25": "hebdo25.fr", "hebdo25": "hebdo25.fr", "france 3": "francetvinfo.fr",
    "france info": "francetvinfo.fr", "francetvinfo": "francetvinfo.fr",
    "ouest-france": "ouest-france.fr", "les echos": "lesechos.fr",
}
SUFFIX_RX = (r"\s+[-–|]\s+(l'est r[ée]publicain|est r[ée]publicain|le trois|toutmontbeliard(\.com)?|"
             r"macommune(\.info)?|ici|france 3[^-–|]*|france ?info|ouest-france|hebdo ?25|les [ée]chos|a la une|ici\.fr)$")

ER_SECTIONS = ["edition-belfort-hericourt-montbeliard", "culture-loisirs", "societe",
               "faits-divers-justice", "economie", "politique", "sport", "education",
               "environnement", "sante", "defense-guerre-conflit", "insolite"]
WP_SITES = ["https://www.toutmontbeliard.com", "https://www.macommune.info", "https://letrois.info"]
ICI_PAGE = "https://www.ici.fr/bourgogne-franche-comte/doubs-25/mandeure"
GOOGLE_QUERIES = [
    "Mandeure", "Mandeure when:30d",
    "site:estrepublicain.fr Mandeure", "site:estrepublicain.fr Mandeure when:30d",
    "site:toutmontbeliard.com Mandeure", "site:ici.fr Mandeure",
    "site:macommune.info Mandeure", "site:letrois.info Mandeure",
    "site:hebdo25.fr Mandeure", "site:francetvinfo.fr Mandeure",
]
BING_QUERIES = [
    "Mandeure", "Mandeure Est Républicain", "Mandeure mairie", "Mandeure Doubs",
    "Mandeure ToutMontbéliard", "Mandeure maCommune.info", "Mandeure ici Belfort Montbéliard",
    "Mandeure Le Trois", "Mandeure harmonie", "Mandeure école", "Mandeure association",
]

RULES = [
    ("securite", r"incendie|accident|gendarm|police|\bvol\b|cambriol|agress|blesse|decede|\bmort\b|disparu|drame|violence|interpell|proces|tribunal|solidarit|secours|pompier|foudre|inondation|noyad|collision|percute|delinquan|stupefiant|enquete|garde a vue|condamn|alerte|don du sang|restos du coeur|banque alimentaire|\bfeu\b|fuite|derob|bijoux|detruit|\btirs?\b|mortier|evacu|hospitalis|octobre rose|cancer|\bsante\b|malade|handicap|prejudice"),
    ("sport", r"football|\bfoot\b|rugby|basket|tennis|judo|karate|cyclis|course|marathon|tournoi|\bgym\b|petanque|natation|trail|handball|volley|boxe|\btir\b|\bvtt\b|\bbmx\b|athletisme|sportif|sportive|\bsport\b|pilote|\bmoto\b|motard|escalade|badminton|equitation|marche populaire|randon|rallye|cyclo|motocross"),
    ("culture", r"musee|theatre|exposition|patrimoine|archeolog|gallo-romain|histoire|bibliotheque|mediatheque|cinema|spectacle|harmonie|orchestre|musique|musical|musicien|chorale|fouilles|conference|concert|\blivre\b|peinture|artiste|photograph|antique|sanctuaire|romain|resistan|memoire|plaque|hommage|commemoration|epomanduodurum"),
    ("ecole", r"\becoles?\b|college|lycee|eleves?\b|enseignant|maternelle|primaire|periscolaire|cantine|\bclasses?\b|rentree|parents d|scolaire|instituteur|professeur|pedagog|\bmfr\b|etudiant|apprenti|formation"),
    ("camping", r"camping|caravan"),
    ("travaux", r"travaux|chantier|renovation|amenagement|urbanisme|\broute\b|\bpont\b|voirie|rond-point|epuration|\beau\b|environnement|pollution|dechet|depots sauvages|\bplu\b|eolien|solaire|photovolta|foret|riviere|\bcrue\b|canalisation|demolition|construction|logement|lotissement|eclairage|reseau|fibre|toiture|batiment|voie verte|piste cyclable|circulation|ateliers municipaux|friche|pavillon"),
    ("economie", r"entreprise|usine|emploi|recrut|commerc|boulanger|restaurant|papeterie|peugeot|\btcl\b|das solar|licenci|salari|industri|magasin|artisan|\bsociete\b|chiffre d.affaires|rachat|rachete|pharmacie|boucherie|garage|agriculteur|gigafactory|salon de l|plume d.or"),
    ("municipale", r"conseil municipal|\bmaire\b|mairie|municipale|municipal|communale|communal|election|\belus?\b|budget|\bcommune\b|mandat|hotel de ville|candidat|conseil communautaire|agglo|prefet|ccas|finances"),
    ("association", r"association|benevole|amicale|\bcomite\b|\bloto\b|\bclub\b|harmonie|orchestre|secours populaire|anciens combattants|jumelage|contre vents|compagnons|confrerie|ascbm"),
    ("evenement", r"\bfete|festival|marche de noel|brocante|vide-grenier|vide grenier|soiree|ceremonie|commemoration|telethon|carnaval|forum|journee|\bbal\b|\brepas\b|inauguration|tombola|\bloto\b|animation|defile|feu d.artifice|beaujolais|vœux|voeux|salon|marche populaire|concert"),
]
EXCLUDE_TITLE = [
    r"\|\s*mariage",            # annonces de mariage
    r"^mariage\b",
    r"resultats? (definitifs )?des elections",
    r"\bmeteo\b",
    r"\bannonces?\b",           # petites annonces immobilieres
    r"\setat civil|naissances|deces\b",
    r"\s:\s.{3,60}\sa mandeure$",   # pages d'agenda auto-generees (« Concert : Titre à Mandeure »)
    r"actualites et infos de votre ville|toute l.actualite de l.election|retrouvez ",  # pages de listes
]


def norm(s):
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


def strip_suffix(title):
    return re.sub(SUFFIX_RX, "", title.strip(), flags=re.I).strip()


def tkey(title):
    t = re.sub(r"[^a-z0-9 ]+", " ", norm(strip_suffix(title)))
    return re.sub(r"\s+", " ", t).strip()


def clean_url(u):
    return re.sub(r"[?#].*$", "", u).rstrip("/")


def domain_of(url):
    host = re.sub(r"^(www\.|m\.|amp\.)", "", urllib.parse.urlparse(url).netloc.lower())
    for d in sorted(SOURCES, key=len, reverse=True):
        if host == d or host.endswith("." + d):
            return d
    return None


def domain_from_name(name):
    n = norm(name).strip()
    for alias, dom in SOURCE_ALIASES.items():
        if n == alias or n.startswith(alias):
            return dom
    return None


def fetch(url, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read().decode("utf-8", "replace")


def parse_items(xml):
    items = []
    for m in re.findall(r"<item>.*?</item>", xml, re.S):
        def g(tag):
            r = re.search(r"<%s[^>]*>(.*?)</%s>" % (tag, tag), m, re.S)
            if not r:
                return ""
            v = r.group(1).strip()
            v = re.sub(r"^<!\[CDATA\[(.*?)\]\]>$", r"\1", v, flags=re.S)
            return html.unescape(v)
        items.append({"title": re.sub(r"\s+", " ", g("title")), "link": g("link"), "pub": g("pubDate"),
                      "source_name": re.sub(r"<[^>]+>", "", g("source") or g("News:Source"))})
    return items


def item_date(url, pub, iso=None):
    if iso:
        return iso
    m = re.search(r"/(20\d\d)/(\d\d)/(\d\d)/", url)
    if m:
        return "%s-%s-%s" % m.groups()
    try:
        return datetime.strptime(pub[:25], "%a, %d %b %Y %H:%M:%S").strftime("%Y-%m-%d")
    except ValueError:
        return None


def relevant(title):
    n = norm(strip_suffix(title))
    if not re.search(r"mandeure|mandubien", n):
        return False
    if any(re.search(rx, n) for rx in EXCLUDE_TITLE):
        return False
    rest = re.sub(r"mandeure|mandubiens?|\(?25350\)?|[^a-z ]", " ", n)
    return len(rest.split()) >= 3


def classify(title):
    n = norm(strip_suffix(title))
    return [cid for cid, rx in RULES if re.search(rx, n)][:3]


# ---------- collecte ----------
def collect():
    pool, ok = [], 0

    def add(items, kind, domain=None):
        for it in items:
            it["kind"] = kind
            if kind == "bing":
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(it["link"]).query)
                it["url"] = qs.get("url", [it["link"]])[0]
            else:
                it["url"] = it["link"]
            pool.append(it)

    for sec in ER_SECTIONS:
        try:
            add(parse_items(fetch("%s/%s/rss" % (ER, sec))), "feed")
            ok += 1
        except Exception as ex:
            if "404" not in str(ex):
                print("ER feed KO:", sec, ex)
    for site in WP_SITES:
        for page in (1, 2):
            try:
                posts = json.loads(fetch("%s/wp-json/wp/v2/posts?search=mandeure&per_page=100&page=%d&_fields=link,title,date" % (site, page)))
            except Exception as ex:
                if "400" not in str(ex):
                    print("WP KO:", site, ex)
                break
            ok += 1
            add([{"title": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", p["title"]["rendered"]))).strip(),
                  "link": p["link"], "pub": "", "isodate": p["date"][:10], "source_name": ""} for p in posts], "feed")
            if len(posts) < 100:
                break
    try:
        for href in dict.fromkeys(re.findall(r'href="(/bourgogne-franche-comte/doubs-25/mandeure/[^"/]+-\d+)"', fetch(ICI_PAGE))):
            u = "https://www.ici.fr" + href
            t, d = page_meta(u)
            if t:
                add([{"title": t, "link": u, "pub": "", "isodate": d, "source_name": ""}], "feed")
        ok += 1
    except Exception as ex:
        print("ICI KO:", ex)
    for q in BING_QUERIES:
        for first in (0, 10, 20):
            try:
                r = parse_items(fetch("https://www.bing.com/news/search?q=%s&format=rss&setlang=fr&cc=fr&sortbydate=1%s"
                                      % (urllib.parse.quote(q), "&first=%d" % first if first else "")))
            except Exception as ex:
                print("bing KO:", q, ex)
                break
            ok += 1
            add(r, "bing")
            if not r:
                break
            time.sleep(0.3)
    for q in GOOGLE_QUERIES:
        try:
            add(parse_items(fetch("https://news.google.com/rss/search?q=%s&hl=fr&gl=FR&ceid=FR:fr" % urllib.parse.quote(q))), "google")
            ok += 1
        except Exception as ex:
            print("google KO:", q, ex)
        time.sleep(0.3)
    return pool, ok


_sitemaps = {}


def er_day_urls(day):
    if day not in _sitemaps:
        try:
            _sitemaps[day] = [u for u in re.findall(r"<loc>([^<]+)</loc>", fetch("%s/sitemap-%s.xml" % (ER, day)))
                              if re.search(r"/20\d\d/\d\d/\d\d/[^/]+$", u)]
        except Exception:
            _sitemaps[day] = []
        time.sleep(0.2)
    return _sitemaps[day]


def title_slug(t):
    return re.sub(r"\s+", "-", re.sub(r"[^a-z0-9]+", " ", norm(strip_suffix(t))).strip())


def resolve_er(title, day):
    """Retrouve l'URL d'un article de l'Est Republicain via le plan de site du jour."""
    base = strip_suffix(title)
    variants = {title_slug(base)}
    parts = re.split(r"(?<=[.:|])\s+", base)
    for i in range(1, min(len(parts), 3)):
        variants.add(title_slug(" ".join(parts[i:])))
    d0 = datetime.strptime(day, "%Y-%m-%d")
    best, score = None, 0.0
    for off in (0, -1, 1):
        d = (d0 + timedelta(days=off)).strftime("%Y-%m-%d")
        for u in er_day_urls(d):
            slug = u.rsplit("/", 1)[-1]
            for v in variants:
                r = max(difflib.SequenceMatcher(None, v, slug).ratio(),
                        difflib.SequenceMatcher(None, v[:len(slug)], slug).ratio() if len(slug) < len(v) else 0)
                if r > score:
                    best, score = u, r
        if score >= 0.93:
            break
    return best if score >= 0.88 else None


def resolve_other(title, pool):
    k = tkey(title)
    best, score = None, 0.0
    for it in pool:
        if it["kind"] == "google" or not domain_of(it["url"]):
            continue
        r = difflib.SequenceMatcher(None, k, tkey(it["title"])).ratio()
        if r > score:
            best, score = it, r
    return best["url"] if best and score >= 0.9 else None


def er_slug_discovery(days=3):
    """Articles dont l'URL contient 'mandeure' dans le plan de site recent."""
    out = []
    today = datetime.now(ZoneInfo("Europe/Paris"))
    for i in range(days):
        day = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        for u in er_day_urls(day):
            if re.search(r"mandeure|mandubien", u.rsplit("/", 1)[-1]):
                out.append(u)
    return out


def page_meta(url):
    """(titre, date ISO) lus dans les metadonnees publiques de la page."""
    try:
        h = fetch(url)
    except Exception:
        return None, None
    m = re.search(r'property="og:title" content="([^"]*)"', h)
    d = re.search(r'"datePublished":\s*"(20\d\d-\d\d-\d\d)|published_time" content="(20\d\d-\d\d-\d\d)', h)
    return (html.unescape(m.group(1)).strip() if m else None,
            (d.group(1) or d.group(2)) if d else None)


# ---------- data.js ----------
def parse_existing(text):
    urls = {clean_url(m.group(1)) for m in re.finditer(r'url: "((?:[^"\\]|\\.)*)"', text)}
    keys = set()
    for m in re.finditer(r'title: "((?:[^"\\]|\\.)*)"', text):
        keys.add(tkey(json.loads('"%s"' % m.group(1))))
    return urls, keys


def fmt_entry(e):
    return ("  {\n    date: %s, displayDate: %s,\n    title: %s,\n    url: %s,\n    source: %s,\n"
            '    summary: "",\n    categories: %s,\n    auto: true,\n  },\n') % (
        json.dumps(e["date"]), json.dumps(e["displayDate"], ensure_ascii=False),
        json.dumps(e["title"], ensure_ascii=False), json.dumps(e["url"]),
        json.dumps(e["source"], ensure_ascii=False), json.dumps(e["categories"]))


def main():
    text = open(DATA, encoding="utf-8").read()
    urls, keys = parse_existing(text)

    pool, ok = collect()
    if ok == 0:
        print("Aucune source accessible, abandon.")
        sys.exit(1)

    for u in er_slug_discovery():
        if clean_url(u) in urls or any(clean_url(i["url"]) == clean_url(u) for i in pool):
            continue
        t, _ = page_meta(u)
        if t:
            pool.append({"title": t, "link": u, "url": u, "pub": "", "source_name": "Est Républicain", "kind": "feed"})

    cands = {}
    for it in pool:
        d = item_date(it["url"], it["pub"], it.get("isodate"))
        if not d or d < START or not relevant(it["title"]):
            continue
        dom = domain_of(it["url"]) if it["kind"] != "google" else domain_from_name(it["source_name"])
        if not dom:
            continue
        if dom == "estrepublicain.fr" and it["kind"] != "google" and not re.search(r"/20\d\d/\d\d/\d\d/", it["url"]):
            continue
        k = tkey(it["title"])
        if k in keys or clean_url(it["url"]) in urls:
            continue
        it["date"], it["dom"] = d, dom
        cur = cands.get(k)
        if cur is None or (cur["kind"] == "google" and it["kind"] != "google"):
            cands[k] = it

    new = []
    for k, it in cands.items():
        url = it["url"]
        if it["kind"] == "google":
            real = resolve_er(it["title"], it["date"]) if it["dom"] == "estrepublicain.fr" else resolve_other(it["title"], pool)
            if real:
                url = real
        if clean_url(url) in urls:
            continue
        real_dom = domain_of(url) or it["dom"]
        title = strip_suffix(it["title"])
        if it["kind"] != "feed" and real_dom == "estrepublicain.fr" and "news.google" not in url:
            exact, _ = page_meta(url)
            if exact:
                title = strip_suffix(exact)
        title = re.sub(r"^Accueil\s+(Culture - Loisirs|Politique|Société|Economie|Économie|Sport|Faits divers - Justice)?\s*", "", title)
        y, mo, d = it["date"].split("-")
        new.append({"date": it["date"], "displayDate": "%d %s %s" % (int(d), MONTHS[int(mo) - 1], y),
                    "title": title, "url": url,
                    "source": SOURCES.get(real_dom, real_dom), "categories": classify(it["title"])})
        urls.add(clean_url(url))
    new.sort(key=lambda e: e["date"], reverse=True)

    # remplace les liens Google deja enregistres des qu'on sait les resoudre
    out = text
    upgraded = 0
    for m in re.finditer(r'    date: "([^"]+)"[^\n]*\n    title: "((?:[^"\\]|\\.)*)",\n    url: "(https://news\.google\.com/[^"]+)",\n    source: "([^"]*)"', text):
        t = json.loads('"%s"' % m.group(2))
        real = resolve_er(t, m.group(1)) if m.group(4) == "Est Républicain" else resolve_other(t, pool)
        if real:
            out = out.replace('url: "%s"' % m.group(3), 'url: %s' % json.dumps(real), 1)
            upgraded += 1

    today = datetime.now(ZoneInfo("Europe/Paris")).strftime("%Y-%m-%d")
    print("%d nouveaux articles, %d liens ameliores (sources OK: %d)" % (len(new), upgraded, ok))
    for e in new:
        flag = "GOOGLE" if "news.google" in e["url"] else "direct"
        print(" +", e["date"], e["source"], "|", e["title"][:70], "|", ",".join(e["categories"]) or "-", "|", flag)
    if DRY:
        return
    if new:
        marker = "const ARTICLES = [\n"
        out = out.replace(marker, marker + "".join(fmt_entry(e) for e in new), 1)
    out = re.sub(r'const LAST_CHECKED = "[^"]*";', 'const LAST_CHECKED = "%s";' % today, out, count=1)
    if out != text:
        open(DATA, "w", encoding="utf-8").write(out)


if __name__ == "__main__":
    main()
