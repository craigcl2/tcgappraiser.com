"""
Build the price snapshot the website reads: data/snapshot.json.gz

Reads the TCGplayer card lists cached by the tcgplayer-prices project plus its newest prices CSV
(nothing is downloaded, and no API keys are used or written). Run:

    python tools/build_snapshot.py [path-to-tcgplayer-prices]
"""

import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICES_PROJECT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "tcgplayer-prices"
OUT = ROOT / "data" / "snapshot.json.gz"

sys.path.insert(0, str(PRICES_PROJECT / "src"))
import collection  # noqa: E402  (tcgplayer-prices/src/collection.py)
import tcg_set_prices as tsp  # noqa: E402


def main():
    groups, products, price_rows, price_date = collection.load_cached_tcg()
    snap = {
        "price_date": price_date.isoformat() if price_date else None,
        "groups": [{"groupId": g["groupId"], "name": g["name"], "generation": g["generation"]}
                   for g in groups],
        "products": [],
        "prices": [],
    }
    for gid, plist in products.items():
        for p in plist:
            snap["products"].append({
                "productId": p["productId"], "groupId": gid, "name": p["name"],
                "number": tsp.extended(p, "Number") or None, "url": p.get("url"),
            })
    for r in price_rows:
        snap["prices"].append([r["productId"], r.get("subTypeName") or ""] +
                              [r.get(f) for f in collection.PRICE_FIELDS])
    with gzip.open(OUT, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump(snap, f, separators=(",", ":"))
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB): {len(snap['groups'])} sets, "
          f"{len(snap['products'])} products, {len(snap['prices'])} prices, as of {snap['price_date']}")


if __name__ == "__main__":
    main()
