"""The sample checklist people can download and try."""
from fastapi.testclient import TestClient

from app import main, matcher
from app.analyze import check_workbook


def test_sample_is_served_and_is_a_readable_checklist():
    data = TestClient(main.app).get("/static/sample/sample-checklist.xlsx").content
    check_workbook(data)
    path = main.WEB_DIR / "sample" / "sample-checklist.xlsx"
    cards, tabs, variants, _ = matcher.read_checklist(path)
    assert 10_000 <= len(cards) <= 12_000 and len(tabs) > 100
    assert all(v == ["Have"] for v in variants.values())
