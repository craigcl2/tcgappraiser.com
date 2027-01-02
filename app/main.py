"""TCG Appraiser web app: the page, chat, and saving, showing and deleting a visitor's cards."""
import asyncio
import io
import logging
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import chat, chatlog, glossary, limits, store
from .analyze import Prices, check_workbook, match

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
MAX_UPLOAD = 15 * 1024 * 1024        # the checklist is about 4 MB
COOKIE = "visitor"                   # a stand-in until there is sign-in
COOKIE_DAYS = 30

log = logging.getLogger("site")


@asynccontextmanager
async def _lifespan(_app):
    cleaner = asyncio.create_task(chatlog.purge_forever(_writer))
    yield
    cleaner.cancel()


app = FastAPI(title="TCG Appraiser (beta)", docs_url=None, redoc_url=None, openapi_url=None, lifespan=_lifespan)
prices = Prices()


def _url(setting: str) -> str:
    url = os.environ.get(setting) or dotenv_values(ROOT / ".env").get(setting)
    if not url:
        raise HTTPException(503, "The site database isn't set up.")
    return url


def _connect(setting: str) -> psycopg.Connection:
    url = _url(setting)
    try:
        return psycopg.connect(url, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError:
        raise HTTPException(503, "The site database isn't running.")


def _reader():
    return _connect("SITE_DATABASE_URL")


def _writer():
    return _connect("SITE_WRITER_DATABASE_URL")


def _limited(action, *args):
    """Run a limits function on the writer connection; turn a reached limit into a 429."""
    try:
        with _writer() as conn:
            return action(conn, *args)
    except limits.LimitReached as e:
        raise HTTPException(429, str(e))


def _visitor(request: Request) -> str | None:
    try:
        return str(uuid.UUID(request.cookies.get(COOKIE, "")))
    except ValueError:
        return None


def _remember(request: Request, response: Response, user: str) -> None:
    response.set_cookie(COOKIE, user, max_age=COOKIE_DAYS * 86400, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")


@app.post("/api/appraise")
def appraise(request: Request, response: Response, file: UploadFile = File(...)):
    user = _visitor(request) or str(uuid.uuid4())
    _limited(limits.take_upload, user)
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That file is too large (limit 15 MB).")
    with _reader() as conn:
        tcg, printing_ids = prices.get(conn)
    try:
        check_workbook(data)
        rows = store.owned_rows(match(tcg, io.BytesIO(data)), printing_ids)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        raise HTTPException(422, "Couldn't read that workbook. Is it a MasterEmerald Pokémon TCG checklist?")
    if not rows:
        raise HTTPException(422, "No cards are marked as owned in that checklist, so nothing was saved.")

    with _writer() as conn:
        store.save(conn, user, rows)
    chat.conversations.clear(user)          # earlier answers were about the old cards
    _remember(request, response, user)
    with _reader() as conn:
        return store.summary(conn, user)


@app.get("/api/collection")
def collection(request: Request):
    user = _visitor(request)
    if user:
        with _reader() as conn:
            found = store.summary(conn, user)
        if found:
            return found
    return {"empty": True}


@app.delete("/api/collection", status_code=204)
def delete_collection(request: Request):
    response = Response(status_code=204)
    user = _visitor(request)
    if user:
        with _writer() as conn:
            chat.conversations.clear(user)      # first, so an answer still on its way isn't saved
            store.delete(conn, user)
            chatlog.delete(conn, user)
    response.delete_cookie(COOKIE)
    return response


class Feedback(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    reply_to: str = Field(default="", max_length=200)
    website: str = ""                       # a trap for bots: people never see or fill it


@app.post("/api/feedback", status_code=204)
def feedback(request: Request, note: Feedback):
    message, reply_to = note.message.strip(), note.reply_to.strip()
    if not message:
        raise HTTPException(422, "Please write a message.")
    if reply_to and ("@" not in reply_to or " " in reply_to):
        raise HTTPException(422, "That doesn't look like an email address. Leave it empty if you'd rather not say.")
    if note.website:
        return Response(status_code=204)    # a bot: pretend it worked, keep nothing
    user = _visitor(request) or str(uuid.uuid4())      # the cookie also lets the daily limit tell visitors apart
    _limited(limits.take_feedback, user)
    with _writer() as conn:
        conn.execute("insert into app.feedback (message, reply_to) values (%s, %s)", (message, reply_to or None))
    response = Response(status_code=204)
    _remember(request, response, user)
    return response


class Question(BaseModel):
    message: str = Field(max_length=chat.MAX_QUESTION)


def _price_date(conn) -> str:
    day = store.price_date(conn)
    if not day:
        raise HTTPException(503, "Prices aren't loaded yet. Please try again later.")
    return day


@app.get("/api/chat")
def chat_so_far(request: Request):
    """Open to everyone. Looking at the page sets no cookie; asking a question does."""
    user = _visitor(request)
    with _reader() as conn:
        day, owner = _price_date(conn), bool(user) and store.has_cards(conn, user)
        past = store.has_history(conn)
    hosted = limits.applies_to_chat(chat.model())
    return {"price_date": day, "model": chat.model(), "examples": chat.EXAMPLES + [chat.HISTORY_EXAMPLE] * past,
            "collection_examples": chat.COLLECTION_EXAMPLES + [chat.COLLECTION_HISTORY_EXAMPLE] * past if owner else [],
            "max_length": chat.MAX_QUESTION, "messages": chat.conversations.get(user).shown if user else [],
            "resting": hosted and _limited(lambda conn: limits.resting(conn)),
            "left": _limited(limits.questions_left, user or "") if hosted else None}


@app.post("/api/chat")
def ask(request: Request, response: Response, question: Question):
    text = question.message.strip()
    if not text:
        raise HTTPException(422, "Type a question first.")
    user = _visitor(request) or str(uuid.uuid4())
    address = limits.address_id(request.client.host if request.client else None)
    with _reader() as conn:
        day = _price_date(conn)
    talk = chat.conversations.get(user)
    if not talk.lock.acquire(blocking=False):
        raise HTTPException(409, "Still answering your last question.")
    hosted = limits.applies_to_chat(chat.model())
    try:
        if hosted:
            _limited(limits.take_question, user, address)
        try:
            result, pictures = chat.ask(_url("SITE_DATABASE_URL"), user, day, talk, text)
        except chat.ModelUnavailable as e:
            if hosted:
                _limited(limits.give_back_question, user, address)
            raise HTTPException(502, str(e))
        if hosted:
            _limited(limits.record_tokens, user, *result["tokens"])
        _keep(user, talk, text, result)
        _remember(request, response, user)
        return {"answer": result["answer"], "pictures": pictures, "charts": result.get("charts", []), "left": _limited(limits.questions_left, user) if hosted else None}
    finally:
        talk.lock.release()


def _keep(user: str, talk: chat.Conversation, question: str, result: dict) -> None:
    """Save the question and answer for review. The visitor still gets the answer if this fails."""
    if not chat.conversations.holds(user, talk):
        return
    try:
        with _writer() as conn:
            chatlog.save(conn, user, question, result)
    except Exception as e:                    # the type only: a database message can quote the question
        log.warning("couldn't save a chat: %s", type(e).__name__)


@app.delete("/api/chat/saved")
def delete_saved_chats(request: Request):
    """Delete this visitor's saved chats and start over. Their cards and cookie stay."""
    user = _visitor(request)
    if not user:
        return {"deleted": 0}
    chat.conversations.clear(user)
    with _writer() as conn:
        return {"deleted": chatlog.delete(conn, user)}


@app.delete("/api/chat", status_code=204)
def new_chat(request: Request):
    user = _visitor(request)
    if user:
        chat.conversations.clear(user)
    return Response(status_code=204)


@app.get("/health")
def health():
    with _reader() as conn:
        conn.execute("select 1")
    return {"ok": True}


BEACON = ('<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
          'data-cf-beacon=\'{"token": "%s"}\'></script>')


@app.get("/")
def index():
    """The page, with Cloudflare's cookie-free visit counter added when SITE_ANALYTICS_TOKEN is set."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    token = os.environ.get("SITE_ANALYTICS_TOKEN", "").strip()
    if token.isalnum():
        html = html.replace("</body>", BEACON % token + "\n</body>")
    return HTMLResponse(html)


@app.get("/contact")
def contact():
    return FileResponse(WEB_DIR / "contact.html")


@app.get("/glossary")
def terms():
    return HTMLResponse(glossary.page(WEB_DIR / "glossary.html"))


@app.get("/privacy")
def privacy():
    return FileResponse(WEB_DIR / "privacy.html")


# Tab icons. Modern browsers use favicon.svg; Safari, older browsers and tools that ask at these fixed
# addresses get favicon.ico (16, 32 and 48 px), and iPhone home-screen shortcuts get the 180 px PNG.
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(WEB_DIR / "favicon.ico", media_type="image/x-icon")


@app.get("/apple-touch-icon.png", include_in_schema=False)
def touch_icon():
    return FileResponse(WEB_DIR / "apple-touch-icon.png", media_type="image/png")


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
