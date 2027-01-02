"""One user's saved cards: write them, summarise them, delete them.

Every statement filters on the user id, and runs with app.user_id set so that Postgres row-level
security refuses anything else. The id comes from the server's session, never from the upload.
"""
from collections import Counter
from contextlib import contextmanager

from .matcher import CONFIDENT

TOP_N = 10
HISTORY_DAYS = 30             # past prices are offered once the loaded days span this many


@contextmanager
def _as_user(conn, user_id: str):
    with conn.transaction():
        conn.execute("select set_config('app.user_id', %s, true)", (user_id,))
        yield


def owned_rows(matches, printing_ids: dict) -> list[tuple]:
    """(card_key, variant, quantity, product_id, printing_id, confidence) for the cards marked as owned."""
    rows = {}
    for m in matches:
        if not m.quantity:
            continue
        key = (m.card.key, m.variant)
        before = rows[key][2] if key in rows else 0
        rows[key] = (*key, before + m.quantity, m.product["productId"] if m.product else None,
                     printing_ids.get(m.printing) if m.printing else None, m.confidence)
    return list(rows.values())


def _delete(conn, user_id):
    conn.execute("delete from app.holdings where user_id = %s", (user_id,))
    conn.execute("delete from app.card_matches where user_id = %s", (user_id,))


def save(conn, user_id: str, rows: list[tuple]) -> None:
    """Replace the user's cards with `rows`. All or nothing."""
    with _as_user(conn, user_id):
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (user_id,))   # two uploads at once
        _delete(conn, user_id)
        with conn.cursor() as cur:       # COPY isn't allowed on tables with row-level security
            cur.executemany("insert into app.holdings (user_id, card_key, variant, quantity) values (%s,%s,%s,%s)",
                            [(user_id, k, v, q) for k, v, q, *_ in rows])
            cur.executemany("insert into app.card_matches (user_id, card_key, variant, product_id, printing_id, "
                            "confidence) values (%s,%s,%s,%s,%s,%s)",
                            [(user_id, k, v, pid, pr, c) for k, v, _, pid, pr, c in rows])


def delete(conn, user_id: str) -> None:
    with _as_user(conn, user_id):
        _delete(conn, user_id)


def price_date(conn) -> str | None:
    """The newest price date, or None before the first price copy."""
    day = conn.execute("select max(price_date) from tcgplayer.import_runs where status = 'succeeded'").fetchone()[0]
    return str(day) if day else None


def has_history(conn) -> bool:
    """Whether past prices are loaded. A few days don't count: they pile up daily even without the history copy."""
    return conn.execute("select coalesce(max(price_date) - min(price_date), 0) >= %s from tcgplayer.import_runs "
                        "where status = 'succeeded'", (HISTORY_DAYS,)).fetchone()[0]


def has_cards(conn, user_id: str) -> bool:
    with _as_user(conn, user_id):
        return conn.execute("select exists (select 1 from app.holdings where user_id = %s)", (user_id,)).fetchone()[0]


def summary(conn, user_id: str) -> dict | None:
    """What the results page shows, from the saved cards and the newest prices. None if nothing is saved."""
    with _as_user(conn, user_id):
        day = conn.execute("select max(price_date) from tcgplayer.import_runs where status = 'succeeded'").fetchone()[0]
        rows = conn.execute(
            "select h.variant, h.quantity, m.confidence, c.name, c.number, c.url, s.name, s.generation, "
            "pr.name, p.market_price "
            "from app.holdings h join app.card_matches m using (user_id, card_key, variant) "
            "left join tcgplayer.cards c on c.product_id = m.product_id "
            "left join tcgplayer.sets s on s.set_id = c.set_id "
            "left join tcgplayer.printings pr on pr.printing_id = m.printing_id "
            "left join tcgplayer.prices p on p.product_id = m.product_id and p.printing_id = m.printing_id "
            "     and p.price_date = %s "
            "where h.user_id = %s order by h.card_key, h.variant", (day, user_id)).fetchall()
    if not rows:
        return None

    cards_by_gen, value_by_gen, priced = Counter(), Counter(), []
    needs_review = 0
    for variant, qty, confidence, name, number, url, set_name, gen, printing, price in rows:
        cards_by_gen[gen] += qty
        if confidence not in CONFIDENT:
            needs_review += qty
        elif price is not None:
            value = round(float(price) * qty, 2)
            value_by_gen[gen] += value
            priced.append({"name": name, "set": set_name, "number": number, "variant": variant, "printing": printing,
                           "quantity": qty, "price": float(price), "value": value, "url": url})

    def label(g):
        if g is None:
            return "Not matched"
        return f"Gen {g}" + {0: " (misc cards)", 10: " (Mega Evolution)"}.get(g, "")

    return {
        "price_date": str(day),
        "total_value": round(sum(value_by_gen.values()), 2),
        "cards_owned": sum(cards_by_gen.values()),
        "cards_priced": sum(c["quantity"] for c in priced),
        "needs_review": needs_review,
        "top_cards": sorted(priced, key=lambda c: -c["value"])[:TOP_N],
        "by_generation": [{"generation": g, "label": label(g), "cards": cards_by_gen[g],
                           "value": round(value_by_gen[g], 2)}
                          for g in sorted(cards_by_gen, key=lambda g: (g is None, g == 0, g or 0))],
    }
