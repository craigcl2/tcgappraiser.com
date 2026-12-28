"""Upload, show and delete through the web API, with made-up cards: one visitor never sees another's."""
import io
import uuid
import zipfile

import openpyxl
import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from collection_agent import Scope, ToolContext
from collection_agent.tools.registry import call_tool


def checklist(*owned: tuple[str, str, int]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Fake Set"
    ws.append(["Name", "Set Name", "Number", "Type", "HP", "Stage", "Rarity", "Unlimited"])
    for name, number, quantity in owned:
        ws.append([name, "Fake Set", number, "", "", "", "Rare", quantity])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def upload(client, data: bytes):
    return client.post("/api/appraise", files={"file": ("c.xlsx", data)})


def test_each_visitor_sees_only_their_own_cards(visitor):
    a, b, nobody = visitor(), visitor(), visitor()
    first = upload(a, checklist(("Fakemon", "1/2", 2))).json()
    assert first["total_value"] == 10 and first["cards_owned"] == 2
    assert upload(b, checklist(("Mockachu", "2/2", 1))).json()["total_value"] == 7
    assert a.get("/api/collection").json()["total_value"] == 10
    assert b.get("/api/collection").json()["top_cards"][0]["name"] == "Mockachu"
    assert nobody.get("/api/collection").json() == {"empty": True}
    cookie = a.cookies.get(main.COOKIE)
    assert uuid.UUID(cookie) and cookie != b.cookies.get(main.COOKIE)


def test_uploading_again_replaces_and_delete_removes(visitor):
    a, b = visitor(), visitor()
    upload(a, checklist(("Fakemon", "1/2", 2)))
    upload(b, checklist(("Fakemon", "1/2", 1)))
    assert upload(a, checklist(("Mockachu", "2/2", 1))).json()["total_value"] == 7
    user = a.cookies.get(main.COOKIE)
    assert a.delete("/api/collection").status_code == 204
    a.cookies.set(main.COOKIE, user)                       # even with the old cookie, nothing is left
    assert a.get("/api/collection").json() == {"empty": True}
    assert b.get("/api/collection").json()["total_value"] == 5


def test_the_agent_reads_what_was_uploaded(visitor, site):
    a = visitor()
    upload(a, checklist(("Fakemon", "1/2", 3)))
    ctx = ToolContext.open(site["SITE_DATABASE_URL"], scope=Scope.for_user(a.cookies.get(main.COOKIE)))
    with ctx.session():
        assert call_tool(ctx, "get_collection_value", {})["market_value_usd"] == 15
    ctx.conn.close()


@pytest.mark.parametrize("sql", [
    "insert into app.holdings values ('00000000-0000-0000-0000-00000000000b','k','Have',1)",
    "delete from tcgplayer.prices"])
def test_upload_account_cannot_touch_others_or_prices(site, sql):
    with psycopg.connect(site["SITE_WRITER_DATABASE_URL"], autocommit=True) as c:
        c.execute("select set_config('app.user_id', '00000000-0000-0000-0000-00000000000a', false)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(sql)


def test_bad_files_are_refused_and_save_nothing(visitor):
    a = visitor()
    assert upload(a, b"not a workbook").status_code == 422
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(6000):
            z.writestr(f"f{i}", "")
    assert "too large" in upload(a, bomb.getvalue()).json()["detail"]
    assert "No cards are marked" in upload(a, checklist(("Fakemon", "1/2", 0))).json()["detail"]
    assert a.cookies.get(main.COOKIE) is None


def test_health_check_works_and_the_api_docs_are_off(visitor):
    c = visitor()
    assert c.get("/health").json() == {"ok": True}
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404


def test_front_page_gets_the_visit_counter_only_when_a_token_is_set(visitor, monkeypatch):
    c = visitor()
    monkeypatch.delenv("SITE_ANALYTICS_TOKEN", raising=False)
    assert "cloudflareinsights" not in c.get("/").text
    monkeypatch.setenv("SITE_ANALYTICS_TOKEN", "abc123")
    page = c.get("/").text
    assert 'data-cf-beacon=\'{"token": "abc123"}\'' in page and page.count("</body>") == 1
    monkeypatch.setenv("SITE_ANALYTICS_TOKEN", 'x"><script>')
    assert "cloudflareinsights" not in c.get("/").text
    assert "Privacy" in c.get("/privacy").text and 'href="/privacy"' in c.get("/").text


def test_the_page_loads_its_chart_library_from_itself(visitor):
    c = visitor()
    assert 'src="/static/chart.umd.min.js"' in c.get("/").text
    assert "cdnjs" not in c.get("/").text
    assert c.get("/static/chart.umd.min.js").status_code == 200


def test_feedback_is_saved_limited_and_bots_are_ignored(visitor, site, monkeypatch):
    import psycopg
    c = visitor()
    admin = lambda: psycopg.connect(site["admin"], autocommit=True)
    with admin() as a:
        a.execute("delete from app.feedback")
    assert c.get("/contact").status_code == 200 and "Contact" in c.get("/contact").text
    assert c.post("/api/feedback", json={"message": "Nice site", "reply_to": "me@example.com"}).status_code == 204
    assert c.post("/api/feedback", json={"message": "   "}).status_code == 422
    assert c.post("/api/feedback", json={"message": "hi", "reply_to": "not an email"}).status_code == 422
    assert c.post("/api/feedback", json={"message": "x" * 2001}).status_code == 422
    assert c.post("/api/feedback", json={"message": "buy now", "website": "http://spam"}).status_code == 204
    with admin() as a:
        assert a.execute("select message, reply_to from app.feedback").fetchall() == [("Nice site", "me@example.com")]
    monkeypatch.setenv("SITE_VISITOR_FEEDBACK", "1")
    assert c.post("/api/feedback", json={"message": "again"}).status_code == 429   # one a day each


def test_every_page_has_the_tab_icon(visitor):
    client = visitor()
    links = ['href="/favicon.ico"', 'href="/static/favicon.svg"', 'rel="apple-touch-icon" href="/apple-touch-icon.png"']
    for page in ["/", "/glossary", "/contact", "/privacy"]:
        text = client.get(page).text
        assert all(link in text for link in links), page
    icons = {"/static/favicon.svg": ("image/svg+xml", b"<svg"), "/favicon.ico": ("image/x-icon", b"\0\0\1\0"),
             "/apple-touch-icon.png": ("image/png", b"\x89PNG")}
    for icon, (kind, start) in icons.items():
        r = client.get(icon)
        assert r.status_code == 200 and r.headers["content-type"].startswith(kind) and r.content.startswith(start), icon
