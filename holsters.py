#!/usr/bin/env python3
"""Holster index: scrape holster shops and build a static, SEO-friendly site.

Usage:
  python3 holsters.py scrape            # fetch live data into data/products.json
  python3 holsters.py build             # build dist/ from data/products.json
  python3 holsters.py all               # both
Options:
  --base-url=https://example.com        # used for canonical URLs, sitemap.xml, JSON-LD
  --all                                 # (build) keep non-holster items too
  --local                               # (build) make links end in index.html so the site works from file://
  --max-items=300                       # (build) split pages with more listings than this by holster type
Then:  python3 -m http.server -d dist   and open http://localhost:8000
"""
import json, re, sys, time, html, urllib.request, urllib.parse, shutil
from datetime import datetime
from pathlib import Path

SITES = [  # add any Shopify shop here
    {"name": "Safariland",       "url": "https://safariland.com", "fit_api": "https://holster-finder.safariland.com/api", "pages": True},
    {"name": "Tier 1 Concealed", "url": "https://www.tier1concealed.com", "pages": True},
    {"name": "LAS Concealment",  "url": "https://lasconcealment.com"},
    {"name": "T.REX Arms",       "url": "https://www.trex-arms.com", "kind": "trex"},
    {"name": "Tenicor",          "url": "https://tenicor.com", "pages": True},
    {"name": "QVO Tactical",    "url": "https://qvotactical.com", "kind": "qvo"},
]
# Shops with no feed we can index. Listed on the About page, not scraped.
UNSCRAPABLE = [
    {"name": "MWT", "url": "https://www.mwtsmn.com/",
     "note": "The holster pages don't list which guns each holster fits, so it can't be filtered by make and model."},
]
# Note: these shops' bot protection challenges browser-looking user agents, so identify honestly.
UA = "holster-index/1.0 (personal price index; 1 req/sec)"
# MWT's collection JSON answers a normal browser UA; the honest indexer UA is rate-limited.
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
DATA = Path("data/products.json")
MWT_CACHE = Path("data/mwt-holsters.json")
DIST = Path("dist")
DELAY = 1.0

def opt(name, default=None):
    for a in sys.argv:
        if a.startswith(f"--{name}="):
            return a.split("=", 1)[1]
        if a == f"--{name}":
            return True
    return default

# ---------------------------------------------------------------- fetching
def _get(url, tries=3, ua=None):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua or UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404 or i == tries - 1:
                raise
        except Exception:
            if i == tries - 1:
                raise
        time.sleep(3 * (i + 1))

def fetch(url, ua=None):
    time.sleep(DELAY)
    return json.loads(_get(url, ua=ua))

def get_html(url):
    time.sleep(DELAY)
    return _get(url).decode("utf-8", "replace")

def strip(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()

def page_text(h):
    return strip(re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", h))

def meta(h, prop):
    m = re.search(r'<meta[^>]+property=["\']%s["\'][^>]+content=["\']([^"\']*)' % prop, h)
    return html.unescape(m.group(1)) if m else ""

# ---------------------------------------------------------------- holster / non-holster
# Words in the product name (before any " w/ " or " + ") that mean "not a holster". Edit freely.
BAD = re.compile(r"\b(hats?|caps?|snapback|beanies?|hoodies?|sweatshirts?|shirts?|t-shirts?|tees?|stickers?|patch(?:es)?|"
                 r"decals?|mugs?|gift ?cards?|carriers?|caddy|pouch(?:es)?|attachments?|adapt[eo]rs?|backers?|clips?|"
                 r"wedges?|hardware|loops?|extenders?|plugs?|spacers?|tools?|screws?|replacement|accessor(?:y|ies)|"
                 r"claws?|straps?|mags?|magazines?|forks?|receiver|plates?|paddles?|shrouds?|kits?|holders?|mounts?|"
                 r"belts?|keepers?|wallpaper|sling|insurance|parts?|harness(?:es)?|lanyards?|slides?|"
                 r"mag only|knife|sheath|tourniquet|cuffs?|flashlights?)\b", re.I)
HOLSTER_WORD = re.compile(r"holster|\b(iwb|owb|aiwb)\b", re.I)
BAD_TYPE = re.compile(r"apparel|sticker|patch|gift|mag|belt|attach|part|accessor|hidden|shipping|medical|supplies|"
                      r"armor|communication|gear", re.I)
LAS_LINES = re.compile(r"\b(ronin|rampart|saya|sh[oō]gun|kaizen|tant[oō]|tizona)\b", re.I)  # LAS holster model names
SAF_HOLSTER_SUB = {"Subcategory:Duty", "Subcategory:Concealment", "Subcategory:Tactical / Military"}

def head_of(title):
    return re.split(r"\s(?:\+|w/|with)\s|\sw/", title, maxsplit=1)[0]

def is_holster(p):
    """Positive signals from each shop's own taxonomy, then a title blacklist."""
    title, typ, tags = p["title"], p.get("type") or "", p.get("tags") or []
    head = head_of(title)
    # a holster *bundle* like "Holster w/ QLS Fork" is fine; "QLS Fork" alone is not
    if BAD.search(head) and not re.search(r"holster", head, re.I):
        return False
    if re.search(r"\b(mag(azine)? (carrier|only)|mag caddy|carrier|pouch|snapback|sticker|wallpaper|mc|nvg|cover)\b", title, re.I):
        return False
    if p["site"] == "Safariland":
        return typ == "Holsters" and bool(SAF_HOLSTER_SUB & set(tags)) and bool(HOLSTER_WORD.search(title))
    if p["site"] == "T.REX Arms":
        return True  # filtered by URL at scrape time
    if p["site"] == "LAS Concealment" and LAS_LINES.search(title):
        return True
    if BAD_TYPE.search(typ):
        return False
    if re.search(r"holster", typ, re.I):
        return True
    return bool(HOLSTER_WORD.search(title)) or any(t.strip().lower() in ("holster", "holsters") for t in tags)

# ---------------------------------------------------------------- gun makes and models
def fnorm(s):
    """Lower-case text for fitment matching. Keeps & and . so 'H&K', 'M&P', '4.0' survive."""
    s = html.unescape(s or "").lower().replace("™", " ").replace("®", " ").replace("–", "-")
    s = re.sub(r"\s*&\s*", "&", s)
    s = s.replace("&amp;", "&").replace("heckler&koch", "h&k").replace("smith&wesson", "s&w").replace("smith and wesson", "s&w")
    return re.sub(r"\s+", " ", s)

# make -> regex that detects it in a fitment string (variant/option names, tags, T.REX labels)
MAKE_RX = {
    "Glock": r"\bglock\b|\bg(?:17|19x?|2[0-9]|3[0-9]|4[2-9]|43x)\b",
    "Sig Sauer": r"\bsig\b|sig ?sauer|\bp365|\bp320|\bp22[689]\b|\bp938|\bp238|\bm1[78]\b|\bp322|\bp210",
    "S&W": r"\bs&w\b|\bm&p|\bshield\b|bodyguard|equalizer|\bcsx\b|\bsd(?:9|40)",
    "Springfield": r"springfield|hellcat|echelon|\bxd[ -]?[sm]?\b|\bxd-?e\b|prodigy",
    "Walther": r"walther|\bpdp\b|\bppq\b|\bpps\b|\bpd380|\bccp\b|\bp99\b|\bppk",
    "H&K": r"\bh&k\b|\bhk\b|heckler|\bvp9|\bvp40|\bp30|\bp2000|\busp\b|\bhk45|\bcc9\b|\bsfp9",
    "CZ": r"\bcz\b|\bp-?10 ?[cfsm]\b|shadow ?2|\bp-?0[79]\b|\bp-?01\b|\bcz ?75",
    "FN": r"\bfn\b|\bfn ?509|five[ -]?seven|\breflex\b|\bfnx|\bfns\b|\bfn ?5(?:03|45)",
    "Beretta": r"beretta|\b92 ?(?:fs|x|a1|g)\b|\bm9a\d|\bpx4\b|\b80x\b",
    "Staccato": r"staccato",
    "Shadow Systems": r"shadow ?systems|\b(?:mr|cr|dr|xr) ?920",
    "Ruger": r"ruger|\blcp\b|max[ -]?9\b|security[ -]?9|\brxm\b|\bsr(?:9|40)\b",
    "Canik": r"canik|\btp9|\bmete\b",
    "Taurus": r"taurus|\bg3c\b|\bgx4\b|\bg2c\b",
    "PSA": r"\bpsa\b|palmetto|\bdagger\b",
    "Kimber": r"kimber",
    "Colt": r"\bcolt\b",
    "Wilson Combat": r"wilson",
    "Smith & Wesson revolver": r"a^",   # placeholder, never matches
}
MAKE_RX.pop("Smith & Wesson revolver")
MAKE_RX_C = {k: re.compile(v) for k, v in MAKE_RX.items()}
# Brand names only (used on product titles, where model aliases would be ambiguous, e.g. Tier 1's "APX" holster)
BRAND_RX = {k: re.compile(v) for k, v in {
    "Glock": r"\bglock\b", "Sig Sauer": r"\bsig\b|sig ?sauer", "S&W": r"\bs&w\b|\bm&p\b", "Springfield": r"springfield",
    "Walther": r"walther", "H&K": r"\bh&k\b|\bhk\b|heckler", "CZ": r"\bcz\b", "FN": r"\bfn\b", "Beretta": r"beretta",
    "Staccato": r"staccato", "Shadow Systems": r"shadow ?systems", "Ruger": r"\bruger\b", "Canik": r"\bcanik\b",
    "Taurus": r"\btaurus\b", "PSA": r"\bpsa\b", "Kimber": r"\bkimber\b", "Colt": r"\bcolt\b"}.items()}
# Manufacturer names used by Safariland's fit API -> our make names
MAKE_ALIAS = {"heckler & koch": "H&K", "smith & wesson": "S&W", "springfield armory": "Springfield", "sig sauer": "Sig Sauer",
              "sig": "Sig Sauer", "sti intl": "Staccato", "sti": "Staccato", "fn": "FN", "fn herstal": "FN", "cz": "CZ",
              "psa": "PSA", "palmetto state armory": "PSA", "eaa": "EAA", "kel tec": "Kel-Tec", "kel-tec": "Kel-Tec",
              "zev": "ZEV", "oa defense": "OA Defense", "wilson": "Wilson Combat", "wilson combat": "Wilson Combat", "kahr arms": "Kahr", "1911": "1911", "s&w": "S&W", "h&k": "H&K", "hk": "H&K"}

G_NUM = r"(?<![\d.])(17l|17|19x|19|20|21|22|23|24|26|27|28|29|30s|30|31|32|33|34|35|36|37|38|39|40|41|42|43x|43|44|45|47|48|49)(?![\d.\"])"
# make -> ordered (canonical model, regex). Earlier patterns win and consume their text.
MODEL_RX = {
    "Sig Sauer": [("P365 XMacro", r"p365 ?-?x ?-?macro|\bxmacro"), ("P365 XL", r"p365 ?-?xl|365xl|\bxl\b(?=.*365)|(?<=365 )xl"),
                  ("P365 X", r"p365 ?-?x\b|\bp365x"), ("P365-380", r"p365[- ]?380"), ("P365 Fuse", r"p365 ?fuse|\bfuse\b"),
                  ("P365", r"p365|\b365\b"), ("M17", r"\bm17x?\b"), ("M18", r"\bm18\b"),
                  ("P320 X-Five", r"x-?five|\bx5\b"), ("P320 X-Carry", r"x-?carry"), ("P320 X-Compact", r"x-?compact"),
                  ("P320 Full-Size", r"p320 ?(?:-|\s)?(?:x-?)?full|x-?full|p320.*full"), ("P320 Compact/Carry", r"p320 ?(?:compact|carry)|p320.*(?:compact|carry)"),
                  ("P320 Subcompact", r"p320 ?sub"), ("P320", r"p320|\b320\b"), ("P322", r"p322"), ("P226", r"p226"), ("P220", r"p220"), ("P225", r"p225"), ("P227", r"p227"),
                  ("P239", r"p239"), ("P250", r"p250"), ("P385", r"p385"), ("P2022/SP2022", r"2022"), ("SP2009", r"2009"),
                  ("P211", r"p211"), ("1911", r"1911"),
                  ("P229", r"p229"), ("P228", r"p228"), ("P938", r"p938"), ("P238", r"p238"), ("P210", r"p210")],
    "S&W": [("M&P Shield Plus", r"shield ?(?:plus|\+)"), ("M&P Shield EZ", r"shield ?ez|\bez\b"), ("M&P Shield X", r"shield ?x\b"),
            ("M&P Shield", r"shield"), ("M&P M2.0 Subcompact", r"sub ?-?compact"), ("M&P M2.0 Compact", r"compact|\b4\.0"),
            ("M&P M2.0 Carry Comp", r"carry ?comp"), ("M&P M2.0 Full-Size", r"\bfull|4\.25|4\.6|\bpro\b|\bmetal\b|competitor|5\.0"), ("M&P M2.0", r"(?:m|\b)2\.0"),
            ("M&P CSX", r"\bcsx\b"), ("Bodyguard", r"bodyguard"), ("Equalizer", r"equalizer"), ("SD9/SD40", r"\bsd(?:9|40)"),
            ("J-Frame revolver", r"j small frame|j-frame|\b\d{2,3}[a-z]*j\b|^\s*(?:36|60|442|642)\b"), ("SW1911", r"sw ?1911|1911"),
            ("M&P", r"m&p")],
    "Springfield": [("Hellcat Pro", r"hellcat ?pro"), ("Hellcat RDP", r"hellcat ?rdp"), ("Hellcat", r"hellcat"),
                    ("Echelon Compact", r"echelon ?(?:4(?:\.0)? ?f?c\b|compact)|\b4(?:\.0)? ?f?c\b"), ("Echelon", r"echelon"),
                    ("XD-S", r"\bxd-? ?s\b"), ("XD-M", r"\bxd-? ?m\b"), ("XD-E", r"\bxd-? ?e\b"), ("XD", r"\bxd(?:\d+)?\b|\bpx9\d+"), ("911", r"\b911\b"),
                    ("Prodigy", r"prodigy"), ("1911", r"1911|operator|trp|ronin|emissary")],
    "Walther": [("PDP F-Series", r"f-? ?series|\bpdp-?f\b"), ("PDP Pro SD", r"pro ?sd"), ("PDP Compact", r"pdp ?compact|\bcompact|(?<![\d.])4(?:\.0)?(?:\"|-inch| inch)"),
                ("PDP Full-Size", r"pdp ?full|full|(?<![\d.])4\.5|(?<![\d.])5(?:\.0)?(?:\"|-inch| inch)"), ("PDP", r"\bpdp\b"), ("PPQ", r"\bppq"),
                ("PPS", r"\bpps\b"), ("PD380", r"pd380"), ("CCP", r"\bccp\b"), ("P99", r"\bp99"), ("PPK", r"\bppk")],
    "H&K": [("VP9SK", r"vp9 ?-?sk"), ("VP9", r"vp9"), ("VP40", r"vp40"), ("P30SK", r"p30 ?-?sk"), ("P30L", r"p30 ?-?l\b|p30l"),
            ("P30", r"p30"), ("P2000SK", r"p2000 ?-?sk"), ("P2000", r"p2000"), ("HK45 Compact", r"hk45 ?c"), ("HK45", r"hk ?45"),
            ("USP Compact", r"usp ?(?:\d+ ?)?c(?:ompact)?\b|\bus ?40c"), ("USP", r"\busp"), ("CC9", r"\bcc9"), ("SFP9", r"sfp9"),
            ("P7", r"\bp7")],
    "CZ": [("P-10 C", r"p-? ?10 ?-?c\b"), ("P-10 F", r"p-? ?10 ?-?f\b"), ("P-10 S", r"p-? ?10 ?-?s\b"), ("P-10 M", r"p-? ?10 ?-?m\b"),
           ("P-10", r"p-? ?10"), ("Shadow 2 Compact", r"shadow ?2 ?compact"), ("Shadow 2 Carry", r"shadow ?2 ?carry"),
           ("Shadow 2", r"shadow ?2"), ("P-07", r"p-? ?07"), ("P-09", r"p-? ?09"), ("P-01", r"p-? ?01"), ("75", r"\b75\b|sp-?01")],
    "FN": [("509 Compact", r"509 ?c(?:ompact)?\b|509c"), ("509 CC", r"509 ?cc"), ("509 Midsize", r"509 ?m"), ("509 LS Edge", r"509 ?ls|ls ?edge"),
           ("509 Tactical", r"509 ?t"), ("509", r"509"), ("Reflex", r"reflex"), ("Five-seveN", r"five[ -]?seven"),
           ("FNX-45", r"fnx"), ("FNS", r"\bfns"), ("503", r"\b503\b"), ("545", r"\b545\b")],
    "Beretta": [("92/96/M9", r"\b9[26]|\bm9\b|\bm9a"), ("APX A1 Carry", r"apx ?a1 ?carry|apx ?carry"), ("APX", r"\bapx"),
                ("PX4", r"px4"), ("80X Cheetah", r"80x"), ("Cheetah", r"cheetah|\b8[45]\b"), ("Cougar", r"cougar|\b80[04]\d\b")],
    "Shadow Systems": [("CR920X", r"cr ?920 ?xp?\b"), ("CR920", r"cr ?920"), ("MR920L", r"mr ?920 ?l"), ("MR920", r"mr ?920"),
                       ("DR920L", r"dr ?920 ?l"), ("DR920", r"dr ?920"), ("XR920", r"xr ?920")],
    "Ruger": [("LCP MAX", r"lcp ?max"), ("LCP", r"\blcp"), ("MAX-9", r"max[ -]?9"), ("Security-9", r"security[ -]?9"), ("RXM", r"\brxm"),
              ("SR9", r"\bsr9"), ("Revolver (GP100/SP101/LCR)", r"gp100|sp101|\blcr"), ("LC380", r"lc380"), ("Ruger-57", r"\b57\b"), ("SR40", r"\bsr40"), ("American", r"american"), ("LC9", r"\blc9"), ("EC9s", r"\bec9"),
              ("P-Series", r"\bp(?:8[59]|9[0-7])\b"), ("SR1911", r"sr1911|1911")],
    "Canik": [("METE", r"\bmete"), ("TP9", r"tp9"), ("MC9", r"mc9")],
    "Taurus": [("24/7", r"24/7"), ("GX4", r"gx4"), ("G3C", r"g3c"), ("G3", r"\bg3\b"), ("G2C", r"g2c"), ("TX22", r"tx ?22")],
    "PSA": [("Dagger Micro", r"dagger ?micro"), ("Dagger Compact", r"dagger.*compact|\bcompact"), ("Dagger", r"dagger|full ?size")],
    "Kimber": [("Pro Carry 4\"", r"pro ?carry"), ("Ultra Carry 3\"", r"ultra"), ("Custom / Gold Combat 5\"", r"custom|gold|classic|tle|1911")],
    "Colt": [("1911 Commander", r"commander"), ("1911 Officer", r"officer"), ("1911 Government", r"government|gold cup|delta|combat elite|m45|1911"),
             ("Revolver", r"detective|agent|ds ii|cobra|python")],
    "Wilson Combat": [("WC P365 (Sig-based)", r"p365"), ("1911", r"1911|cqb")],
    "Staccato": [("P", r"\bp\b"), ("C2", r"\bc2\b"), ("CS", r"\bcs\b"), ("XC", r"\bxc\b"), ("XL", r"\bxl\b"), ("C", r"\bc\b"),
                 ("HD", r"\bhd\b"), ("2011 (other)", r"2011|1911|dvc|\br\b|\bcm\b")],
    "1911": [("1911 Government 5\"", r"government|\b5(?:\.0)?\"|\b5 ?in"), ("1911 Commander 4.25\"", r"commander|4\.25|4\.5"),
             ("1911 Officer 3-3.5\"", r"officer|\b3(?:\.5)?\"|\bccо"), ("1911", r"1911")],
}
FAMILY_FALLBACK = {"M&P", "M&P M2.0", "PDP", "P320", "P-10", "509", "Hellcat", "Echelon", "Dagger", "APX"}
MODEL_RX_C = {k: [(c, re.compile(r)) for c, r in v] for k, v in MODEL_RX.items()}

def detect_makes(s, title_only=False):
    s = fnorm(s)
    rx = BRAND_RX if title_only else MAKE_RX_C
    found = [m for m, r in rx.items() if r.search(s)]
    if not found and re.search(r"\b1911\b", s):
        found = ["1911"]
    return found

def canon_make(name):
    n = fnorm(name).strip()
    if n in MAKE_ALIAS:
        return MAKE_ALIAS[n]
    for m in MAKE_RX:
        if n == m.lower():
            return m
    ms = detect_makes(n, title_only=True)
    return ms[0] if ms else name.strip().title()

def models_in(make, s, raw_fallback=False):
    """Canonical model names of `make` found in string s."""
    s = fnorm(s)
    out = []
    if make == "Glock":
        s2 = re.sub(r"gen ?\d|\bv\b|tlr-?\d+|x300|\d+(?:\.\d+)?\"|\d+mm|\.\d+|\d+ ?rounds?", " ", s)
        for n in re.findall(G_NUM, re.sub(r"\bg(?=\d)", " ", s2)):
            c = "Glock " + n.upper()
            if c not in out:
                out.append(c)
        return out
    for c, r in MODEL_RX_C.get(make, []):
        if c in FAMILY_FALLBACK and any(o.startswith(c) for o in out):
            continue
        if r.search(s):
            out.append(c)
            s = r.sub(" ", s)
    if not out and raw_fallback:
        c = re.split(r"\s+w/|\s+with\s|\(|,", s)[0]
        c = re.sub(r"\b\d+ ?mm\b|\.\d+\b|\b(?:40|45) ?(?:sw|s&w|acp)\b|canadian version|\bmk ?i+\b|\bpractical\b", " ", c)
        w = c.split()
        if w:
            w = w[:1] if re.search(r"\d", w[0]) else w[:2]
            c = " ".join(x.upper() if re.search(r"\d", x) else x.capitalize() for x in w).strip(" -/")
            if c:
                out.append(c)
    return out

def fit_from_string(s, ctx_makes=()):
    """Returns ['Make|Model', ...] for a fitment string; falls back to the product's makes for context."""
    makes = detect_makes(s) or list(ctx_makes)
    keys = []
    for mk in makes:
        for md in models_in(mk, s):
            k = f"{mk}|{md}"
            if k not in keys:
                keys.append(k)
    return keys, makes

# ---------------------------------------------------------------- shipping
SHIP_RX = [re.compile(r, re.I) for r in (
    r"ships?\s+(?:in|within)\s+(\d+)(?:\s*(?:-|–|to)\s*(\d+))?\s*(?:business\s+|working\s+)?(day|week)",
    r"allow\s+(\d+)(?:\s*(?:-|–|to)\s*(\d+))?\s*(?:business\s+|working\s+)?(day|week)",
    r"made to order:?\s*(\d+)(?:\s*(?:-|–|to)\s*(\d+))?\s*(?:business\s+)?(day|week)",
    r"lead\s*times?:?\s*(?:is\s*)?(\d+)(?:\s*(?:-|–|to)\s*(\d+))?\s*(?:business\s+)?(day|week)",
)]
QUICK_RX = re.compile(r"quick[\s-]?ship", re.I)

def parse_days(text):
    for rx in SHIP_RX:
        m = rx.search(text or "")
        if m:
            n = int(m.group(2) or m.group(1))
            return n * (5 if m.group(3).lower() == "week" else 1)  # business days
    return None

def site_ship_defaults(site):
    """Shop-wide lead times shown in the header/banner, e.g. LAS 'Custom Orders: 20-25 Business Days Quick Ship: 1-3'."""
    try:
        t = page_text(get_html(site["url"]))
    except Exception as e:
        print(f"  ({site['name']}: homepage fetch failed: {e})")
        return None, None
    custom = quick = None
    m = re.search(r"(?:custom orders?|lead time)\s*:?\s*(\d+)\s*(?:-|–|to)\s*(\d+)\s*(?:business\s+)?days", t, re.I)
    if m:
        custom = int(m.group(2))
    m = re.search(r"quick ship\s*:?\s*(\d+)\s*(?:-|–|to)\s*(\d+)\s*(?:business\s+)?days", t, re.I)
    if m:
        quick = int(m.group(2))
    return custom, quick

# ---------------------------------------------------------------- Shopify shops
NONFIT_OPT = re.compile(r"hand|orientation|mount|colou?r|size|belt|clip|attach|muzzle|length|style|kit|pattern|finish|ride|"
                        r"cant|wedge|denomination|carrier|amount|reticle|moa|caliber|height|test|pant|knife|^type$|accessory|package|backer", re.I)
FIT_OPT = re.compile(r"make|model|firearm|gun|pistol|weapon|light|handgun", re.I)
HAND_RX = re.compile(r"\s*(?:-|/|,)?\s*\b(?:right|left)[ -]?hand(?:ed)?(?: shooter)?\b", re.I)

def shopify_record(site, p):
    vs = p.get("variants") or []
    prices = [float(v["price"]) for v in vs if v.get("price")] or [0.0]
    imgs = p.get("images") or []
    opts = [{"name": o["name"], "values": o["values"]} for o in p.get("options") or []
            if not (o["name"] == "Title" and o["values"] == ["Default Title"])]
    # options that describe which gun / light the holster fits
    fit_idx = [i for i, o in enumerate(p.get("options") or [])
               if (FIT_OPT.search(o["name"]) or not NONFIT_OPT.search(o["name"])) and not all(re.fullmatch(r"[\d.]+", x or "") for x in o["values"])
               and o["values"] != ["Default Title"]]
    groups = {}
    for v in vs:
        vals = [v.get(f"option{i+1}") for i in fit_idx]
        label = HAND_RX.sub("", " / ".join(x for x in vals if x)).strip(" -/")
        if not label:
            continue
        g = groups.setdefault(label, {"t": label, "p": [], "a": False, "src": "option"})
        g["p"].append(float(v["price"]))
        g["a"] = g["a"] or bool(v.get("available"))
    variants = [{**g, "p": min(g["p"]), "p2": max(g["p"])} for g in groups.values()]
    return {
        "site": site["name"], "id": str(p["id"]), "handle": p["handle"],
        "title": html.unescape(p["title"]).strip(), "url": f"{site['url']}/products/{p['handle']}",
        "image": imgs[0]["src"] if imgs else "", "type": p.get("product_type") or "", "tags": p.get("tags") or [],
        "vendor": p.get("vendor") or site["name"], "body": strip(p.get("body_html"))[:700],
        "pmin": min(prices), "pmax": max(prices), "avail": any(v.get("available") for v in vs),
        "opts": opts, "variants": variants, "nvariants": len(vs),
    }

def safariland_fit(site, rec):
    """Safariland keeps gun fitment in its Holster Finder app, keyed by the product handle."""
    try:
        d = fetch(f"{site['fit_api']}/guns/holster/{urllib.parse.quote(rec['handle'])}?skip-counts=true")
    except Exception as e:
        print(f"    fit API failed for {rec['handle']}: {e}")
        return []
    data = d.get("data") if isinstance(d, dict) else None
    if not isinstance(data, dict):
        return []
    groups = {}
    for maker, guns in data.items():
        for g in guns or []:
            model = (g.get("model") or "").strip()
            key = (g.get("manufacturer") or maker, model)
            e = groups.setdefault(key, {"barrels": [], "cals": []})
            b, c = str(g.get("barrel") or "").strip().rstrip('"'), (g.get("caliber") or "").strip()
            if b and b not in e["barrels"]:
                e["barrels"].append(b)
            if c and c not in e["cals"]:
                e["cals"].append(c)
    out = []
    for (mk, md), e in groups.items():
        extra = "; ".join(x for x in (", ".join(f'{b}"' for b in e["barrels"]), ", ".join(e["cals"])) if x)
        out.append({"t": f"{mk} {md}" + (f" ({extra})" if extra else ""), "p": rec["pmin"], "p2": rec["pmax"],
                    "a": rec["avail"], "src": "fit-api", "make": mk, "model": md})
    return out

def json_array_after(h, key):
    """Parse the JSON array that follows `"key":` in a page (bracket matching, string-aware)."""
    i = h.find(f'"{key}"')
    if i < 0:
        return None
    i = h.find("[", i)
    depth, j, ins, esc = 0, i, False, False
    while j < len(h):
        c = h[j]
        if ins:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                ins = False
        elif c == '"':
            ins = True
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(h[i:j + 1])
                except Exception:
                    return None
        j += 1
    return None

def tier1_config_guns(h, rec):
    """Tier 1's custom builder embeds its full gun list in the product page."""
    guns = json_array_after(h, "guns") or []
    out = []
    for g in guns:
        if not isinstance(g, dict) or not g.get("name"):
            continue
        make = re.sub(r"\s*platform\s*$", "", g.get("make") or "", flags=re.I).strip()
        name = g["name"] if fnorm(make).split(" ")[0] in fnorm(g["name"]) else f"{make} {g['name']}"
        out.append({"t": name.strip(), "p": rec["pmin"], "p2": rec["pmax"], "a": rec["avail"], "src": "builder"})
    return out

def scrape_shopify(site):
    out, page = [], 1
    while True:
        d = fetch(f"{site['url']}/products.json?limit=250&page={page}")["products"]
        if not d:
            break
        out += [shopify_record(site, p) for p in d]
        page += 1
    custom, quick_days = site_ship_defaults(site)
    print(f"  {site['name']}: {len(out)} products; shop-wide lead time {custom}, quick ship {quick_days}")
    for rec in out:
        if not is_holster(rec):
            continue
        if site.get("fit_api"):
            rec["variants"] += safariland_fit(site, rec)
        # tags that name guns (Tier 1 lists fitment this way)
        for t in rec["tags"]:
            if ":" not in t and detect_makes(t) and not re.search(r"tlr|light|optic|rds|holster", t, re.I):
                rec["variants"].append({"t": f"{t.title()} (listed fitment)", "p": rec["pmin"], "p2": rec["pmax"],
                                        "a": rec["avail"], "src": "tag"})
        lead = None
        m = re.search(r"lead time:\s*(\d+)", " ".join(rec["tags"]), re.I)
        if m:
            lead = int(m.group(1))
        days = parse_days(rec["body"]) or lead
        if site.get("pages"):
            try:
                h = get_html(rec["url"])
                if site["name"] == "Tier 1 Concealed":
                    rec["variants"] += tier1_config_guns(h, rec)
                t = page_text(h)
                # skip the shop-wide banner; prefer this product's own statement
                if days is None:
                    days = parse_days(re.sub(r"(?i)(black friday[^-]*-\s*)?lead time \d+\s*-\s*\d+ business days", " ", t))
            except Exception as e:
                print(f"    page fetch failed {rec['url']}: {e}")
        rec["quick"] = bool(QUICK_RX.search(f"{rec['title']} {rec['type']} {' '.join(rec['tags'])}"))
        if days is None:
            days = custom
        if rec["quick"]:
            days = min(days, quick_days or 3) if days is not None else (quick_days or 3)
        rec["ship"], rec["lead"] = days, lead
    return out

# ---------------------------------------------------------------- T.REX Arms (not Shopify)
TREX_SKIP = re.compile(r"backer|clip|carrier|pouch|attachment|hardware|claw|wedge|strap|tool|plug|mount|loop|blem|connector", re.I)
GEN_FAMILY = re.compile(r"^(gen\b|slimline)", re.I)

def find_key(o, key):
    if isinstance(o, dict):
        if key in o:
            return o[key]
        for v in o.values():
            r = find_key(v, key)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find_key(v, key)
            if r is not None:
                return r

def money(x):
    try:
        return float((x or {}).get("value"))
    except Exception:
        return None

def trex_fitment(api):
    makes = {m["pistol_make_ref"]: m["name"] for m in api.get("pistol_makes") or []}
    fams = {}
    for fl in (api.get("pistol_make_ref_to_pistol_families_with_availability") or {}).values():
        for f in fl:
            fams[f["pistol_family_ref"]] = f["name"]
    out = []
    for fam_ref, carts in (api.get("pistol_family_ref_to_cartridges_to_pistols") or {}).items():
        fam = fams.get(int(fam_ref), "")
        for c in carts:
            for m in c["pistol_models"]:
                mk, md = makes.get(m.get("pistol_make_ref"), ""), m["name"].strip()
                if GEN_FAMILY.match(fam):
                    name = f"{mk} {md} {fam}"
                elif md.lower().startswith(fam.lower()):
                    name = f"{mk} {md}"
                else:
                    name = f"{mk} {fam} {md}"
                t = f"{name} ({c['name']})"
                note = (m.get("pistol") or {}).get("negative_configurator_comment")
                if note:
                    t += f" [{note}]"
                if not m.get("available_now"):
                    t += f" (coming {m.get('available_year') or '?'} Q{m.get('available_quarter') or '?'})"
                out.append({"t": t, "a": bool(m.get("available_now")), "src": "trex", "make": mk})
    return out

def scrape_trex(site):
    base, out = site["url"], []
    cat = get_html(base + "/product-category/all-holsters-312")
    paths = list(dict.fromkeys(re.findall(r'href=["\'](?:%s)?(/store/t-rex-[^"\'?#]+)["\']' % re.escape(base), cat)))
    paths = [u for u in paths if "holster" in u and not TREX_SKIP.search(u)]
    print(f"  T.REX: {len(paths)} holster pages")
    for u in paths:
        ref = re.search(r"-(\d+)/?$", u)
        if not ref:
            continue
        url = base + u
        try:
            api = fetch(f"{base}/api/storefront/holster_line/by_product_ref/{ref.group(1)}/pistol_mapping"
                        "?include_slated=true&include_not_slated=false")
        except Exception as e:
            api = None
            print(f"    no fitment API for {u} ({e}); using page only")
        try:
            h = get_html(url)
        except Exception as e:
            print(f"    page failed {u}: {e}")
            continue
        text = page_text(h)
        prod = (api or {}).get("product") or {}
        line = (api or {}).get("holster_line") or {}
        pr = prod.get("component_price_range") or {}
        pmin = money(pr.get("min")) or money(prod.get("price"))
        pmax = money(pr.get("max")) or pmin
        promo = prod.get("promo_discount") or {}
        rate, off = money(promo.get("discount_rate")), money(promo.get("discount_usd"))
        regular = pmin
        if pmin is not None and (rate or off):  # live sale price (e.g. Black Friday 20% off)
            f = (lambda x: round(x * (1 - rate), 2)) if rate else (lambda x: round(x - off, 2))
            pmin, pmax = f(pmin), f(pmax)
        if pmin is None:
            m = re.search(r'"price"\s*:\s*"?([\d.]+)', h)
            pmin = pmax = float(m.group(1)) if m else 0.0
        title = prod.get("name") or meta(h, "og:title").split(" | ")[0]
        summ = prod.get("stock_item_summary") or {}
        avail = not summ.get("all_out_of_stock", False) and not re.search(r"\b(sold out|out of stock)\b", text[:4000], re.I)
        fit = trex_fitment(api) if api else []
        for f in fit:
            f["p"], f["p2"] = pmin, pmax
        opts = [{"name": a["name"], "values": [v["value"] for v in a.get("product_attribute_values") or []]}
                for a in prod.get("product_attributes") or []]
        colors = [c["name"] for c in (api or {}).get("colors") or [] if c.get("enabled")]
        if colors and not any(o["name"].lower().startswith("color") for o in opts):
            opts.append({"name": "Color", "values": colors})
        lt = prod.get("lead_time") or {}
        out.append({
            "site": site["name"], "id": ref.group(1), "handle": u.rsplit("/", 1)[-1], "title": title.strip(), "url": url,
            "image": prod.get("image_url") or meta(h, "og:image"), "type": "Holster " + (line.get("product_category_bullets") or ""),
            "tags": [], "vendor": "T.REX Arms", "body": (line.get("product_category_description_md") or text[:600])[:700],
            "pmin": pmin, "pmax": pmax, "avail": avail, "opts": opts, "variants": fit, "nvariants": len(fit),
            "quick": False, "ship": lt.get("max_days") or parse_days(text), "lead": lt.get("max_days"), "regular_price": regular,
        })
    return out

# ---------------------------------------------------------------- QVO Tactical (WooCommerce Store API, not Shopify)
QVO_HOLSTER_CAT = "1708"  # the shop's "Holsters" category
QVO_MAKE_CAT = re.compile(r"^(.+?)\s*\((iwb|owb)\)\s*$", re.I)

def qvo_money(prices):
    prices = prices or {}
    unit = 10 ** int(prices.get("currency_minor_unit") or 2)
    raw = prices.get("price") or prices.get("regular_price") or "0"
    try:
        return round(float(raw) / unit, 2)
    except Exception:
        return 0.0

def qvo_make(cats):
    """Gun make from a category like 'Glock (IWB)', not the holster-line categories."""
    for name in cats:
        m = QVO_MAKE_CAT.match(name.strip())
        if not m:
            continue
        label = m.group(1).strip(' "“”')
        if re.search(r"waistband|holster|kydex|discreet|wingman|secondary|minimal|pocket", label, re.I):
            continue
        found = detect_makes(label, title_only=True)
        return found[0] if found else label
    return ""

def qvo_fitment(h, make, price, avail):
    """WooCommerce product add-ons: the 'Firearm & Weapon Light' select is the fitment list."""
    pending = None
    for tok in re.findall(r"(<label\b[^>]*>.*?</label>|<select\b[^>]*>.*?</select>)", h, re.S | re.I):
        if tok.lower().startswith("<label"):
            pending = strip(tok)
            continue
        label, pending = pending or "", None
        if not re.search(r"firearm|weapon|gun|pistol|handgun", label, re.I):
            continue
        opts = []
        for raw in re.findall(r"<option[^>]*>(.*?)</option>", tok, re.S | re.I):
            name = re.sub(r"\s*\(\s*\+\s*\$\s*[\d,.]+\s*\)\s*$", "", strip(raw)).strip()
            if name and not re.match(r"select an option", name, re.I):
                opts.append(name)
        variants = []
        known = detect_makes(make, title_only=True) if make else []
        for o in opts:
            mk = known[0] if known else ((detect_makes(o, title_only=True) or [make])[0] if make or detect_makes(o, title_only=True) else "")
            if not mk:
                continue
            variants.append({"t": f"{mk} {o}".strip(), "p": price, "p2": price, "a": avail,
                             "src": "fit-api", "make": mk, "model": o})
        return label, variants
    return "", []

def scrape_qvo(site):
    """Public WooCommerce Store API. Fitment options live on each product page."""
    raw, page = [], 1
    while page <= 20:
        batch = fetch(f"{site['url']}/wp-json/wc/store/v1/products?category={QVO_HOLSTER_CAT}&per_page=100&page={page}")
        if not isinstance(batch, list) or not batch:
            break
        raw += batch
        if len(batch) < 100:
            break
        page += 1
    seen, out = set(), []
    for p in raw:
        if p.get("id") in seen:
            continue
        seen.add(p.get("id"))
        cats = [html.unescape(c.get("name") or "") for c in p.get("categories") or []]
        slugs = " ".join(c.get("slug") or "" for c in p.get("categories") or [])
        title = html.unescape(p.get("name") or "").strip()
        make = qvo_make(cats)
        bits = []
        blob = f"{title} {' '.join(cats)}"
        if re.search(r"appendix|appenidx", blob, re.I):
            bits.append("Appendix")
        if re.search(r"\biwb\b|inside-the-waistband", blob, re.I):
            bits.append("IWB")
        if re.search(r"\bowb\b|on-the-waistband", blob, re.I):
            bits.append("OWB")
        if re.search(r"pocket", blob, re.I):
            bits.append("Pocket")
        price = qvo_money(p.get("prices"))
        avail = bool(p.get("is_in_stock"))
        imgs = p.get("images") or []
        rec = {
            "site": site["name"], "id": str(p.get("id")), "handle": p.get("slug") or "",
            "title": title, "url": p.get("permalink") or f"{site['url']}/product/{p.get('slug')}/",
            "image": (imgs[0].get("src") if imgs else "") or "",
            "type": "Holster " + " ".join(bits), "tags": cats + (["Quick Ship"] if "quick-ship" in slugs else []),
            "vendor": site["name"], "body": strip(p.get("description") or "")[:700],
            "pmin": price, "pmax": price, "avail": avail, "opts": [], "variants": [],
            "nvariants": 0, "quick": "quick-ship" in slugs, "ship": None, "lead": None,
        }
        if not is_holster(rec):
            print(f"    skip non-holster: {title}")
            continue
        try:
            page_html = get_html(rec["url"])
            label, variants = qvo_fitment(page_html, make, price, avail)
            text = page_text(page_html)
            m = re.search(r"lead time of\s*(\d+)\s*[-–]\s*(\d+)\s*weeks", text, re.I)
            if m and not rec["quick"]:
                rec["ship"] = rec["lead"] = int(m.group(2)) * 5
            if label and variants:
                rec["opts"] = [{"name": label, "values": [v["model"] for v in variants]}]
                rec["variants"] = variants
                rec["nvariants"] = len(variants)
        except Exception as e:
            print(f"    page fetch failed {rec['url']}: {e}")
        if not rec["variants"] and make:
            rec["variants"] = [{"t": make, "p": price, "p2": price, "a": avail, "src": "fit-api",
                                "make": make, "model": make}]
            rec["nvariants"] = 1
        if rec["quick"]:
            rec["ship"] = 3
        out.append(rec)
        if len(out) % 25 == 0:
            print(f"    {len(out)} holsters fetched")
    print(f"  {site['name']}: {len(out)} holsters from the WooCommerce holsters category")
    return out

# ---------------------------------------------------------------- MWT (Shopify collection JSON; /products.json is rate-limited)
MWT_SKIP_OPT = re.compile(r"title|mag|bridge|pad|size|colou?r|hand|cant|clip", re.I)

def mwt_fitment(product, rec):
    """Gun labels from variant options, plus a 'fits the following models' sentence in the description."""
    variants = []
    for o in product.get("options") or []:
        if MWT_SKIP_OPT.search(o.get("name") or ""):
            continue
        for val in o.get("values") or []:
            if val and val != "Default Title":
                variants.append({"t": val, "p": rec["pmin"], "p2": rec["pmax"], "a": rec["avail"], "src": "option"})
    text = strip(product.get("body_html") or "")
    m = re.search(r"fits the following models?\s*[-–:]\s*(.+?)(?:\.|$)", text, re.I)
    if m:
        for part in re.split(r",|\band\b", m.group(1)):
            part = part.strip(" .")
            if part:
                variants.append({"t": part, "p": rec["pmin"], "p2": rec["pmax"], "a": rec["avail"], "src": "option"})
    return variants

def mwt_records(site, products):
    out = []
    for p in products:
        rec = shopify_record(site, p)
        if not is_holster(rec):
            print(f"    skip non-holster: {rec['title']}")
            continue
        rec["variants"] = mwt_fitment(p, rec)
        rec["nvariants"] = len(rec["variants"])
        if rec["variants"]:
            rec["opts"] = [{"name": "Fitment", "values": [v["t"] for v in rec["variants"]]}]
        rec["ship"] = parse_days(rec.get("body") or "")
        rec["lead"] = rec["ship"]
        rec["quick"] = bool(QUICK_RX.search(f"{rec['title']} {rec.get('type','')} {' '.join(rec.get('tags') or [])}"))
        out.append(rec)
    return out

def scrape_mwt(site):
    """Holsters collection. A 429 or any other failure reuses data/mwt-holsters.json."""
    url = f"{site['url']}/collections/holsters/products.json?limit=250"
    try:
        data = fetch(url, ua=BROWSER_UA)
        products = data["products"] if isinstance(data, dict) else data
        if not isinstance(products, list):
            raise ValueError("collection JSON had no product list")
        print(f"  MWT: live collection returned {len(products)} products")
    except Exception as e:
        print(f"  MWT live fetch failed ({e}); using {MWT_CACHE}")
        products = json.loads(MWT_CACHE.read_text(encoding="utf-8"))["products"]
    out = mwt_records(site, products)
    print(f"  {site['name']}: {len(out)} holsters")
    return out

def scrape(keep_all=False):
    previous = {}
    if DATA.exists():
        try:
            for p in json.loads(DATA.read_text(encoding="utf-8")).get("products") or []:
                previous.setdefault(p.get("site"), []).append(p)
        except Exception as e:
            print(f"  (could not read cached products: {e})")
    prods = []
    for s in SITES:
        print(f"scraping {s['name']} ...")
        try:
            kind = s.get("kind")
            if kind == "trex":
                got = scrape_trex(s)
            elif kind == "qvo":
                got = scrape_qvo(s)
            elif kind == "mwt":
                got = scrape_mwt(s)
            else:
                got = scrape_shopify(s)
        except Exception as e:
            print(f"  !! {s['name']} failed: {e}")
            got = []
        if not got and previous.get(s["name"]):
            got = previous[s["name"]]
            print(f"  {s['name']}: live scrape empty; reusing {len(got)} cached products")
        prods += got
    DATA.parent.mkdir(exist_ok=True)
    DATA.write_text(json.dumps({"scraped_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "products": prods}), encoding="utf-8")
    print(f"saved {len(prods)} products to {DATA}")

# ================================================================ build
SITE_NAME = "Holster Index"
DEFAULT_BASE = "https://holsters.example.com"
MAX_ITEMS, MAX_JSON = 300, 1_500_000
CARRY = [  # key, label, url slug, page heading
    ("iwb", "IWB", "iwb", "IWB (inside-the-waistband) holsters"),
    ("aiwb", "Appendix (AIWB)", "appendix-aiwb", "Appendix (AIWB) holsters"),
    ("owb", "OWB", "owb", "OWB (outside-the-waistband) holsters"),
    ("alt", "Alt carry", "alt-carry", "Alt carry holsters: shoulder, belly band, pocket, ankle, chest"),
    ("duty", "Duty / retention", "duty-retention", "Duty and retention holsters (non-concealed)"),
]
CARRY_LABEL = {k: l for k, l, _, _ in CARRY}
CARRY_SLUG = {k: s for k, _, s, _ in CARRY}
# Alt carry is shoulder, belly band, pocket, ankle, and chest. Thigh and drop-leg are duty.
ALT_RX = re.compile(r"shoulder|belly ?band|\bbelly\b|\bpocket\b|\bankle\b|\bchest\b", re.I)
THIGH_RX = re.compile(r"thigh|drop[ -]?leg|drop[ -]?rig|leg[ -](?:strap|shroud|harness)", re.I)
IWB_RX = re.compile(r"\biwb\b|inside[ -]the[ -]waist|inside waistband|carry type_inside|holster ride_inside", re.I)
AIWB_RX = re.compile(r"\baiwb\b|\bappendix\b", re.I)
OWB_RX = re.compile(r"\bowb\b|outside[ -]the[ -]waist|outside waistband|carry type_outside|paddle|belt slide|mid[ -]ride|low[ -]ride|hi[ -]ride", re.I)
PADDLE_RX = re.compile(r"paddle", re.I)
# Active retention. GLS and "heavy duty" materials are not this.
RETENTION_RX = re.compile(r"\bals\b|\bsls\b|level\s*(?:ii|iii|2|3)\b", re.I)
# Safariland ALS/SLS duty models, including RDSO / STX / nylon / Cordura suffixes.
DUTY_MODEL_RX = re.compile(r"\b(?:6280|6354|6360|6390|7360|7390)(?!\d)", re.I)
MODEL_NUM_TITLE_RX = re.compile(r"^(?:model\s+)?\d{3,5}\w*", re.I)

def carry_of(p):
    """Carry labels shared by the category pages and the /app/ filter.

    Thigh and drop-leg holsters are duty, not alt. A paddle is OWB, and also duty when
    it has ALS/SLS or Level II/III retention. Safariland Schema is IWB. IWB and AIWB
    are never duty. T.REX Arms: only the Titan (Level 2) is duty, and it is also OWB.
    """
    tags = [t for t in (p.get("tags") or []) if not t.startswith("BU:")]  # "BU: Duty Gear" is every Safariland item
    tax = " ".join(tags)
    title = p.get("title") or ""
    typ = p.get("type") or ""
    body = (p.get("body") or "")[:700]
    meta = f"{title} {typ} {tax}"
    site = p.get("site") or ""
    concealment = "Subcategory:Concealment" in tags or "Holster Type_Concealment" in tax

    head = f"{title} {typ} {tax}"
    # Title, product type, and the shop's tags win. The description is only a fallback,
    # so a cross-sell line ("looking for IWB versions") cannot relabel an OWB holster.
    head_iwb = bool(IWB_RX.search(head) or re.search(r"\bschema\b", title, re.I))
    head_owb = bool(OWB_RX.search(head))
    head_aiwb = bool(AIWB_RX.search(head))
    iwb = head_iwb or bool(IWB_RX.search(body) and not head_owb)
    aiwb = head_aiwb or bool(AIWB_RX.search(body) and not head_owb)
    if aiwb:
        iwb = True  # appendix carry is inside the waistband
    paddle = bool(PADDLE_RX.search(head) or (PADDLE_RX.search(body) and not head_iwb))
    owb = head_owb or paddle or bool(OWB_RX.search(body) and not head_iwb)
    # A hi-ride OWB that also lists "Holster Ride_Shoulder" is still a belt holster.
    shoulder_mount = bool(re.search(r"holster ride_shoulder", tax, re.I)) and (owb or paddle)
    alt = bool(ALT_RX.search(meta)) and not shoulder_mount
    thigh = bool(THIGH_RX.search(meta))
    retention = bool(RETENTION_RX.search(f"{title} {tax}"))
    listed_model = bool(DUTY_MODEL_RX.search(title))
    # "6354RDSO - ALS" and other model-number titles that name ALS/SLS or Level II/III.
    model_num_title = bool(MODEL_NUM_TITLE_RX.match(title.strip()) and RETENTION_RX.search(title))
    duty_tax = "Subcategory:Duty" in tags or "Holster Type_Duty" in tax or bool(re.search(r"\bduty rated\b", title, re.I))
    titan = site == "T.REX Arms" and bool(re.search(r"\btitan\b", title, re.I))

    duty = thigh or duty_tax or listed_model or titan
    if model_num_title and not concealment:
        duty = True
    # SLS/ALS on a non-concealment Safariland holster (for example the RDSQ suppressor holster).
    if site == "Safariland" and not concealment and retention:
        duty = True
    if paddle and retention:
        duty = True
    if titan:
        owb = True
    # MWT's Enforcer is a Level II / SLS duty holster and does not say OWB in the title.
    if site == "MWT" and re.search(r"level\s*(?:ii|2)\b|\bsls\b", f"{title} {tax}", re.I) and not (iwb or aiwb):
        duty = True
        owb = True
    # Concealment is a hint that the holster is IWB or OWB, not a reason to call it duty.
    if iwb or aiwb or (site == "T.REX Arms" and not titan):
        duty = False

    c = []
    if iwb:
        c.append("iwb")
    if aiwb:
        c.append("aiwb")
    if owb:
        c.append("owb")
    if alt and not thigh:
        c.append("alt")
    if duty:
        c.append("duty")
    return c

def slug(s):
    s = fnorm(s).replace("h&k", "hk").replace("s&w", "sw").replace("m&p", "mp").replace('"', "in").replace("+", " plus ")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "x"

def natkey(s):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", s)]

def snorm(s):
    s = fnorm(s).replace("h&k", "hk").replace("s&w", "sw").replace("m&p", "mp")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()

# QVO dropdown labels that the generic model list does not name. Order matters.
QVO_RULES = [
    (r"\b2k11 ?pro\b", "Kimber", "2K11 Pro"),
    (r"\b2k11\b", "Kimber", "2K11"),
    (r"\bkds9c\b", "Kimber", "KDS9C"),
    (r"\bcds9\b", "Kimber", "CDS9"),
    (r"\boz9 compact\b", "ZEV", "OZ9 Compact"),
    (r"\boz9 full", "ZEV", "OZ9 Full Size"),
    (r"\boz9 competition\b", "ZEV", "OZ9 Competition"),
    (r"\bpolymer 80 compact\b", "Polymer 80", "Compact"),
    (r"\bpolymer 80 full", "Polymer 80", "Full Size"),
    (r"\bpolymer 80 competition\b", "Polymer 80", "Competition"),
    (r"\baxe c\b", "Bul Armory", "Axe C"),
    (r"\baxe fs\b", "Bul Armory", "Axe FS"),
    (r"\bedc fs\b", "Bul Armory", "EDC FS"),
    (r"tac&pro|tac comp", "Bul Armory", "TAC Pro"),
    (r"\bultralight\b", "Bul Armory", "Ultralight"),
    (r"\bxp 3c\b", "Fusion Firearms", "XP 3C"),
    (r"\bxp pro\b", "Fusion Firearms", "XP Pro"),
    (r"\bmasada\b", "IWI", "Masada"),
    (r"\bmc2sc\b", "Mossberg", "MC2sc"),
    (r"\bmc2c\b", "Mossberg", "MC2c"),
    (r"\bh9\b", "Daniel Defense", "H9"),
    (r"\b2311 compact\b", "OA Defense", "2311 Compact"),
    (r"\b2311\b", "OA Defense", "2311"),
    (r"\barchon\b", "Archon", "Type B"),
    (r"\b5\.7\b", "FN", "Five-seveN"),
    (r"\bradian\b", "Canik", "Radian"),
    (r"\brival\b", "Canik", "Rival"),
    (r"\btti\b", "Canik", "TTI"),
    (r"\bsa-?35\b", "Springfield", "SA-35"),
    (r"\b2011 \(3\.5", "1911", '1911 Officer 3-3.5"'),
    (r"\b2011 \(4(?:\.25)?\b", "1911", '1911 Commander 4.25"'),
    (r"\b2011 \(5", "1911", '1911 Government 5"'),
    (r"mischief machine.*(fuse|xxl)|fdez|\bfuse\b", "Sig Sauer", "P365 Fuse"),
    (r"icarus ace 365 xl|icarus 365 xl", "Sig Sauer", "P365 XMacro"),
    (r"icarus (ace )?365|365 hybrid", "Sig Sauer", "P365"),
    (r"\bicarus 311\b", "2011", "2011"),
]
QVO_RULES_C = [(re.compile(rx), mk, md) for rx, mk, md in QVO_RULES]

def qvo_canon(text, hint=""):
    """One QVO firearm option, lights stripped, as canonical (make, model) pairs."""
    base = re.sub(r"\s*\(\s*\+\s*\$\s*[\d,.]+\s*\)\s*$", "", text or "")
    base = re.split(r"\s+w/", base, maxsplit=1)[0].strip()
    n = fnorm(base).replace("″", '"').replace("“", '"').replace("”", '"')
    if not n or n == "none" or n == "cz":
        return []
    out = []
    def add(mk, md):
        if (mk, md) not in out:
            out.append((mk, md))
    for rx, mk, md in QVO_RULES_C:
        if rx.search(n):
            add(mk, md)
    if any(md == "2K11 Pro" for _, md in out):
        out = [pair for pair in out if pair[1] != "2K11"]
    if any(md == "P365 XMacro" for _, md in out):
        out = [pair for pair in out if pair[1] != "P365"]
    # "FDEZ XXL" is a macro-length P365 grip, not the Fuse.
    if re.search(r"fdez|xxl", n) and not re.search(r"\bfuse\b", n):
        out = [(mk, "P365 XMacro" if md == "P365 Fuse" else md) for mk, md in out]
    if out:
        return out
    if re.match(r"^g\d", n):
        expanded = re.sub(r"\bg(?=\d)", "glock ", n).replace("/", " glock ")
        for md in models_in("Glock", expanded, raw_fallback=False):
            add("Glock", md)
        if out:
            return out
    for mk in detect_makes(base) or detect_makes(hint, title_only=True):
        mk = canon_make(mk)
        for md in models_in(mk, base, raw_fallback=False):
            add(mk, md)
    return out

def enrich(p):
    ctx = detect_makes(f"{p['title']} {p.get('type','')}", title_only=True)
    mk, md = list(ctx), []
    if p.get("site") == "QVO Tactical" and not p.get("variants"):
        for make, model in qvo_canon(p.get("title") or ""):
            k = f"{make}|{model}"
            if make not in mk:
                mk.append(make)
            if k not in md:
                md.append(k)
    for v in p["variants"]:
        if p.get("site") == "QVO Tactical":
            pairs = qvo_canon(v.get("model") or v.get("t") or "", v.get("make") or "")
            keys, makes = [], []
            for make, model in pairs:
                k = f"{make}|{model}"
                if k not in keys:
                    keys.append(k)
                if make not in makes:
                    makes.append(make)
            v["m"] = keys
            for m in makes:
                if m not in mk:
                    mk.append(m)
            for k in keys:
                if k not in md:
                    md.append(k)
            continue
        if v.get("src") == "fit-api":
            m = canon_make(v["make"])
            if m.lower() in ("n/a", "na", "other", "universal", ""):
                v["m"] = []
                continue
            keys = [f"{m}|{x}" for x in models_in(m, v["t"].split(" ", 1)[-1] if " " in v["t"] else v["model"], raw_fallback=False)
                    or models_in(m, v["model"], raw_fallback=True)]
            makes = [m]
        elif v.get("src") == "trex":
            m = canon_make(v["make"])
            keys, makes = [f"{m}|{x}" for x in models_in(m, v["t"], raw_fallback=False)], [m]
        else:
            keys, makes = fit_from_string(v["t"], ctx)
        v["m"] = keys
        for m in makes:
            if m not in mk:
                mk.append(m)
        for k in keys:
            if k not in md:
                md.append(k)
    if p["site"] == "LAS Concealment":
        # LAS model pages offer the whole gun family as an option; keep the gun named in the title
        tm = [k for k in fit_from_string(p["title"].split("|")[0], ctx)[0]]
        if tm:
            for v in p["variants"]:
                v["m"] = [k for k in v["m"] if k in tm]
            md = list(tm)
    if re.search(r"coming soon", p["title"], re.I):  # pre-order listings (Tenicor)
        p["avail"], p["ship"] = False, None
        for v in p["variants"]:
            v["a"] = False
    p["mk"], p["md"], p["carry"] = sorted(mk), sorted(md, key=natkey), carry_of(p)
    tagtxt = " ".join(t for t in p.get("tags") or [] if ":" not in t)
    optxt = " ".join(f"{o['name']} {' '.join(o['values'])}" for o in p.get("opts") or [])
    p["search"] = snorm(" ".join([p["title"], p["site"], p.get("type", ""), tagtxt, optxt, " ".join(p["mk"]),
                                  " ".join(x.split("|")[1] for x in p["md"]), " ".join(CARRY_LABEL[c] for c in p["carry"])]))
    return p

def public(p):
    """The normalized listing as published in data/holsters.json and embedded in pages."""
    return {"id": f"{slug(p['site'])}-{p['id']}", "site": p["site"], "title": p["title"], "url": p["url"], "image": p["image"],
            "type": p.get("type", ""), "price_min": round(p["pmin"], 2), "price_max": round(p["pmax"], 2),
            "in_stock": bool(p["avail"]), "quick_ship": bool(p.get("quick")), "ship_days": p.get("ship"),
            "carry": p["carry"], "makes": p["mk"], "models": p["md"],
            "options": [{"name": o["name"], "values": o["values"]} for o in p.get("opts") or []],
            "variants": [{"label": v["t"], "price_min": round(v["p"], 2), "price_max": round(v.get("p2", v["p"]), 2),
                          "in_stock": bool(v["a"]), "models": v.get("m", []), "source": v.get("src", "")} for v in p["variants"]],
            "search": p["search"]}

# ---------------------------------------------------------------- HTML helpers
E = html.escape
def money_s(a, b):
    return f"${a:,.2f}" if abs(a - b) < .005 else f"${a:,.2f} - ${b:,.2f}"

class Site:
    def __init__(self, base, local):
        self.base, self.local, self.urls = base.rstrip("/"), local, []

    def href(self, frm, to):
        """Relative link from page dir `frm` to page dir `to` (both like 'make/glock/' or '')."""
        up = "../" * frm.count("/")
        t = up + to
        if self.local:
            return t + "index.html"
        return t or "./"

    def abs(self, path):
        return f"{self.base}/{path}"

def card_html(p, model_key=None, q_tokens=()):
    vs = [v for v in p["variants"] if (model_key and model_key in v["models"])]
    if not vs and q_tokens:
        vs = [v for v in p["variants"] if all(t in snorm(v["label"]) for t in q_tokens)]
    badges = [f'<span class="badge">{E(p["site"])}</span>',
              '<span class="ok">In stock</span>' if p["in_stock"] else '<span class="out">Sold out</span>']
    if p["quick_ship"] or (p["ship_days"] is not None and p["ship_days"] < 5):
        badges.append('<span class="badge quick">Quick ship</span>')
    if p["ship_days"] is not None:
        badges.append(f'<span class="ship">Ships in ~{p["ship_days"]} business days</span>')
    opts = " · ".join(f'{E(o["name"])}: {len(o["values"])}' for o in p["options"] if len(o["values"]) > 1)
    vl = "".join(f'<li>{E(v["label"])} ({money_s(v["price_min"], v["price_max"])}){"" if v["in_stock"] else " (sold out)"}</li>'
                 for v in vs[:8])
    return (f'<li><article class="card"><a href="{E(p["url"])}" target="_blank" rel="noopener">'
            f'<img loading="lazy" src="{E(p["image"])}" alt="{E(p["title"])}" width="300" height="300"></a><div class="in">'
            f'<p class="badges">{" ".join(badges)}</p>'
            f'<h3><a href="{E(p["url"])}" target="_blank" rel="noopener">{E(p["title"])}</a></h3>'
            f'<p class="price">{money_s(p["price_min"], p["price_max"])}</p>'
            + (f'<p class="carry">{E(" · ".join(CARRY_LABEL[c] for c in p["carry"]))}</p>' if p["carry"] else "")
            + (f'<ul class="v">{vl}</ul>' if vl else "")
            + (f'<p class="opts">Options: {opts}</p>' if opts else "")
            + "</div></article></li>")

def jsonld(site, path, crumbs, items):
    lst = {"@context": "https://schema.org", "@type": "ItemList", "numberOfItems": len(items), "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "item": {
            "@type": "Product", "name": p["title"], "image": p["image"], "url": p["url"],
            "brand": {"@type": "Brand", "name": p["site"]},
            "offers": {"@type": "AggregateOffer", "priceCurrency": "USD", "lowPrice": p["price_min"], "highPrice": p["price_max"],
                       "offerCount": max(1, len(p["variants"])), "url": p["url"],
                       "availability": "https://schema.org/InStock" if p["in_stock"] else "https://schema.org/OutOfStock",
                       "seller": {"@type": "Organization", "name": p["site"]}}}} for i, p in enumerate(items)]}
    bc = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": site.abs(u)} for i, (n, u) in enumerate(crumbs)]}
    return "".join(f'<script type="application/ld+json">{json.dumps(x).replace("</", "<\\/")}</script>' for x in (lst, bc))

SHIP_OPTS = [("", "Any shipping speed"), ("quick", "Quick ship (under 5 days)"), ("10", "Under 2 weeks"), ("20", "Under 4 weeks")]
SORT_OPTS = [("", "Best match"), ("lo", "Price: low to high"), ("hi", "Price: high to low"), ("fast", "Fastest shipping")]

def filters_html(sites, makes):
    o = lambda vals: "".join(f'<option value="{E(v)}">{E(l)}</option>' for v, l in vals)
    return f'''<details class="filters" open><summary>Filters</summary><form id="f" onsubmit="return false">
<label class="grow"><span class="sr">Search</span><input id="q" type="search" placeholder="Search: gun, light, holster name, color..."></label>
<label><span class="sr">Make</span><select id="make"><option value="">Any make</option>{o([(m, m) for m in makes])}</select></label>
<label id="modelwrap" hidden><span class="sr">Model</span><select id="model"><option value="">Any model</option></select></label>
<label><span class="sr">Carry</span><select id="carry"><option value="">Any carry</option>{o([(k, l) for k, l, _, _ in CARRY])}</select></label>
<label><span class="sr">Shipping</span><select id="ship">{o(SHIP_OPTS)}</select></label>
<label><span class="sr">Sort</span><select id="sort">{o(SORT_OPTS)}</select></label>
<label class="chk"><input type="checkbox" id="stock" checked> In stock only</label>
<fieldset id="sites"><legend class="sr">Shops</legend>{"".join(f'<label class="chk"><input type="checkbox" class="site" value="{E(s)}" checked> {E(s)}</label>' for s in sites)}</fieldset>
<button id="clear" type="button">Clear</button></form></details>'''

def apply_preset(items, preset):
    r = [p for p in items if p["in_stock"]]
    if preset.get("make"):
        r = [p for p in r if preset["make"] in p["makes"]]
    if preset.get("model"):
        r = [p for p in r if f'{preset["make"]}|{preset["model"]}' in p["models"]]
    if preset.get("carry"):
        r = [p for p in r if preset["carry"] in p["carry"]]
    if preset.get("site"):
        r = [p for p in r if p["site"] == preset["site"]]
    return sorted(r, key=lambda p: (not p["quick_ship"], p["ship_days"] if p["ship_days"] is not None else 999, p["price_min"]))

def layout(site, path, title, desc, h1, crumbs, body, ld="", noindex=False, extra_head=""):
    up = "../" * path.count("/")
    nav = " ".join(f'<a href="{site.href(path, s + "/")}">{E(l)}</a>' for _, l, s, _ in CARRY)
    bc = " › ".join(f'<a href="{site.href(path, u)}">{E(n)}</a>' if i < len(crumbs) - 1 else f'<span aria-current="page">{E(n)}</span>'
                    for i, (n, u) in enumerate(crumbs))
    if not noindex:
        site.urls.append(path)
    about_current = ' aria-current="page"' if path == "about/" else ""
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#F4EFE4">
<meta name="theme-color" content="#16140F" media="(prefers-color-scheme: dark)">
<title>{E(title)}</title><meta name="description" content="{E(desc)}">
<link rel="icon" href="{up}assets/favicon-32.png" type="image/png" sizes="32x32">
<link rel="apple-touch-icon" href="{up}assets/apple-touch-icon.png" sizes="180x180">
<link rel="canonical" href="{E(site.abs(path))}">{'<meta name="robots" content="noindex">' if noindex else ''}
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{E(site.abs(path))}">
<meta property="og:image" content="{E(site.abs("assets/logo-512.webp"))}">
<meta property="og:image:width" content="512"><meta property="og:image:height" content="512">
<meta property="og:image:alt" content="Holster Index mascot">
<link rel="stylesheet" href="{up}assets/style.css">{extra_head}{ld}</head><body>
<header class="top"><a class="brand" href="{site.href(path, '')}"><img class="logo" src="{up}assets/logo-256.webp" width="40" height="40" alt="Holster Index mascot">{SITE_NAME}</a><nav aria-label="Site"><a href="{site.href(path, 'about/')}"{about_current}>About</a></nav><nav aria-label="Holster types">{nav} <a href="{site.href(path, 'make/')}">By gun</a></nav></header>
<nav class="crumbs" aria-label="Breadcrumb">{bc}</nav>
<main><h1>{E(h1)}</h1>{body}</main>
<footer><p>Prices, stock and shipping times are copied from each shop and may be out of date. <a href="{site.href(path, 'about/')}">About</a> · Data: <a href="{up}data/holsters.json">holsters.json</a> · <a href="{site.href(path, 'data/')}">data dictionary</a> · <a href="{up}llms.txt">llms.txt</a></p></footer>
</body></html>'''

def links_html(site, path, title, links):
    if not links:
        return ""
    return (f'<section class="links"><h2>{E(title)}</h2><ul>' +
            "".join(f'<li><a href="{site.href(path, u)}">{E(l)}</a> <span class="n">{n}</span></li>' for l, u, n in links) +
            "</ul></section>")

def listing_page(site, path, title, desc, h1, crumbs, items, preset, intro, related, all_sites, makes, models, when):
    shown = apply_preset(items, preset)
    mk = preset.get("make")
    mkey = f'{mk}|{preset["model"]}' if preset.get("model") else None
    cards = "".join(card_html(p, mkey) for p in shown[:MAX_ITEMS])
    data = {"items": [compact(p, mk) for p in items], "models": models, "preset": preset, "when": when}
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    up = "../" * path.count("/")
    body = (f'<p class="intro">{E(intro)}</p>{filters_html(all_sites, makes)}'
            f'<p id="meta" class="meta" aria-live="polite">{len(shown)} in-stock listings. Data scraped {E(when)}.</p>'
            f'<ul id="out" class="grid">{cards}</ul>{related}'
            f'<script id="data" type="application/json">{blob}</script><script src="{up}assets/app.js"></script>')
    return layout(site, path, title, desc, h1, crumbs, body, jsonld(site, path, crumbs, shown[:MAX_ITEMS])), len(blob)

def compact(p, make=None):
    """Smaller form embedded in pages: variants as [label, in_stock, models, price_min?, price_max?].
    On make/model pages only that make's fitment variants are kept (the rest are irrelevant there)."""
    q = {k: v for k, v in p.items() if k != "variants"}
    vs = []
    for v in p["variants"]:
        if make and v["models"] and not any(k.startswith(make + "|") for k in v["models"]):
            continue
        a = [v["label"], 1 if v["in_stock"] else 0, v["models"]]
        if abs(v["price_min"] - p["price_min"]) > .005 or abs(v["price_max"] - p["price_max"]) > .005:
            a += [v["price_min"], v["price_max"]]
        vs.append(a)
    q["v"] = vs
    return q

def too_big(items, make=None):
    return len(items) > MAX_ITEMS or len(json.dumps([compact(p, make) for p in items], separators=(",", ":"))) > MAX_JSON

class Builder:
    def __init__(self, site, items, models, makes, when):
        self.site, self.items, self.models, self.makes, self.when = site, items, models, makes, when
        self.sites = sorted({p["site"] for p in items})
        self.pages = 0

    def write(self, path, text):
        f = DIST / path / "index.html"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        self.pages += 1

    def section(self, path, title, desc, h1, crumbs, items, preset, intro, related_links, depth=0):
        """Writes a listing page, or a hub plus sub-pages sliced by holster type (then by shop) if it is too big."""
        rel = links_html(self.site, path, "Related pages", related_links)
        if too_big(items, preset.get("make")) and depth < 2:
            if not preset.get("carry"):
                slices = [(CARRY_SLUG[k] + "/", l, {"carry": k}, [p for p in items if k in p["carry"]]) for k, l, _, _ in CARRY]
                other = [p for p in items if not p["carry"]]
                if other:
                    slices.append(("other/", "Other / unclassified", {}, other))
            else:
                slices = [(slug(s) + "/", s, {"site": s}, [p for p in items if p["site"] == s]) for s in self.sites]
            slices = [s for s in slices if s[3]]
            sub = []
            for sp, label, extra, its in slices:
                pre = {**preset, **extra}
                n = len(apply_preset(its, pre))
                self.section(path + sp, f"{label} - {title}", f"{label}: {desc}", f"{h1}: {label}",
                             crumbs + [(label, path + sp)], its, pre, intro, related_links, depth + 1)
                sub.append((f"{h1}: {label}", path + sp, n))
            preview = "".join(card_html(p, None) for p in apply_preset(items, preset)[:12])
            body = (f'<p class="intro">{E(intro)} This set is large, so it is split by '
                    f'{"holster type" if not preset.get("carry") else "shop"}.</p>'
                    + links_html(self.site, path, "Browse", sub)
                    + f'<h2>Fast-shipping picks</h2><ul class="grid">{preview}</ul>' + rel)
            self.write(path, layout(self.site, path, title, desc, h1, crumbs, body,
                                    jsonld(self.site, path, crumbs, apply_preset(items, preset)[:12])))
            return
        text, _ = listing_page(self.site, path, title, desc, h1, crumbs, items, preset, intro, rel, self.sites,
                               sorted({m for p in items for m in p["makes"]}, key=str.lower), self.models, self.when)
        self.write(path, text)

def desc_for(label, items):
    ins = [p for p in items if p["in_stock"]]
    shops = sorted({p["site"] for p in items})
    lo = min((p["price_min"] for p in ins), default=0)
    return (f"Compare {len(ins)} in-stock {label} from {', '.join(shops)}. "
            f"Filter by gun, carry style and shipping speed{f'; prices from ${lo:,.0f}' if lo else ''}.")

def about_body(site):
    """Prose for /about/. Shop links come from SITES; internal links stay relative."""
    shops = "".join(f'<li><a href="{E(s["url"])}" rel="noopener">{E(s["name"])}</a></li>' for s in SITES)
    up = "../"
    return f'''<div class="about">
    <div>I found it pointless to Google holster manufactures for specific makes and models. All the search results end up being the same 5-10 sites that say they will make anything, but only produce middling garbage.
    Over time, I have built my own list of sites to check, but still that requires clicking through all of them to see if they do any cool ones. So instead, I told the bots to do it for me. This is that.</div>
<p class="bot-label"><span class="bot-text">BOT TEXT</span></p>
<p>Holster searches are buried in SEO spam. Checking each shop by hand for one gun and one configuration is tedious. This site indexes only a hand-picked set of shops, so those listings can be compared in one place.</p>
<h2>Shops</h2>
<p>The index covers these shops:</p>
<ul>{shops}</ul>
{unscrapable_html()}
<h2>How it works</h2>
<p>An automated scraper reads each shop's public product data every day, around 5am Pacific, and the static site is rebuilt from that data. Prices, stock, and ship times can lag behind the shop, so confirm them on the shop's page before you buy.</p>
<h2>What the filters mean</h2>
<p>Carry type is how the holster is worn. IWB is inside the waistband. Appendix is the appendix position, and it is also inside the waistband. OWB is outside the waistband. Alt carry is shoulder, belly band, pocket, ankle, and chest. Duty/retention is open carry with a retention device, including thigh and drop-leg holsters.</p>
<p>An IWB or appendix listing is never also duty. A thigh or drop-leg holster is duty, not alt carry. A paddle holster is OWB. A paddle that has ALS, SLS, or Level II/III retention is OWB and duty, and a duty holster can be OWB as well.</p>
<p>Ship speed is the shop's stated lead time. Quick ship means under 5 days, then under 2 weeks, then under 4 weeks. In stock means at least one option can be bought now. The pages start with in-stock listings.</p>
<h2>Disclaimers</h2>
<p>This site is not affiliated with any of the shops. There are no affiliate links and no tracking. Trademarks belong to their owners.</p>
<h2>For AIs and developers</h2>
<p>The same information is available as text and JSON: <a href="{up}llms.txt">llms.txt</a>, <a href="{up}data/holsters.json">holsters.json</a>, and the <a href="{site.href("about/", "data/")}">data dictionary</a>.</p>
<p>The code and the daily rebuild are on <a href="https://github.com/nexus-uw/vYh0avqVvvxurX3GNYYQH3a9jvubMcGST5MsohKYeQ2ZkwQzAy8RY" rel="noopener">GitHub</a>.</p>
<h2>Suggest a shop</h2>
<p>If you know a shop I should add, <a href="https://github.com/nexus-uw/vYh0avqVvvxurX3GNYYQH3a9jvubMcGST5MsohKYeQ2ZkwQzAy8RY/issues/new?template=suggest-a-shop.md" rel="noopener">open an issue</a>. Include the shop's URL and what makes it good.</p>
<h2>The list is my opinion</h2>
<p>The list of shops is based on my personal opinions. There are likely other great holster makers that aren't listed, just because they haven't come across my radar yet. Leaving a shop out isn't a judgment against it.</p>
</div>'''

def unscrapable_html():
    if not UNSCRAPABLE:
        return ""
    items = "".join(
        f'<li><a href="{E(s["url"])}" rel="noopener">{E(s["name"])}</a> — {E(s["note"])}</li>'
        for s in UNSCRAPABLE)
    return f'''<h2>Unparseable bitches that make good holsters</h2>
<p>These shops make good holsters, but I could not get a reliable product feed, so they are not in the index.</p>
<ul>{items}</ul>'''

def about_ld(site, desc):
    crumbs = [("Home", ""), ("About", "about/")]
    page = {"@context": "https://schema.org", "@type": "AboutPage", "name": "About",
            "url": site.abs("about/"), "description": desc,
            "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": site.abs("")}}
    bc = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": site.abs(u)} for i, (n, u) in enumerate(crumbs)]}
    return "".join(f'<script type="application/ld+json">{json.dumps(x).replace("</", "<\\/")}</script>' for x in (page, bc))

def build():
    global MAX_ITEMS
    MAX_ITEMS = int(opt("max-items", MAX_ITEMS))
    base = opt("base-url", DEFAULT_BASE)
    site = Site(base, bool(opt("local")))
    d = json.loads(DATA.read_text(encoding="utf-8"))
    raw = d["products"]
    keep = raw if opt("all") else [p for p in raw if is_holster(p)]
    removed = {}
    for p in raw:
        if p not in keep:
            removed[p["site"]] = removed.get(p["site"], 0) + 1
    print(f"filtered out {len(raw) - len(keep)} non-holster items: {removed}")
    items = [public(enrich(p)) for p in keep]
    when = d["scraped_at"]
    # make -> model list, built from the data (canonical names, de-duplicated)
    counts = {}
    for p in items:
        for k in p["models"]:
            mk, md = k.split("|", 1)
            counts.setdefault(mk, {}).setdefault(md, 0)
            counts[mk][md] += 1
    models = {mk: sorted(([m, n] for m, n in v.items()), key=lambda x: natkey(x[0])) for mk, v in sorted(counts.items())}
    makes = sorted({m for p in items for m in p["makes"]}, key=str.lower)
    if DIST.exists():
        shutil.rmtree(DIST)
    (DIST / "assets").mkdir(parents=True)
    (DIST / "assets" / "app.js").write_text(APP_JS, encoding="utf-8")
    (DIST / "assets" / "style.css").write_text(CSS, encoding="utf-8")
    for name in ("logo-256.webp", "logo-512.webp", "favicon-32.png", "apple-touch-icon.png"):
        (DIST / "assets" / name).write_bytes((Path("assets") / name).read_bytes())
    b = Builder(site, items, models, makes, when)
    make_count = {m: sum(1 for p in items if m in p["makes"]) for m in makes}
    carry_links = [(h, s + "/", sum(1 for p in items if k in p["carry"])) for k, l, s, h in CARRY]
    make_links = [(f"{m} holsters", f"make/{slug(m)}/", make_count[m]) for m in makes]
    # categories
    for k, l, s, h in CARRY:
        its = [p for p in items if k in p["carry"]]
        b.section(s + "/", f"{h} - compare prices & shipping | {SITE_NAME}", desc_for(h.split(":")[0].lower(), its), h,
                  [("Home", ""), (l, s + "/")], its, {"carry": k},
                  f"{len(its)} {l} listings across {len({p['site'] for p in its})} shops.",
                  [x for x in carry_links if x[1] != s + "/"] + make_links[:12])
    # makes and models
    for m in makes:
        its = [p for p in items if m in p["makes"]]
        ms = slug(m)
        mlinks = [(f"{m} {md} holsters" if not md.startswith(m) else f"{md} holsters", f"make/{ms}/{slug(md)}/", n)
                  for md, n in models.get(m, [])]
        b.section(f"make/{ms}/", f"{m} holsters: compare {len(its)} IWB, OWB & duty options | {SITE_NAME}",
                  desc_for(f"{m} holsters", its), f"{m} holsters", [("Home", ""), ("By gun", "make/"), (m, f"make/{ms}/")],
                  its, {"make": m}, f"Holsters listed as fitting {m} pistols.",
                  mlinks + carry_links)
        for md, n in models.get(m, []):
            key = f"{m}|{md}"
            mits = [p for p in its if key in p["models"]]
            name = md if md.startswith(m) else f"{m} {md}"
            b.section(f"make/{ms}/{slug(md)}/", f"{name} holsters: {len(mits)} options compared | {SITE_NAME}",
                      desc_for(f"{name} holsters", mits), f"{name} holsters",
                      [("Home", ""), ("By gun", "make/"), (m, f"make/{ms}/"), (md, f"make/{ms}/{slug(md)}/")],
                      mits, {"make": m, "model": md}, f"Holsters listed as fitting the {name}. Matching fitment options are shown on each card.",
                      [(f"All {m} holsters", f"make/{ms}/", len(its))] + [x for x in mlinks if x[1] != f"make/{ms}/{slug(md)}/"][:30] + carry_links)
    # make directory
    body = "".join(f'<section class="links"><h2><a href="{site.href("make/", f"make/{slug(m)}/")}">{E(m)}</a> '
                   f'<span class="n">{make_count[m]}</span></h2><ul>' +
                   "".join(f'<li><a href="{site.href("make/", f"make/{slug(m)}/{slug(md)}/")}">{E(md)}</a> <span class="n">{n}</span></li>'
                           for md, n in models.get(m, [])) + "</ul></section>" for m in makes)
    b.write("make/", layout(site, "make/", f"Holsters by gun make and model | {SITE_NAME}",
                            f"Find holsters for {len(makes)} pistol makes and {sum(len(v) for v in models.values())} models.",
                            "Holsters by gun", [("Home", ""), ("By gun", "make/")], body))
    # home page: a hub (the full set is larger than one page should be)
    shops = sorted({p["site"] for p in items})
    shop_links = "".join(f"<li>{E(s)} <span class='n'>{sum(1 for p in items if p['site'] == s)}</span></li>" for s in shops)
    preview = "".join(card_html(p) for p in apply_preset(items, {})[:24])
    body = (f'<p class="intro">{len(items)} holster listings from {len(shops)} shops, updated {E(when)}. '
            f'Pick a holster type or your gun, or <a href="{site.href("", "app/")}">search everything</a>.</p>'
            + links_html(site, "", "Holster types", carry_links)
            + links_html(site, "", "Popular makes", sorted(make_links, key=lambda x: -x[2])[:16])
            + f'<section class="links"><h2>Shops</h2><ul>{shop_links}</ul></section>'
            + f'<h2>Fast-shipping, in-stock picks</h2><ul class="grid">{preview}</ul>')
    b.write("", layout(site, "", f"{SITE_NAME}: compare holsters from {len(shops)} shops by gun, carry and ship time",
                       f"Compare {len(items)} holsters from {', '.join(shops)} by gun fitment, carry style, price, stock and shipping speed.",
                       "Holster Index", [("Home", "")], body, jsonld(site, "", [("Home", "")], apply_preset(items, {})[:24])))
    # full interactive app (loads data/holsters.json; noindex)
    up = "../"
    body = (f'<p class="intro">Every listing, with all filters. Needs a web server '
            f'(<code>python3 -m http.server -d dist</code>) because it loads <code>data/holsters.json</code>.</p>'
            f'{filters_html(shops, makes)}<p id="meta" class="meta" aria-live="polite">Loading...</p><ul id="out" class="grid"></ul>'
            f'<script id="data" type="application/json">{json.dumps({"src": up + "data/holsters.json", "models": models, "preset": {}, "when": when})}</script>'
            f'<script src="{up}assets/app.js"></script>')
    b.write("app/", layout(site, "app/", f"Search all holsters | {SITE_NAME}", "Search and filter every holster listing.",
                           "Search all holsters", [("Home", ""), ("Search", "app/")], body, noindex=True))
    # AI-readable data
    (DIST / "data").mkdir(exist_ok=True)
    full = {"scraped_at": when, "count": len(items), "makes": makes, "models": models,
            "carry_types": {k: l for k, l, _, _ in CARRY}, "listings": items}
    (DIST / "data" / "holsters.json").write_text(json.dumps(full, separators=(",", ":")), encoding="utf-8")
    for k, l, s, h in CARRY:
        its = [p for p in items if k in p["carry"]]
        (DIST / "data" / f"category-{s}.json").write_text(json.dumps({"scraped_at": when, "carry": k, "label": l, "count": len(its),
                                                                       "listings": its}, separators=(",", ":")), encoding="utf-8")
    b.write("data/", layout(site, "data/", f"Data dictionary | {SITE_NAME}", "Field definitions for the holster index JSON data.",
                            "Data dictionary", [("Home", ""), ("Data", "data/")], DATA_DICT_HTML))
    about_desc = "Why this holster index exists, which shops it covers, and how the filters work."
    b.write("about/", layout(site, "about/", f"About | {SITE_NAME}", about_desc, "About",
                             [("Home", ""), ("About", "about/")], about_body(site), about_ld(site, about_desc)))
    (DIST / "llms.txt").write_text(LLMS_TXT.format(base=site.base, when=when, n=len(items), shops=", ".join(shops),
                                                     cats="\n".join(f"- {site.base}/{s}/ : {h}" for k, l, s, h in CARRY),
                                                     catjson="\n".join(f"- {site.base}/data/category-{s}.json" for k, l, s, h in CARRY)),
                                   encoding="utf-8")
    prefix = urllib.parse.urlparse(site.base).path.rstrip("/")
    (DIST / "robots.txt").write_text(
        f"User-agent: *\nAllow: {prefix or ''}/\nDisallow: {prefix}/app/\nSitemap: {site.base}/sitemap.xml\n",
        encoding="utf-8")
    (DIST / ".nojekyll").write_text("", encoding="utf-8")
    day = datetime.now().strftime("%Y-%m-%d")
    (DIST / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
                                      "".join(f"<url><loc>{E(site.abs(u))}</loc><lastmod>{day}</lastmod></url>\n" for u in dict.fromkeys(site.urls)) +
                                      "</urlset>\n", encoding="utf-8")
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file())
    print(f"built {DIST}/ : {b.pages} pages, {len(site.urls)} in sitemap, {len(items)} listings, {size/1e6:.1f} MB")
    by = {}
    for p in items:
        by[p["site"]] = by.get(p["site"], 0) + 1
    print("listings per shop:", by)
    return items, models

DATA_DICT_HTML = """<p class="intro">Everything on this site is generated from <a href="../data/holsters.json">data/holsters.json</a>.
Per-type subsets: <code>data/category-&lt;type&gt;.json</code>.</p>
<table class="dd"><thead><tr><th>Field</th><th>Type</th><th>Meaning</th></tr></thead><tbody>
<tr><td>id</td><td>string</td><td>Stable id: shop slug + the shop's product id.</td></tr>
<tr><td>site</td><td>string</td><td>Shop name (also the seller and brand).</td></tr>
<tr><td>title, url, image, type</td><td>string</td><td>Product name, product page, main image, and the shop's own product type.</td></tr>
<tr><td>price_min, price_max</td><td>number (USD)</td><td>Lowest and highest variant price, before add-on options.</td></tr>
<tr><td>in_stock</td><td>bool</td><td>At least one variant can be bought now.</td></tr>
<tr><td>quick_ship</td><td>bool</td><td>The shop labels the product Quick Ship.</td></tr>
<tr><td>ship_days</td><td>int or null</td><td>Approximate business days until it ships, from the shop's stated lead time. Null when unknown.</td></tr>
<tr><td>carry</td><td>list</td><td>Holster types: iwb, aiwb, owb, alt (shoulder, belly band, pocket, ankle, chest), duty (open-carry retention, including thigh and drop-leg). A listing is never both iwb/aiwb and duty.</td></tr>
<tr><td>makes</td><td>list</td><td>Gun makes the holster fits, normalized (e.g. H&amp;K, S&amp;W, Sig Sauer).</td></tr>
<tr><td>models</td><td>list</td><td>"Make|Model" keys, normalized (e.g. "Glock|Glock 19", "H&amp;K|VP9").</td></tr>
<tr><td>options</td><td>list</td><td>Every option the shop offers (name and values), such as hand, color, mount, light.</td></tr>
<tr><td>variants</td><td>list</td><td>Fitment variants: label, price range, in_stock, models, and source (option, fit-api, trex, tag).</td></tr>
<tr><td>search</td><td>string</td><td>Lower-case text used by the search box.</td></tr>
</tbody></table>
<p>Top-level keys: scraped_at, count, makes, models (make → [model, listing count]), carry_types, listings.</p>"""

LLMS_TXT = """# Holster Index

> A static price index of pistol holsters from {shops}. {n} listings, scraped {when}.
> Each listing has price, stock, shipping lead time, carry type, and normalized gun fitment (make and model).

## Pages
- {base}/ : home, links to everything
- {base}/about/ : what this site is, which shops it covers, and how the filters work
{cats}
- {base}/make/ : all gun makes and models
- {base}/make/<make>/ : holsters for one make, e.g. {base}/make/glock/
- {base}/make/<make>/<model>/ : holsters for one model, e.g. {base}/make/glock/glock-19/
- Large pages are split into sub-pages by holster type (e.g. /make/glock/iwb/) or by shop.
- {base}/data/ : data dictionary

## Data (JSON)
- {base}/data/holsters.json : every listing (fields described at {base}/data/)
{catjson}

## Notes
- Prices and stock are copied from the shops' public product data and can be out of date; always check the shop page.
- ship_days are the shops' stated lead times in business days.
"""

APP_JS = r"""(()=>{
const $=id=>document.getElementById(id);
const cfg=JSON.parse($('data').textContent);
const LABEL={iwb:'IWB',aiwb:'Appendix (AIWB)',owb:'OWB',alt:'Alt carry',duty:'Duty / retention'};
const norm=s=>(s||'').toLowerCase().replace(/h\s*&\s*k/g,'hk').replace(/s\s*&\s*w/g,'sw').replace(/m\s*&\s*p/g,'mp').replace(/[^a-z0-9]+/g,' ').trim();
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>'$'+n.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const money=(a,b)=>Math.abs(a-b)<.005?fmt(a):fmt(a)+' - '+fmt(b);
const P=cfg.preset||{};
const DEF={q:'',make:P.make||'',model:P.model||'',carry:P.carry||'',ship:'',sort:'',stock:'1',sites:''};
const KEYS=Object.keys(DEF);
let D=[];
const isQuick=p=>p.quick_ship||(p.ship_days!=null&&p.ship_days<5);
function shipOK(p,s){if(!s)return true;if(s==='quick')return isQuick(p);return isQuick(p)||(p.ship_days!=null&&p.ship_days<=+s)}
function fillMakes(){const sel=$('make');const have=new Set([...sel.options].map(o=>o.value));
 const counts={};D.forEach(p=>p.makes.forEach(m=>counts[m]=(counts[m]||0)+1));
 Object.keys(counts).forEach(m=>{if(!have.has(m)){const o=document.createElement('option');o.value=o.textContent=m;sel.appendChild(o)}});
 [...sel.options].forEach(o=>{if(o.value)o.textContent=`${o.value} (${counts[o.value]||0})`});}
function fillModels(keep){const mk=$('make').value,sel=$('model');
 $('modelwrap').hidden=!mk;sel.disabled=!mk;
 const list=(cfg.models[mk]||[]).map(([m])=>[m,D.filter(p=>p.models.includes(mk+'|'+m)).length]).filter(x=>x[1]>0);
 sel.innerHTML='<option value="">Any '+esc(mk)+' model</option>'+list.map(([m,n])=>`<option value="${esc(m)}">${esc(m)} (${n})</option>`).join('');
 if(keep&&list.some(x=>x[0]===keep))sel.value=keep;}
function readURL(){const u=new URLSearchParams(location.search),s={...DEF};KEYS.forEach(k=>{if(u.has(k))s[k]=u.get(k)});return s}
function apply(s){$('q').value=s.q;$('make').value=s.make;if($('make').value!==s.make)$('make').value='';
 fillModels(s.model);$('carry').value=s.carry;$('ship').value=s.ship;$('sort').value=s.sort;$('stock').checked=s.stock!=='0';
 const inc=s.sites?s.sites.split(','):null;document.querySelectorAll('.site').forEach(c=>c.checked=!inc||inc.includes(c.value));}
function state(){const all=[...document.querySelectorAll('.site')],on=all.filter(c=>c.checked).map(c=>c.value);
 return{q:$('q').value.trim(),make:$('make').value,model:$('model').value,carry:$('carry').value,ship:$('ship').value,
  sort:$('sort').value,stock:$('stock').checked?'1':'0',sites:on.length===all.length?'':on.join(',')}}
function writeURL(s){const u=new URLSearchParams();KEYS.forEach(k=>{if(s[k]!==DEF[k])u.set(k,s[k])});
 const qs=u.toString();history.replaceState(null,'',qs?'?'+qs:location.pathname)}
function card(p,key,toks){
 let vs=key?p.variants.filter(v=>v.models.includes(key)):[];
 if(!vs.length&&toks.length)vs=p.variants.filter(v=>toks.every(t=>(' '+v._h).includes(' '+t)));
 const b=[`<span class="badge">${esc(p.site)}</span>`,p.in_stock?'<span class="ok">In stock</span>':'<span class="out">Sold out</span>'];
 if(isQuick(p))b.push('<span class="badge quick">Quick ship</span>');
 if(p.ship_days!=null)b.push(`<span class="ship">Ships in ~${p.ship_days} business days</span>`);
 const opts=p.options.filter(o=>o.values.length>1).map(o=>`${esc(o.name)}: ${o.values.length}`).join(' · ');
 const vl=vs.slice(0,8).map(v=>`<li>${esc(v.label)} (${money(v.price_min,v.price_max)})${v.in_stock?'':' (sold out)'}</li>`).join('');
 return `<li><article class="card"><a href="${esc(p.url)}" target="_blank" rel="noopener"><img loading="lazy" src="${esc(p.image)}" alt="${esc(p.title)}" width="300" height="300"></a><div class="in">`+
  `<p class="badges">${b.join(' ')}</p><h3><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)}</a></h3>`+
  `<p class="price">${money(p.price_min,p.price_max)}</p>`+(p.carry.length?`<p class="carry">${p.carry.map(c=>LABEL[c]).join(' · ')}</p>`:'')+
  (vl?`<ul class="v">${vl}</ul>`:'')+(opts?`<p class="opts">Options: ${opts}</p>`:'')+`</div></article></li>`}
function render(){const s=state();writeURL(s);
 const toks=norm(s.q).split(' ').filter(Boolean),key=s.make&&s.model?s.make+'|'+s.model:null;
 const on=new Set([...document.querySelectorAll('.site:checked')].map(x=>x.value));
 let r=D.filter(p=>on.has(p.site)&&(s.stock==='0'||p.in_stock)&&(!s.make||p.makes.includes(s.make))&&(!key||p.models.includes(key))&&
  (!s.carry||p.carry.includes(s.carry))&&shipOK(p,s.ship)&&(!toks.length||toks.every(t=>p._h.includes(' '+t))));
 const sd=p=>p.ship_days??999;
 if(s.sort==='lo')r.sort((a,b)=>a.price_min-b.price_min);else if(s.sort==='hi')r.sort((a,b)=>b.price_min-a.price_min);
 else if(s.sort==='fast')r.sort((a,b)=>sd(a)-sd(b)||a.price_min-b.price_min);
 else r.sort((a,b)=>(isQuick(b)&&b.quick_ship)-(isQuick(a)&&a.quick_ship)||sd(a)-sd(b)||a.price_min-b.price_min);
 $('meta').textContent=`${r.length} of ${D.length} listings${r.length>300?' (showing the first 300, narrow the filters)':''}. Data scraped ${cfg.when}.`;
 $('out').innerHTML=r.slice(0,300).map(p=>card(p,key,toks)).join('');
 window.__holsterCount=r.length;}
function init(items){D=items;D.forEach(p=>{if(p.v){p.variants=p.v.map(a=>({label:a[0],in_stock:!!a[1],models:a[2],price_min:a[3]??p.price_min,price_max:a[4]??p.price_max}));delete p.v}
 p.variants.forEach(v=>v._h=norm(v.label));p._h=' '+p.search+' '+p.variants.map(v=>v._h).join(' ')});
 fillMakes();apply(readURL());render();
 ['q','carry','ship','sort','stock','model'].forEach(i=>$(i).addEventListener('input',render));
 $('make').addEventListener('input',()=>{fillModels('');render()});
 document.querySelectorAll('.site').forEach(e=>e.addEventListener('change',render));
 $('clear').addEventListener('click',()=>{apply(DEF);render()});}
const det=document.querySelector('details.filters');
if(det&&matchMedia('(max-width: 719px)').matches&&!location.search)det.open=false;
if(cfg.items)init(cfg.items);
else fetch(cfg.src).then(r=>r.json()).then(d=>init(d.listings)).catch(e=>{$('meta').textContent='Could not load data ('+e+'). Serve the site with: python3 -m http.server -d dist'});
})();"""

CSS = r""":root{color-scheme:light;--fg:#1C1A14;--mut:#6B5A3C;--bg:#F4EFE4;--card:#FFFCF6;--header:#FFFCF6;--line:#D4C4A8;--acc:#B44810;--acc2:#4A5C28;--badge-bg:#EFE4D0;--badge-fg:#1C1A14;--quick-bg:#E4EBD6;--quick-fg:#2C4014;--ok:#4A5C28;--out:#9A3412;--field-bg:#FFFCF6;--field-fg:#1C1A14;--field-border:#6B5A3C;--btn-bg:#EFE6D6;--btn-fg:#1C1A14;--img-bg:#FFFCF6;--chip:#FFFCF6}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--fg:#F0E6D4;--mut:#A89470;--bg:#16140F;--card:#242018;--header:#242018;--line:#3A3428;--acc:#E07030;--acc2:#A8B86A;--badge-bg:#3A3428;--badge-fg:#F0E6D4;--quick-bg:#2A3218;--quick-fg:#D5E2A4;--ok:#A8B86A;--out:#F0A090;--field-bg:#16140F;--field-fg:#F0E6D4;--field-border:#A89470;--btn-bg:#2E2920;--btn-fg:#F0E6D4;--img-bg:#FFFCF6;--chip:#242018}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg)}
a{color:var(--acc)}header.top{display:flex;flex-wrap:wrap;gap:.4rem 1rem;align-items:center;padding:.6rem .8rem;background:var(--header);border-bottom:1px solid var(--line)}
.brand{display:inline-flex;align-items:center;gap:.45rem;font-weight:700;color:var(--fg);text-decoration:none}.logo{width:40px;height:40px;border-radius:50%;display:block;flex:none}header nav{display:flex;flex-wrap:wrap;gap:.3rem .8rem;font-size:.9rem}
.bot-text{display:inline-block;margin:0 0 .9rem;padding:.3rem .7rem;font-weight:800;letter-spacing:.08em;font-size:.8rem;line-height:1.2;border-radius:4px;background:var(--fg);color:var(--bg);border:2px solid var(--fg)}
.about p,.about li{max-width:68ch}.about h2{margin:1.15rem 0 .25rem;font-size:1.05rem}.about ul{padding-left:1.2rem;margin:.3rem 0 .8rem}
.crumbs{padding:.4rem .8rem;font-size:.85rem;color:var(--mut)}main{padding:0 .8rem 2rem;max-width:1400px;margin:0 auto}
h1{font-size:1.35rem;margin:.4rem 0}h2{font-size:1.1rem}.intro,.meta{color:var(--mut)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
details.filters{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:.5rem;margin:.5rem 0;color:var(--fg)}
details.filters summary{cursor:pointer;font-weight:600;padding:.3rem}
#f{display:flex;flex-direction:column;gap:.5rem;margin-top:.4rem}
#f input[type=search],#f select{width:100%;padding:.55rem;font-size:16px;border:1px solid var(--field-border);border-radius:6px;background:var(--field-bg);color:var(--field-fg)}
#f fieldset{border:0;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:.3rem .9rem}.chk{display:flex;gap:.35rem;align-items:center}
#clear{padding:.5rem 1rem;border:1px solid var(--field-border);border-radius:6px;background:var(--btn-bg);color:var(--btn-fg);font-size:15px}
.grid{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.6rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden;height:100%;display:flex;flex-direction:column;color:var(--fg)}
.card img{width:100%;height:auto;aspect-ratio:1;object-fit:contain;background:var(--img-bg);display:block}
.card .in{padding:.5rem;font-size:.85rem}.card h3{font-size:.92rem;margin:.3rem 0}.price{font-weight:700;margin:.2rem 0}
.badges{display:flex;flex-wrap:wrap;gap:.25rem;margin:0}.badge{background:var(--badge-bg);color:var(--badge-fg);border-radius:4px;padding:0 .3rem}.quick{background:var(--quick-bg);color:var(--quick-fg)}
.ok{color:var(--ok)}.out{color:var(--out)}.ship,.carry,.opts{color:var(--mut)}.v{padding-left:1rem;margin:.3rem 0}
.links ul{list-style:none;padding:0;display:flex;flex-wrap:wrap;gap:.4rem}.links li{background:var(--chip);border:1px solid var(--line);border-radius:6px;padding:.3rem .55rem}
.n{color:var(--mut);font-size:.8rem}footer{padding:1rem .8rem;color:var(--mut);font-size:.8rem;border-top:1px solid var(--line)}
table.dd{border-collapse:collapse;width:100%;background:var(--card);color:var(--fg)}table.dd td,table.dd th{border:1px solid var(--line);padding:.35rem;text-align:left;vertical-align:top}
code{color:inherit}
@media (min-width:720px){details.filters summary{display:none}
 #f{flex-direction:row;flex-wrap:wrap;align-items:center}#f label{flex:0 1 auto}#f label.grow{flex:1 1 280px}#f select{width:auto}
 .grid{grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:.8rem}h1{font-size:1.6rem}}
"""

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "all"
    if cmd in ("scrape", "all"):
        scrape()
    if cmd in ("build", "all"):
        build()
