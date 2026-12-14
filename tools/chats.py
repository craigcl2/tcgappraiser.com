"""
Read the saved chats, newest first. They are deleted after 30 days.

    python tools/chats.py               # the local site's; reads SITE_ADMIN_DATABASE_URL from .env
    python tools/chats.py --off-topic   # only questions the topic check declined
    python tools/chats.py --withheld    # only answers that were withheld or failed
    python tools/chats.py --remote      # the server's, through the SSH tunnel (deploy/refresh-remote.ps1 -Task chats)
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent


def plain(text: str) -> str:
    """Visitors type these, so drop control characters that could change what the terminal shows."""
    return "".join(c for c in text if c == "\n" or c.isprintable())


def main() -> None:
    remote = "--remote" in sys.argv
    key = "REMOTE_ADMIN_DATABASE_URL" if remote else "SITE_ADMIN_DATABASE_URL"
    url = os.environ.get(key) or dotenv_values(ROOT / ".env").get(key)
    if not url:
        raise SystemExit(f"{key} is not set.")
    if remote:
        url = urlsplit(url)._replace(path="/tcg_site").geturl()
    where = ("where outcome = 'off_topic'" if "--off-topic" in sys.argv else
             "where outcome not in ('answered', 'off_topic')" if "--withheld" in sys.argv else "")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with psycopg.connect(url) as conn:
        rows = conn.execute(f"select id, day, outcome, tools, question, answer from app.chat_log {where} order by id desc").fetchall()
    for id_, day, outcome, tools, question, answer in rows:
        print(f"#{id_}  {day}  {outcome}  {', '.join(tools) or 'no tools'}\nQ: {plain(question)}\n"
              f"A: {plain(answer) if answer is not None else '(not saved: has a collection)'}\n")
    print(f"{len(rows)} saved")


if __name__ == "__main__":
    main()
