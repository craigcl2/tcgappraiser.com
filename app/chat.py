"""Chat about Pokemon cards in general and, once a visitor has uploaded, about their own.

The conversation lives here on the server; the browser sends only the new question, so it can't
invent earlier answers or tool results. It is held in memory and ends when the server restarts.
"""
import logging
import os
import threading
from collections import OrderedDict

from collection_agent import DEFAULT_MODEL, Scope, ToolContext, run_agent
from collection_agent.tools.catalog import Catalog
from collection_agent.tools.db import connect
from collection_agent.tools.glossary import pictures

from . import store

log = logging.getLogger("chat")

MAX_QUESTION = 500            # characters
KEEP_EXCHANGES = 6            # earlier question/answer rounds the model still sees ...
KEEP_CHARS = 16000            # ... as long as they fit the model's context
MAX_CONVERSATIONS = 200
MAX_PICTURES = 6              # example cards under one answer
EXAMPLES = ["What are the 10 most expensive Pokémon cards?", "How many Pokémon cards are there?",
            "How much is a full Jungle set?"]
COLLECTION_EXAMPLES = ["What is my collection worth?", "What are my 5 most expensive cards?",
                       "What would it cost to finish Jungle?"]     # shown on the My collection tab once cards are saved
# Added to the two lists above when past prices are loaded.
HISTORY_EXAMPLE = "Chart the price of Base Set Charizard 4/102 over the last year"
COLLECTION_HISTORY_EXAMPLE = "How has my collection's value changed this year?"
UNAVAILABLE = "The model isn't available right now."

# Spreadsheet contents stay out of the logs unless asked for while debugging.
os.environ.setdefault("AGENT_LOG_CONTENT", "0")


class Conversation:
    def __init__(self):
        self.history: list = []
        self.amounts: set = set()
        self.shown: list[dict] = []      # {role, text, pictures, charts} for redrawing the page
        self.lock = threading.Lock()     # one question at a time


class Conversations:
    def __init__(self):
        self._all: OrderedDict[str, Conversation] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, user_id: str) -> Conversation:
        with self._lock:
            found = self._all.pop(user_id, None) or Conversation()
            self._all[user_id] = found
            while len(self._all) > MAX_CONVERSATIONS:
                self._all.popitem(last=False)
            return found

    def holds(self, user_id: str, talk: Conversation) -> bool:
        """False once the visitor has started over or deleted their data, even in the middle of a question."""
        with self._lock:
            return self._all.get(user_id) is talk

    def clear(self, user_id: str) -> None:
        with self._lock:
            self._all.pop(user_id, None)


conversations = Conversations()
_catalog: tuple[tuple, Catalog] | None = None      # (database, price date) -> card names


def model() -> str:
    return os.environ.get("SITE_CHAT_MODEL") or DEFAULT_MODEL


def trim(history: list) -> list:
    """The system prompt plus the latest whole exchanges."""
    starts = [i for i, m in enumerate(history) if m["role"] == "user"][-KEEP_EXCHANGES:]
    while len(starts) > 1 and sum(len(str(m)) for m in history[starts[0]:]) > KEEP_CHARS:
        starts.pop(0)
    return history[:1] + history[starts[0]:] if starts else history[:1]


def catalog(conn, url: str, price_date: str) -> Catalog:
    """Card names for searching, loaded once per database and price date."""
    global _catalog
    key = (url, price_date)
    if not _catalog or _catalog[0] != key:
        _catalog = (key, Catalog.from_connection(conn))
    return _catalog[1]


def _context(url: str, user_id: str, price_date: str) -> ToolContext:
    conn = connect(url)
    return ToolContext(conn, catalog(conn, url, price_date), Scope.for_user(user_id, history=store.has_history(conn)))


class ModelUnavailable(Exception):
    pass


def ask(url: str, user_id: str, price_date: str, talk: Conversation, question: str) -> tuple[dict, list]:
    """Answer one question; returns the agent's result and example cards for any terms explained. The caller holds talk.lock."""
    ctx = _context(url, user_id, price_date)
    try:
        result = run_agent(ctx, question, model=model(), history=trim(talk.history) if talk.history else None,
                           known_amounts=talk.amounts, charts=True)
    finally:
        ctx.conn.close()
    if result["stopped"] == "model_error":
        log.warning("model call failed: %s", result["answer"][:300])
        raise ModelUnavailable(UNAVAILABLE)
    talk.history, talk.amounts = result["messages"], result["amounts"]
    # Picked here from the terms looked up, so the model can't show the wrong card.
    shown = [p for t in result["terms"] for p in pictures(t)][:MAX_PICTURES] if result["stopped"] == "answered" else []
    # Charts come back only with an answer that passed the checks, and only of numbers the tools returned.
    talk.shown += [{"role": "you", "text": question},
                   {"role": "agent", "text": result["answer"], "pictures": shown, "charts": result.get("charts", [])}]
    return result, shown
