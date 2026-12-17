import os
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai_service import resolve_due_date
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_organiser.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("AI_PROVIDER", "offline")
    with TestClient(app) as c:
        yield c


def test_relative_date_resolution():
    ref = date(2026, 12, 17)  # Thursday
    iso_today, _ = resolve_due_date("by EOD", ref)
    assert iso_today == "2026-12-17"

    iso_tomorrow, _ = resolve_due_date("tomorrow", ref)
    assert iso_tomorrow == "2026-12-18"

    iso_in3, _ = resolve_due_date("in 3 days", ref)
    assert iso_in3 == "2026-12-20"

    iso_none, label = resolve_due_date("", ref)
    assert iso_none is None
    assert label == "No due date"


def test_analyze_three_sample_notes_and_organize(client):
    samples_dir = Path(__file__).resolve().parent.parent / "samples"
    sample_files = sorted(samples_dir.glob("*.txt"))
    assert len(sample_files) >= 3

    created_ids = []
    for fp in sample_files:
        res = client.post(
            "/api/notes/analyze",
            json={
                "title": fp.stem,
                "raw_text": fp.read_text(encoding="utf-8"),
                "reference_date": "2026-12-17",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["summary"]
        assert len(body["action_items"]) >= 1
        created_ids.append(body["id"])

    # Verify all action items are aggregated in one place
    items_res = client.get("/api/action-items")
    assert items_res.status_code == 200
    items = items_res.json()
    assert len(items) >= 8

    # Difficult case: missing owner becomes Unassigned
    owners = {it["owner"] for it in items}
    assert "Unassigned" in owners

    # Toggle an item Done and verify focus stats update
    first_id = items[0]["id"]
    patch_res = client.patch(f"/api/action-items/{first_id}", json={"status": "Done"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "Done"

    focus_res = client.get("/api/focus")
    assert focus_res.status_code == 200
    assert focus_res.json()["stats"]["done"] == 1

    # Ask Your Notes Q&A
    ask_res = client.post("/api/ask", json={"question": "What does Thabo need to do?"})
    assert ask_res.status_code == 200
    assert "Thabo" in ask_res.json()["answer"]
