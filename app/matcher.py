"""
Checklist matcher for TCG Appraiser.

Adapted from tcgplayer-prices/src/collection.py (reads a MasterEmerald Pokemon TCG checklist
workbook and matches each card to a TCGplayer product and printing). Differences: it works from a
small price snapshot instead of the TCGplayer API cache, accepts an uploaded file, and never
writes anything to disk.
"""

import csv
import difflib
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MAPPING_FILE = DATA_DIR / "set_mapping.csv"
OVERRIDES_FILE = DATA_DIR / "match_overrides.csv"

SKIP_SHEETS = {"Card Search"}
CONFIDENT = {"manual", "high", "medium"}
PRICE_FIELDS = ("marketPrice", "lowPrice", "midPrice", "highPrice", "directLowPrice")

# ---- TCGplayer set-name lookup (from tcg_set_prices.py) ----

SERIES_PREFIXES = ["", "bw", "xy", "sm"]
SET_CODE = re.compile(r"^\s*(?:ex|bw|xy|sm|swsh|sv|me)\s*\d*\s*[:\-–]\s*", re.I)


def name_key(name):
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", name.lower().replace("&", " and "))
    words = [w for w in words if w != "and"]
    if len(words) > 1 and words[0] == "ex":
        words = words[1:]
    return "".join(words)


def build_index(groups):
    full = {name_key(g["name"]): g for g in groups}
    short = {}
    for g in groups:
        stripped = SET_CODE.sub("", g["name"])
        if stripped != g["name"]:
            short.setdefault(name_key(stripped), g)
    return full, short


def lookup(index, name):
    full, short = index
    key = name_key(name)
    variants = [key, key + "s"] + ([key[:-1]] if key.endswith("s") else [])
    for prefix in SERIES_PREFIXES:
        for v in variants:
            if prefix + v in full:
                return full[prefix + v]
    for v in variants:
        if v in short:
            return short[v]
    return None

# ---- Text helpers -----------------------------------------------------------


def _ascii(text):
    text = str(text).replace("♀", " F").replace("♂", " M").replace("’", "'")
    text = text.replace("☆", " Star").replace("★", " Star").replace("δ", " Delta Species")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _words(text):
    return re.findall(r"[a-z0-9]+", _ascii(text).lower().replace("&", " and "))


def compact(text):
    """'Tapu Lele-GX' and 'Tapu Lele GX' -> 'tapulelegx'."""
    return "".join(w for w in _words(text) if w != "and")


def base_name(product_name):
    """TCGplayer name without '(Full Art)'-style tags or a trailing ' - 4/102' number."""
    name = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(product_name))
    name = re.sub(r"\s+-\s+\S*\d\S*\s*$", " ", name)
    return name.strip()


def tag_words(product_name):
    """Words from a TCGplayer name's tags: 'Charizard (Secret) - 4/102 (Jumbo)' -> {secret, jumbo}."""
    tags = re.findall(r"\(([^)]*)\)|\[([^\]]*)\]", str(product_name))
    words = set()
    for a, b in tags:
        words.update(_words(a or b))
    return {w for w in words if not w.isdigit()}


def norm_number(value):
    """'004/102' -> ('', 4, ''); 'TG05/TG30' -> ('TG', 5, ''); 'SWSH001' -> ('SWSH', 1, '')."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip().upper()
    if not text:
        return None
    text = text.split("/")[0].replace(" ", "").replace("-", "")
    m = re.fullmatch(r"([A-Z]*?)0*(\d+)([A-Z]*)", text)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else ("?", text, "")


STOPWORDS = set("""a an and the of in on for to with from by at or is it its this that
    set sets card cards promo promos pokemon tcg holo holofoil non edition unlimited
    collection box pack packs deck decks series black star exclusive exclusives
    """.split())


# ---- Checklist workbook --------------------------------------------------------


@dataclass
class Card:
    key: str
    tab: str
    row: int
    name: str
    set_name: str
    number: object
    card_type: object
    hp: object
    stage: object
    label: str           # header of column G: 'Rarity', 'Description', …
    detail: str          # value of column G
    variants: list       # [(variant, quantity or None if '-' / not available)]
    context: set = field(default_factory=set)


def _quantity(value):
    """Ownership cell -> int, or None when the variant doesn't exist ('-') / cell is a note."""
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if text == "":
        return 0
    if text in ("-", "–"):
        return None
    if text.lower() in ("x", "✓", "✔", "y", "yes"):
        return 1
    if text.isdigit():
        return int(text)
    return 0  # a note typed into the cell


def read_checklist(path):
    """Read every card-list tab of the checklist workbook (a path or a file object; never written)."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    cards, tab_order, variants_by_tab = [], [], {}
    try:
        version = None
        if "Start" in wb.sheetnames:
            for row in wb["Start"].iter_rows(max_row=10, values_only=True):
                for v in row:
                    m = re.search(r"v(\d+(?:\.\d+)*)", str(v or ""))
                    if m and "Checklist" in str(row):
                        version = m.group(1)
        for sheet in wb.sheetnames:
            if sheet in SKIP_SHEETS:
                continue
            ws = wb[sheet]
            header = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
            if tuple(header[:3]) != ("Name", "Set Name", "Number"):
                continue
            header = list(header)
            end = header.index("Home") if "Home" in header else len(header)
            var_cols = [(i, str(header[i]).strip()) for i in range(7, end)
                        if header[i] not in (None, "")]
            label = str(header[6] or "")
            tab_order.append(sheet)
            variants_by_tab[sheet] = [v for _, v in var_cols]
            seen = Counter()
            for r, row in enumerate(ws.iter_rows(min_row=2, max_col=max(end, 8), values_only=True), 2):
                if not row or row[0] in (None, ""):
                    continue
                name = str(row[0]).strip()
                vals = [(v, _quantity(row[i]) if i < len(row) else 0) for i, v in var_cols]
                has_data = any(row[c] not in (None, "") for c in (1, 2)) or any(
                    row[i] not in (None, "") for i, _ in var_cols if i < len(row))
                if not has_data:
                    continue
                set_name = "" if row[1] is None else str(row[1]).strip()
                number = row[2]
                detail = "" if row[6] is None else str(row[6]).strip()
                ident = f"{sheet}|{name}|{'' if number is None else number}|{detail}"
                seen[ident] += 1
                key = ident if seen[ident] == 1 else f"{ident}#{seen[ident]}"
                cards.append(Card(key, sheet, r, name, set_name, number, row[3], row[4],
                                  row[5], label, detail, vals))
    finally:
        wb.close()
    return cards, tab_order, variants_by_tab, version


# ---- TCGplayer data ------------------------------------------------------------


class TcgData:
    """TCGplayer sets, products and today's prices, indexed for matching."""

    def __init__(self, found_groups, products_by_group, price_rows):
        self.groups = {g["groupId"]: g for g in found_groups}
        self.index = build_index(found_groups)
        self.products = {}                       # productId -> product dict (+ _group)
        self.by_group = defaultdict(list)
        self.prices = {}                         # (productId, printing) -> {field: value}
        self.printings = defaultdict(list)       # productId -> [printing names]
        for gid, products in products_by_group.items():
            for p in products:
                p = dict(p)
                p["_group"] = gid
                p["_base"] = compact(base_name(p["name"]))
                p["_tags"] = tag_words(p["name"])
                p["_num"] = norm_number(p.get("number") or None)
                p["_ctx"] = set(_words(p["name"])) | set(_words(self.groups[gid]["name"]))
                self.products[p["productId"]] = p
                self.by_group[gid].append(p)
        for pr in price_rows:
            pid, printing = pr["productId"], pr.get("subTypeName") or ""
            if pid not in self.products:
                continue
            if (pid, printing) not in self.prices:
                self.printings[pid].append(printing)
            self.prices[(pid, printing)] = {f: pr.get(f) for f in PRICE_FIELDS}
        # number and name-word indexes per group
        self.num_index = defaultdict(list)
        self.word_index = defaultdict(list)
        for gid, products in self.by_group.items():
            for p in products:
                if p["_num"]:
                    self.num_index[(gid, p["_num"][1])].append(p)
                for w in set(_words(base_name(p["name"]))) - STOPWORDS:
                    self.word_index[(gid, w)].append(p)

    def group_by_name(self, name):
        for g in self.groups.values():
            if g["name"] == name:
                return g
        g = lookup(self.index, name)
        return self.groups.get(g["groupId"]) if g else None


# ---- Set mapping and overrides -------------------------------------------------


def load_mapping(tcg, tab_order):
    """set_mapping.csv -> {tab: (group ids, fallback_allowed)}; warns about unknown names."""
    mapping = {}
    if MAPPING_FILE.exists():
        with MAPPING_FILE.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                tab = (row.get("checklist_tab") or "").strip()
                if not tab:
                    continue
                gids = []
                for name in (row.get("tcgplayer_sets") or "").split(";"):
                    name = name.strip()
                    if not name:
                        continue
                    g = tcg.group_by_name(name)
                    if g:
                        gids.append(g["groupId"])
                    else:
                        print(f'  Note: set_mapping.csv – TCGplayer set "{name}" (tab "{tab}") '
                              f"wasn't downloaded; check GENERATIONS / INCLUDE_ALL_SETS")
                fallback = (row.get("fallback_to_card_set") or "yes").strip().lower() != "no"
                mapping[tab] = (gids, fallback)
    else:
        print(f"  Note: {MAPPING_FILE.name} not found – matching tabs to TCGplayer sets by name")
    for tab in tab_order:
        if tab not in mapping:
            g = tcg.group_by_name(tab)
            mapping[tab] = ([g["groupId"]] if g else [], True)
            if not g:
                print(f'  Note: checklist tab "{tab}" has no TCGplayer set – add it to {MAPPING_FILE.name}')
    return mapping


def load_overrides():
    if not OVERRIDES_FILE.exists():
        return {}
    overrides = {}
    with OVERRIDES_FILE.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = ((row.get("checklist_tab") or "").strip(), (row.get("name") or "").strip(),
                   (row.get("number") or "").strip(), (row.get("variant") or "").strip())
            if key[0] and key[1]:
                overrides[key] = ((row.get("tcgplayer_product_id") or "").strip(),
                                  (row.get("tcgplayer_printing") or "").strip())
    return overrides


# ---- Matching --------------------------------------------------------------------


@dataclass
class Match:
    card: Card
    variant: str
    quantity: int
    product: dict = None
    printing: str = None
    confidence: str = "unmatched"     # manual / high / medium / low / approximate / unmatched
    method: str = ""
    score: float = 0.0
    note: str = ""

    @property
    def price(self):
        if self.product is None or self.printing is None:
            return {}
        return self.tcg_prices.get((self.product["productId"], self.printing), {})


PATTERN_WORDS = {"Poké Ball": "pokeball", "Master Ball": "masterball"}


def _card_context(card, mapping_groups, tcg):
    words = set(_words(card.tab)) | set(_words(card.set_name)) | set(_words(card.detail))
    words |= tag_words(card.name)   # '[High Plains]', '(Staff)' in the card's own name
    words |= set(_words(card.stage or "")) | set(_words(card.card_type or ""))
    return {w for w in words if w not in STOPWORDS}


def _score(card, cname, cnum, ctx, p):
    sim = difflib.SequenceMatcher(None, cname, p["_base"]).ratio() if cname and p["_base"] else 0
    if cname and p["_base"] and (cname in p["_base"] or p["_base"] in cname):
        sim = max(sim, 0.9 if min(len(cname), len(p["_base"])) >= 4 else sim)
    if cname == p["_base"]:
        sim = 1.0
    pnum = p["_num"]
    if cnum is None or pnum is None:
        num = 0
    elif cnum == pnum:
        num = 2
    elif cnum[1:] == pnum[1:]:
        num = 1           # same number, different prefix (e.g. 'SVP 001' vs '001')
    elif cnum[1] == pnum[1] and (not cnum[2] or not pnum[2]):
        num = 1           # '50a' vs '50' 
    else:
        num = -1
    score = 50 * sim + {2: 40, 1: 20, 0: 0, -1: -40}[num]
    tags = p["_tags"] - {"holo", "holofoil"}
    if tags:
        overlap = len(tags & ctx) / len(tags)
        score += 20 * overlap - 12 * (1 - overlap)
    extra = (p["_ctx"] - set(_words(base_name(p["name"])))) - STOPWORDS
    if extra and ctx:
        score += min(15, 5 * len(extra & ctx))
    return score, sim, num


def _candidates(tcg, gids, cname, cnum, cwords):
    seen, out = set(), []
    for gid in gids:
        pools = []
        if cnum is not None:
            pools.append(tcg.num_index.get((gid, cnum[1]), []))
        # products sharing one of the card's two rarest name words
        lists = sorted((tcg.word_index.get((gid, w), []) for w in cwords), key=len)
        pools.extend(l for l in lists[:2] if l)
        for pool in pools:
            for p in pool:
                if p["productId"] not in seen:
                    seen.add(p["productId"])
                    out.append(p)
    return out


def _pattern_of(product):
    """'Eevee (Poke Ball Pattern)' -> 'pokeball'; plain cards (incl. the Poké Ball trainer) -> None."""
    m = re.search(r"(poke|master)\s*ball\s*(pattern|reverse|holo)", _ascii(product["name"]).lower())
    return (m.group(1) + "ball") if m else None


def _allowed(p, variant, tcg, shadowless_gids):
    pattern = _pattern_of(p)
    wanted = PATTERN_WORDS.get(variant)
    if wanted or pattern:
        return pattern == wanted
    if shadowless_gids:
        in_shadowless = p["_group"] in shadowless_gids
        if variant in ("Shadowless", "1st Edition"):
            return in_shadowless
        return not in_shadowless
    return True


PRINTING_PREFS = {
    "1st Edition": ["1st Edition Holofoil", "1st Edition", "1st Edition Normal"],
    "Shadowless": ["Unlimited Holofoil", "Unlimited", "Holofoil", "Normal"],
    "Unlimited": ["Holofoil", "Normal", "Unlimited Holofoil", "Unlimited"],
    "Rev Holo": ["Reverse Holofoil"],
    "Poké Ball": ["Reverse Holofoil", "Holofoil", "Normal"],
    "Master Ball": ["Reverse Holofoil", "Holofoil", "Normal"],
    "Holo Variant": ["Holofoil", "Reverse Holofoil"],
    "Additional": [],
}


def _pick_printing(card, variant, available):
    """Choose the TCGplayer printing for a checklist variant column. Returns (printing, note)."""
    if not available:
        return None, "no TCGplayer price for this card"
    if len(available) == 1 and variant not in ("1st Edition", "Rev Holo", "Shadowless"):
        return available[0], ""
    text = f"{card.detail} {card.name}".lower()
    if variant in ("Have", "Unlimited") or variant not in PRINTING_PREFS:
        if "reverse" in text and "Reverse Holofoil" in available:
            return "Reverse Holofoil", ""
        if re.search(r"non[- ]?holo", text):
            for p in ("Normal", "Unlimited", "1st Edition"):
                if p in available:
                    return p, ""
        prefs = ["Holofoil", "Normal", "Unlimited Holofoil", "Unlimited",
                 "1st Edition Holofoil", "1st Edition", "Reverse Holofoil"]
        if variant == "Unlimited":
            avail = [a for a in available if "1st edition" not in a.lower() and "reverse" not in a.lower()]
            holo_card = re.search(r"holo|rare|ex|gx|v\b|vmax|vstar|full art|secret|illustration",
                                  f"{card.detail}".lower())
            if "Holofoil" in avail and "Normal" in avail:
                return ("Holofoil" if holo_card else "Normal"), "both normal and holofoil exist – chosen by rarity"
            prefs = ["Holofoil", "Normal", "Unlimited Holofoil", "Unlimited"]
            available = avail or available
        for p in prefs:
            if p in available:
                note = "" if len(available) == 1 else f"several printings ({', '.join(available)})"
                return p, note
        return available[0], f"several printings ({', '.join(available)})"
    for p in PRINTING_PREFS[variant]:
        if p in available:
            return p, ""
    if variant == "1st Edition":
        for a in available:
            if "1st edition" in a.lower():
                return a, ""
    return None, f"TCGplayer has no {variant} printing ({', '.join(available)})"


def match_cards(cards, tcg, mapping, overrides):
    matches = []
    set_name_groups = {}
    for card in cards:
        gids, fallback = mapping.get(card.tab, ([], True))
        shadowless = {g for g in gids if "shadowless" in tcg.groups[g]["name"].lower()}
        cname = compact(base_name(card.name))
        cnum = norm_number(card.number)
        cwords = set(_words(base_name(card.name))) - STOPWORDS
        ctx = _card_context(card, gids, tcg)
        # the card's own set (Set Name column), for cards the mapped sets don't have
        fb_gids = []
        if fallback and card.set_name:
            if card.set_name not in set_name_groups:
                own = mapping.get(card.set_name, ([], True))[0][:1]
                if not own:
                    g = tcg.group_by_name(card.set_name)
                    own = [g["groupId"]] if g else []
                set_name_groups[card.set_name] = own
            fb_gids = [g for g in set_name_groups[card.set_name] if g not in gids]

        pool = _candidates(tcg, gids, cname, cnum, cwords)
        fb_pool = None
        for variant, qty in card.variants:
            if qty is None:
                continue  # variant doesn't exist for this card
            m = Match(card, variant, qty)
            m.tcg_prices = tcg.prices
            okey = (card.tab, card.name, "" if card.number is None else str(card.number), variant)
            okey_any = okey[:3] + ("",)
            ov = overrides.get(okey) or overrides.get(okey_any)
            if ov:
                pid, printing = ov
                if pid.lower() in ("none", "skip", "0"):
                    m.method, m.note = "override", "marked as not on TCGplayer"
                    matches.append(m)
                    continue
                p = tcg.products.get(int(pid)) if pid.isdigit() else None
                if p:
                    m.product, m.confidence, m.method = p, "manual", "override"
                    avail = tcg.printings.get(p["productId"], [])
                    if printing:
                        m.printing = printing if printing in avail else None
                        if m.printing is None:
                            m.note = f'printing "{printing}" has no price ({", ".join(avail)})'
                    else:
                        m.printing, m.note = _pick_printing(card, variant, avail)
                    matches.append(m)
                    continue
                m.note = f"override product {pid} not found in downloaded TCGplayer data"

            best = _best(card, variant, cname, cnum, ctx, pool, tcg, shadowless)
            approximate = False
            if best is None and fb_gids:
                if fb_pool is None:
                    fb_pool = _candidates(tcg, fb_gids, cname, cnum, cwords)
                best = _best(card, variant, cname, cnum, ctx, fb_pool, tcg, set())
                approximate = best is not None
            if best is None:
                m.method = "no candidates" if not gids and not fb_gids else "no match"
                matches.append(m)
                continue
            p, score, sim, num, margin = best
            m.product, m.score = p, round(score, 1)
            if approximate:
                m.confidence, m.method = "approximate", "card's own set"
                m.note = "matched to the regular card from its set – price is only a guide"
            elif num == 2 and sim >= 0.85 and margin >= 8:
                m.confidence, m.method = "high", "number + name"
            elif (num >= 1 and sim >= 0.7) or (num == 0 and sim >= 0.95 and margin >= 8):
                m.confidence, m.method = "medium", "number + name" if num else "name"
            else:
                m.confidence, m.method = "low", "best guess"
            m.printing, note = _pick_printing(card, variant, tcg.printings.get(p["productId"], []))
            m.note = "; ".join(x for x in (m.note, note) if x)
            matches.append(m)
    return matches


def _best(card, variant, cname, cnum, ctx, pool, tcg, shadowless):
    scored = []
    for p in pool:
        if not _allowed(p, variant, tcg, shadowless):
            continue
        score, sim, num = _score(card, cname, cnum, ctx, p)
        scored.append((score, sim, num, p))
    if not scored:
        return None
    scored.sort(key=lambda s: -s[0])
    score, sim, num, p = scored[0]
    if score < 45 or sim < 0.5:
        return None
    margin = score - scored[1][0] if len(scored) > 1 else 99
    return p, score, sim, num, margin



def _value(m, field_="marketPrice"):
    price = m.price.get(field_)
    return round(price * m.quantity, 2) if price is not None and m.quantity else 0.0
