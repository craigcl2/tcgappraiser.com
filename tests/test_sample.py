"""The sample checklist people can download and try."""
from fastapi.testclient import TestClient

from app import main, matcher
from app.analyze import check_workbook


def test_sample_is_served_and_is_a_readable_checklist():
    data = TestClient(main.app).get("/static/sample/sample-checklist.xlsm").content
    check_workbook(data)
    path = main.WEB_DIR / "sample" / "sample-checklist.xlsm"
    cards, tabs, _variants, _ = matcher.read_checklist(path)
    owned = sum(1 for c in cards for _, qty in c.variants if qty)
    assert 9_000 <= owned <= 11_000 and len(tabs) > 100
