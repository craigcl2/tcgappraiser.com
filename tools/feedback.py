"""
Read the messages sent through the contact page.

    python tools/feedback.py            # newest first; reads SITE_ADMIN_DATABASE_URL from .env
    python tools/feedback.py --remote   # the server's, through the SSH tunnel (REMOTE_ADMIN_DATABASE_URL)
    python tools/feedback.py --delete 12   # delete message 12 once dealt with
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    remote = "--remote" in sys.argv
    key = "REMOTE_ADMIN_DATABASE_URL" if remote else "SITE_ADMIN_DATABASE_URL"
    url = os.environ.get(key) or dotenv_values(ROOT / ".env").get(key)
    if not url:
        raise SystemExit(f"{key} is not set.")
    if remote:
        url = urlsplit(url)._replace(path="/tcg_site").geturl()
    with psycopg.connect(url, autocommit=True) as conn:
        if "--delete" in sys.argv:
            conn.execute("delete from app.feedback where id = %s", (int(sys.argv[sys.argv.index("--delete") + 1]),))
            print("Deleted.")
            return
        rows = conn.execute("select id, sent_at, message, reply_to from app.feedback order by id desc").fetchall()
        for id_, sent, message, reply in rows:
            print(f"#{id_}  {sent:%Y-%m-%d %H:%M}  reply to: {reply or '(none)'}\n{message}\n")
        print(f"{len(rows)} messages")


if __name__ == "__main__":
    main()
