"""Build the sample checklist people can try the site with.

    python tools/make_sample.py [--cards 12000] [--seed 7]

The cards come from the public catalog in the site database, not from anyone's collection. A card
is more likely to be picked the cheaper it is, so the total looks like a real collection and not
one that happens to own half of every chase card. The same seed gives the same file.
"""
import argparse
import random
import re
import sys
from pathlib import Path

import openpyxl
import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import matcher as mt  # noqa: E402
from app.analyze import Prices  # noqa: E402

OUT = ROOT / "web" / "sample" / "sample-checklist.xlsx"
HEADER = ["Name", "Set Name", "Number", "Type", "HP", "Stage", "Rarity", "Have"]
SKIP_RARITY = {"Code Card"}                       # online-game codes, not cards
SKIP_SETS = {"Miscellaneous Cards & Products"}    # a catch-all, not a set
HIGHLIGHTS = 120                                  # valuable cards added on purpose
FIFTH = 5                                         # every fifth card is owned twice


def tab_name(set_name: str) -> str | None:
    """An Excel tab name that still finds its set: punctuation doesn't matter to the matcher."""
    name = re.sub(r"[:\\/?*\[\]]", "-", set_name).strip()
    return name if len(name) <= 31 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cards", type=int, default=12000)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()

    with psycopg.connect(dotenv_values(ROOT / ".env")["SITE_DATABASE_URL"]) as conn:
        tcg, _ = Prices().get(conn)
        rows = conn.execute(
            "select c.product_id, c.name, c.number, c.rarity, s.name, s.sort_order, "
            "min(p.market_price) filter (where p.market_price > 0) "
            "from tcgplayer.cards c join tcgplayer.sets s using (set_id) "
            "join tcgplayer.prices p using (product_id) "
            "where c.number is not null and coalesce(c.rarity, '') <> all(%s) "
            "group by 1, 2, 3, 4, 5, 6 having min(p.market_price) filter (where p.market_price > 0) is not null",
            (list(SKIP_RARITY),)).fetchall()

    pool = [r for r in rows if tab_name(r[4]) and r[4] not in SKIP_SETS]
    rng = random.Random(a.seed)
    # Weighted sampling without replacement: cheap cards are much more likely than expensive ones.
    keyed = sorted(pool, key=lambda r: -(rng.random() ** (1 + float(r[6])) ** 2))
    picked = keyed[:a.cards - HIGHLIGHTS]
    chosen = {r[0] for r in picked}
    # A few valuable cards, so the top of the list isn't all small change.
    pricey = [r for r in pool if 40 <= float(r[6]) <= 800 and r[0] not in chosen]
    picked += rng.sample(pricey, HIGHLIGHTS)

    by_set = {}
    for r in sorted(picked, key=lambda r: (r[5], r[4], str(r[2]))):
        by_set.setdefault(r[4], []).append(r)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for set_name, cards in by_set.items():
        ws = wb.create_sheet(tab_name(set_name))
        ws.append(HEADER)
        for i, (_, name, number, rarity, _s, _o, _p) in enumerate(cards, 1):
            ws.append([mt.base_name(name) or name, set_name, number, "", "", "", rarity or "",
                       2 if i % FIFTH == 0 else 1])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    wb.save(OUT)

    matches = mt.match_cards(*_read(tcg))
    owned = [m for m in matches if m.quantity]
    sure = [m for m in owned if m.confidence in mt.CONFIDENT]
    value = sum(m.quantity * (m.price.get("marketPrice") or 0) for m in sure)
    print(f"{OUT.relative_to(ROOT)}: {len(picked)} cards in {len(by_set)} sets, {OUT.stat().st_size // 1024} KB")
    print(f"matched with confidence: {len(sure)} of {len(owned)}; value ${value:,.0f}")


def _read(tcg):
    cards, tab_order, _v, _ver = mt.read_checklist(OUT)
    return cards, tcg, mt.load_mapping(tcg, tab_order), mt.load_overrides()


if __name__ == "__main__":
    main()
