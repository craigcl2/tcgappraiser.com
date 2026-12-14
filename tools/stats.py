"""
Usage numbers from the site's own database: per day, how many visitors asked or uploaded, and how much.

    python tools/stats.py [days]        # default 14; reads SITE_ADMIN_DATABASE_URL (or REMOTE_ADMIN_DATABASE_URL
                                        # through the tunnel, with --remote) from .env
Page visits come from Cloudflare Web Analytics; this counts only visitors who used the site's features.
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    days = int(args[0]) if args else 14
    key = "REMOTE_ADMIN_DATABASE_URL" if "--remote" in sys.argv else "SITE_ADMIN_DATABASE_URL"
    url = os.environ.get(key) or dotenv_values(ROOT / ".env").get(key)
    if not url:
        raise SystemExit(f"{key} is not set.")
    if "--remote" in sys.argv:
        url = urlsplit(url)._replace(path="/tcg_site").geturl()
    with psycopg.connect(url) as conn:
        rows = conn.execute("""
            select day, count(*) filter (where who <> 'all' and who not like 'addr:%%'),
                   coalesce(sum(questions) filter (where who <> 'all' and who not like 'addr:%%'), 0),
                   coalesce(sum(uploads) filter (where who <> 'all'), 0),
                   coalesce(sum(tokens_in) filter (where who = 'all'), 0), coalesce(sum(tokens_out) filter (where who = 'all'), 0)
            from app.usage_daily where day > (now() at time zone 'America/Los_Angeles')::date - %s
            group by day order by day desc""", (days,)).fetchall()
        saved = conn.execute("select count(distinct user_id) from app.holdings").fetchone()[0]
    print(f"{'day':<12}{'visitors':>9}{'questions':>10}{'uploads':>8}{'tokens in':>11}{'out':>8}")
    for day, v, q, u, ti, to in rows:
        print(f"{day!s:<12}{v:>9}{q:>10}{u:>8}{ti:>11}{to:>8}")
    print(f"\nVisitors with a saved collection right now: {saved}")


if __name__ == "__main__":
    main()
