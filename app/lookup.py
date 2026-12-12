"""Price lookup: a card name, set or number in, current prices out. No upload, no model, nothing saved."""
from types import SimpleNamespace

from collection_agent.tools.db import resolve_date
from collection_agent.tools.prices import get_card_price
from collection_agent.tools.search import search_cards

from . import chat

MAX_QUERY = 100        # characters
MAX_RESULTS = 12
CLOSE = 15             # drop matches scoring this far below the best one


def find(conn, url: str, query: str) -> dict:
    day, error = resolve_date(conn, None)
    if error:
        return {"price_date": None, "cards": [], "more": False}
    found = search_cards(chat.catalog(conn, url, str(day)), query, limit=MAX_RESULTS + 1)["results"]
    if found:
        found = [r for r in found if r["score"] >= found[0]["score"] - CLOSE]
    ids = [r["product_id"] for r in found[:MAX_RESULTS]]
    links = dict(conn.execute("select product_id, url from tcgplayer.cards where product_id = any(%s)", (ids,)).fetchall())
    cards = []
    for product_id in ids:
        card = get_card_price(SimpleNamespace(conn=conn), product_id)
        cards.append({"name": card["name"], "number": card["number"], "set": card["set"], "rarity": card["rarity"],
                      "url": links.get(product_id),
                      "printings": [{"printing": p["printing"], "market": p.get("market"), "low": p.get("low")}
                                    for p in card["prices_usd"]]})
    return {"price_date": str(day), "cards": cards, "more": len(found) > MAX_RESULTS}
