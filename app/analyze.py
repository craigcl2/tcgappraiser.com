"""Turn an uploaded checklist into the numbers the results page shows."""

import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import matcher as mt

SNAPSHOT = mt.DATA_DIR / "snapshot.json.gz"
TOP_N = 10


class Prices:
    """The price snapshot, loaded once and shared by every request."""

    def __init__(self, path=SNAPSHOT):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            snap = json.load(f)
        self.price_date = snap["price_date"]
        groups = snap["groups"]
        by_group = defaultdict(list)
        for p in snap["products"]:
            by_group[p["groupId"]].append(p)
        rows = [{"productId": r[0], "subTypeName": r[1],
                 **dict(zip(mt.PRICE_FIELDS, r[2:]))} for r in snap["prices"]]
        self.tcg = mt.TcgData(groups, by_group, rows)
        self.overrides = mt.load_overrides()


def analyze(prices, file):
    """Match a checklist workbook (path or file object) and summarise it."""
    cards, tab_order, _variants, _version = mt.read_checklist(file)
    if not cards:
        raise ValueError("No card tabs found – is this a MasterEmerald Pokémon TCG checklist?")
    tcg = prices.tcg
    mapping = mt.load_mapping(tcg, tab_order)
    matches = mt.match_cards(cards, tcg, mapping, prices.overrides)

    def generation(tab):
        gids = mapping.get(tab, ([], True))[0]
        return tcg.groups[gids[0]]["generation"] if gids else 0

    owned = [m for m in matches if m.quantity]
    cards_by_gen, value_by_gen = Counter(), Counter()
    for m in owned:
        gen = generation(m.card.tab)
        cards_by_gen[gen] += m.quantity
        if m.confidence in mt.CONFIDENT:
            value_by_gen[gen] += mt._value(m)

    priced = [m for m in owned if m.confidence in mt.CONFIDENT and m.price.get("marketPrice")]
    priced.sort(key=lambda m: -mt._value(m))
    top = [{
        "name": m.card.name,
        "set": tcg.groups[m.product["_group"]]["name"],
        "number": m.product.get("number"),
        "variant": m.variant,
        "printing": m.printing,
        "quantity": m.quantity,
        "price": m.price["marketPrice"],
        "value": mt._value(m),
        "url": m.product.get("url"),
    } for m in priced[:TOP_N]]

    gens = sorted(set(cards_by_gen) | set(value_by_gen), key=lambda g: (g == 0, g))
    conf = Counter(m.confidence for m in owned)
    return {
        "price_date": prices.price_date,
        "total_value": round(sum(value_by_gen.values()), 2),
        "cards_owned": sum(m.quantity for m in owned),
        "cards_priced": sum(m.quantity for m in priced),
        "needs_review": sum(m.quantity for m in owned if m.confidence not in mt.CONFIDENT),
        "match_confidence": dict(conf),
        "top_cards": top,
        "by_generation": [{
            "generation": g,
            "label": f"Gen {g}" if g else "Mixed / other",
            "cards": cards_by_gen[g],
            "value": round(value_by_gen[g], 2),
        } for g in gens],
    }
