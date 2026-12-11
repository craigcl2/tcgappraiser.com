"""Daily limits, so that a visitor who slams the site can't run up the bill.

Chat has a spending budget for everyone (default $1 a day), worked out from the tokens the hosted model
reports, and a question limit per visitor. Uploads have a limit for everyone and per visitor. The day
runs on Pacific time. Counts live in the database, so restarting the server doesn't reset them.
Local models cost nothing, so the chat limits apply only to hosted ones.
"""
import os

from collection_agent import bedrock

ZONE = "America/Los_Angeles"
TODAY = f"(now() at time zone '{ZONE}')::date"


class LimitReached(Exception):
    pass


def _number(name: str, default: float) -> float:
    return float(os.environ.get(name) or default)


def settings() -> dict:
    return {"budget": _number("SITE_DAILY_BUDGET_USD", 1.0),
            # Qwen3 32B on Bedrock, per million tokens. From third-party listings, not checked against AWS.
            "price_in": _number("SITE_PRICE_IN_PER_M", 0.15), "price_out": _number("SITE_PRICE_OUT_PER_M", 0.60),
            "visitor_questions": int(_number("SITE_VISITOR_QUESTIONS", 30)),
            "visitor_uploads": int(_number("SITE_VISITOR_UPLOADS", 10)),
            "daily_uploads": int(_number("SITE_DAILY_UPLOADS", 500)),
            "visitor_feedback": int(_number("SITE_VISITOR_FEEDBACK", 5)),
            "daily_feedback": int(_number("SITE_DAILY_FEEDBACK", 100))}


def applies_to_chat(model: str) -> bool:
    return bedrock.handles(model)


def _bump(conn, who: str, column: str, ceiling: int) -> bool:
    """Add one to today's count for `who`, unless it is already at the ceiling."""
    row = conn.execute(
        f"insert into app.usage_daily (day, who, {column}) values ({TODAY}, %s, 1) "
        f"on conflict (day, who) do update set {column} = app.usage_daily.{column} + 1 "
        f"where app.usage_daily.{column} < %s returning {column}", (who, ceiling)).fetchone()
    return row is not None


def take_upload(conn, visitor: str | None) -> None:
    s = settings()
    with conn.transaction():
        ok = _bump(conn, "all", "uploads", s["daily_uploads"])
        if ok and visitor:
            ok = _bump(conn, visitor, "uploads", s["visitor_uploads"])
        if not ok:
            raise LimitReached("There have been too many uploads today. Please try again tomorrow.")


def take_feedback(conn, visitor: str | None) -> None:
    s = settings()
    with conn.transaction():
        ok = _bump(conn, "all", "feedback", s["daily_feedback"])
        if ok and visitor:
            ok = _bump(conn, visitor, "feedback", s["visitor_feedback"])
        if not ok:
            raise LimitReached("Too many messages have been sent today. Please try again tomorrow.")


def spent(conn) -> float:
    s = settings()
    row = conn.execute(f"select tokens_in, tokens_out from app.usage_daily where day = {TODAY} and who = 'all'").fetchone()
    return (row[0] * s["price_in"] + row[1] * s["price_out"]) / 1e6 if row else 0.0


def resting(conn) -> bool:
    return spent(conn) >= settings()["budget"]


def questions_left(conn, visitor: str) -> int:
    row = conn.execute(f"select questions from app.usage_daily where day = {TODAY} and who = %s", (visitor,)).fetchone()
    return max(0, settings()["visitor_questions"] - (row[0] if row else 0))


def take_question(conn, visitor: str) -> None:
    s = settings()
    if resting(conn):
        raise LimitReached("Chat has reached its daily limit for everyone and is resting until tomorrow. "
                           "Your cards and totals still work.")
    if not _bump(conn, visitor, "questions", s["visitor_questions"]):
        raise LimitReached(f"You've used your {s['visitor_questions']} questions for today. Please try again tomorrow.")


def give_back_question(conn, visitor: str) -> None:
    conn.execute(f"update app.usage_daily set questions = greatest(questions - 1, 0) "
                 f"where day = {TODAY} and who = %s", (visitor,))


def record_tokens(conn, visitor: str, tokens_in: int, tokens_out: int) -> None:
    for who in ("all", visitor):
        conn.execute(f"insert into app.usage_daily (day, who, tokens_in, tokens_out) values ({TODAY}, %s, %s, %s) "
                     "on conflict (day, who) do update set tokens_in = app.usage_daily.tokens_in + excluded.tokens_in, "
                     "tokens_out = app.usage_daily.tokens_out + excluded.tokens_out", (who, tokens_in, tokens_out))
