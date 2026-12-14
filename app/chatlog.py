"""Saved chats: kept 30 days to find mistakes and improve the site, or until the visitor deletes them.

A row holds the visitor's random number, so that "Delete my chats" can find it, and the date without a time.
No internet address. If the visitor has a saved collection the answer is left out, since it can say what they
own. The 30 days are also written into the database rules (sql/site_writer.sql).
"""
import asyncio
import logging
import re

from .limits import TODAY
from .store import _as_user, has_cards

log = logging.getLogger("chatlog")

KEEP_DAYS = 30
PURGE_EVERY = 3600            # seconds
_EMAIL = re.compile(r"[^\s@<>()]+@[^\s@<>()]+\.[^\s@<>()]+")
_LONG_NUMBER = re.compile(r"\+?\(?\d[\d ().-]{8,}\d")      # phone and payment card numbers, not 004/102 or $1,574.99


def scrub(text: str) -> str:
    """Blank out email addresses and long numbers. It catches most, not all."""
    text = _EMAIL.sub("[email]", text)
    return _LONG_NUMBER.sub(lambda m: "[number]" if sum(c.isdigit() for c in m[0]) >= 10 else m[0], text)


def save(conn, user: str, question: str, result: dict) -> None:
    answer = None if has_cards(conn, user) else scrub(result["answer"])
    with _as_user(conn, user):
        conn.execute(f"insert into app.chat_log (day, user_id, question, answer, outcome, tools) "
                     f"values ({TODAY}, %s, %s, %s, %s, %s)",
                     (user, scrub(question), answer, result["stopped"], result["tools_used"]))


def delete(conn, user: str) -> int:
    """Delete everything this visitor has said. Returns how many were deleted."""
    with _as_user(conn, user):
        return conn.execute("delete from app.chat_log where user_id = %s", (user,)).rowcount


def purge(conn) -> int:
    return conn.execute(f"delete from app.chat_log where day <= {TODAY} - {KEEP_DAYS}").rowcount


async def purge_forever(connect) -> None:
    """Runs inside the site, so old chats go even when nobody visits."""
    def once():
        with connect() as conn:
            return purge(conn)

    while True:
        try:
            gone = await asyncio.to_thread(once)
            if gone:
                log.info("deleted %d old chats", gone)
        except Exception as e:                # the database may be restarting; try again next time
            log.warning("couldn't delete old chats: %s", type(e).__name__)
        await asyncio.sleep(PURGE_EVERY)
