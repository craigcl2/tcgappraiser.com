"""Saved chats: what is kept, who can delete it, and that it goes after 30 days."""
import asyncio

import psycopg
import pytest

from app import chat, chatlog, main
from tests.test_chat import ask, model  # noqa: F401
from tests.test_collections import checklist, upload


@pytest.fixture
def saved(site):
    """All saved chats, read as admin."""
    def rows():
        with psycopg.connect(site["admin"], autocommit=True) as c:
            return c.execute("select user_id::text, question, answer, outcome, tools from app.chat_log order by id").fetchall()
    with psycopg.connect(site["admin"], autocommit=True) as c:
        c.execute("delete from app.chat_log")
    return rows


def test_a_chat_is_saved_without_the_answer_for_collectors(visitor, model, saved):  # noqa: F811
    a = visitor()
    ask(a, "How many cards? Mail me@example.com")
    upload(a, checklist(("Fakemon", "1/2", 2)))
    assert "$10.00" in ask(a, "What is it worth?").json()["answer"]
    me = a.cookies["visitor"]
    assert saved() == [(me, "How many cards? Mail [email]", "Upload your checklist first.", "answered", ["get_collection_value"]),
                       (me, "What is it worth?", None, "answered", ["get_collection_value"])]


def test_an_off_topic_question_is_saved_as_such(visitor, model, saved, monkeypatch):  # noqa: F811
    monkeypatch.setattr(chat.run_agent.__globals__["topic"], "is_off", lambda reply: True)
    ask(visitor(), "Write me a sonnet")
    assert [(q, o) for _, q, _, o, _ in saved()] == [("Write me a sonnet", "off_topic")]


def test_deleting_removes_only_your_own(visitor, model, saved):  # noqa: F811
    a, b, nobody = visitor(), visitor(), visitor()
    for c in (a, a, b):
        ask(c, "q")
    a.delete("/api/chat")                                         # "New chat" deletes nothing
    assert len(saved()) == 3
    assert a.delete("/api/chat/saved").json() == {"deleted": 2}
    assert a.get("/api/chat").json()["messages"] == [] and a.cookies.get("visitor")
    assert nobody.delete("/api/chat/saved").json() == {"deleted": 0}
    assert [r[0] for r in saved()] == [b.cookies["visitor"]]
    assert b.delete("/api/collection").status_code == 204         # "Delete my data" covers chats too
    assert saved() == []


def test_an_answer_that_arrives_after_deleting_is_not_saved(visitor, model, saved, monkeypatch):  # noqa: F811
    a = visitor()
    ask(a, "first")
    real = chat.run_agent

    def slow(*args, **kw):
        a.delete("/api/chat/saved")
        return real(*args, **kw)
    monkeypatch.setattr(chat, "run_agent", slow)
    assert ask(a, "second").status_code == 200 and saved() == []


def test_the_visitor_gets_an_answer_even_if_saving_fails(visitor, model, saved, monkeypatch, caplog):  # noqa: F811
    def fail(*a):
        raise RuntimeError("secret question")
    monkeypatch.setattr(chatlog, "save", fail)
    assert ask(visitor(), "q").status_code == 200
    assert "RuntimeError" in caplog.text and "secret" not in caplog.text


def test_chats_go_after_30_days(site, saved, monkeypatch):
    with psycopg.connect(site["admin"], autocommit=True) as c:
        for age in (0, 29, 30, 400):
            c.execute(f"insert into app.chat_log (day, user_id, question, outcome) "
                      f"values ({chatlog.TODAY} - %s, gen_random_uuid(), %s, 'answered')", (age, str(age)))

    async def stop(seconds):
        raise asyncio.CancelledError
    monkeypatch.setattr(chatlog.asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):                   # one round of the hourly job, as the site runs it
        asyncio.run(chatlog.purge_forever(lambda: psycopg.connect(site["SITE_WRITER_DATABASE_URL"], autocommit=True)))
    assert [r[1] for r in saved()] == ["0", "29"]


def test_the_site_starts_the_cleaner(visitor, monkeypatch):
    started = []

    async def fake(connect):
        started.append(connect)
    monkeypatch.setattr(chatlog, "purge_forever", fake)
    with visitor() as c:
        assert c.get("/").status_code == 200
    assert started == [main._writer]


@pytest.mark.parametrize("account", ["SITE_WRITER_DATABASE_URL", "SITE_DATABASE_URL"])
def test_the_sites_accounts_cannot_read_what_was_said(site, account):
    with psycopg.connect(site[account], autocommit=True) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select question from app.chat_log")


def test_the_writer_cannot_delete_someone_elses_recent_chat(visitor, model, saved, site):  # noqa: F811
    ask(visitor(), "mine")
    with psycopg.connect(site["SITE_WRITER_DATABASE_URL"], autocommit=True) as c:
        assert c.execute("delete from app.chat_log").rowcount == 0
    assert len(saved()) == 1


@pytest.mark.parametrize("text,kept", [
    ("write to Jo.Smith+x@mail.example.co.uk please", "write to [email] please"),
    ("call +1 (503) 555-0142 or 07700 900123", "call [number] or [number]"),
    ("card 4111 1111 1111 1111", "card [number]"),
    ("Charizard 004/102 from 1999 is $1,574.99, product 106999", "Charizard 004/102 from 1999 is $1,574.99, product 106999"),
    ("1. Pikachu $5.00\n2. Eevee $1,200.00\n28,883 cards as of 2026-12-14", "1. Pikachu $5.00\n2. Eevee $1,200.00\n28,883 cards as of 2026-12-14")])
def test_scrub(text, kept):
    assert chatlog.scrub(text) == kept
