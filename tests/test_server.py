"""Drives the web server the way the page does: run, review, run again, compare."""

import time

import pytest
from fastapi.testclient import TestClient

import server
from oyi import store
from oyi.make_documents import make_all


@pytest.fixture
def client():
    documents, truth = make_all()
    store.save(store.DOCUMENTS, documents)
    store.save(store.DEMO_TRUTH, truth)
    return TestClient(server.app)


def finish(client, response):
    """Waits for a background job and returns how it ended."""
    assert response.status_code == 200, response.text
    job = response.json()
    for _ in range(200):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the job never finished")


def test_whole_loop(client):
    truth = store.load(store.DEMO_TRUTH)

    # Step 1: a run with the basic practice AI.
    job = finish(client, client.post("/api/runs", json={"model": "practice-ai-basic", "version": 1}))
    assert job["status"] == "finished" and "run-001" in job["message"]
    assert len(store.runs()[0]["answers"]) == 50

    # Step 2: review note-001 by hand. The AI missed the stopped medicine.
    saved = client.post("/api/tests/note-001", json={
        "expected": {"current_medications": [" Prednisone"], "stopped_medications": ["levothyroxine"],
                     "allergies": [], "follow_up_days": 5},
        "note": "stopped, not current", "run_id": "run-001"})
    assert saved.json() == {"verdict": "corrected"}
    assert store.tests()["note-001"]["expected"] == truth["note-001"]

    # Bad input is refused and nothing is saved.
    bad = client.post("/api/tests/note-002", json={"expected": {"current_medications": [], "stopped_medications": [],
                                                                "allergies": [], "follow_up_days": "two weeks"}})
    assert bad.status_code == 422
    assert client.post("/api/tests/note-999", json={"expected": {"current_medications": [], "stopped_medications": [],
                                                                 "allergies": []}}).status_code == 404
    assert len(store.tests()) == 1

    # Demo reviews fill the first 20 notes without replacing mine.
    assert client.post("/api/demo-reviews").json() == {"added": 19}
    assert store.tests()["note-001"]["verdict"] == "corrected"

    # Second run with the improved practice AI, then compare.
    finish(client, client.post("/api/runs", json={"model": "practice-ai-improved", "version": 1}))
    change = client.get("/api/compare", params={"before": "run-001", "after": "run-002"}).json()
    assert change["fixed"] and change["broke"] == []
    assert sum(len(group) for group in change.values()) == 20

    state = client.get("/api/state").json()
    assert [r["id"] for r in state["runs"]] == ["run-001", "run-002"]
    assert state["runs"][0]["percent"] < state["runs"][1]["percent"]
    detail = client.get("/api/runs/run-001").json()
    assert "stopped_medications" in detail["wrong"]["note-001"]

    # Step 4: unchanged instructions are refused; changed ones become version 2.
    same = store.instructions()[0]["text"]
    assert client.post("/api/instructions", json={"text": same}).status_code == 400
    assert client.post("/api/instructions", json={"text": "Family medicines do not count."}).json() == {"version": 2}


def test_unknown_things_are_refused(client):
    assert client.post("/api/runs", json={"model": "made-up-model", "version": 1}).status_code == 400
    assert client.post("/api/runs", json={"model": "practice-ai-basic", "version": 9}).status_code == 400
    assert client.get("/api/runs/run-404").status_code == 404
    assert client.get("/api/jobs/nope").status_code == 404


def test_claude_run_without_sign_in_saves_nothing(client, monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # no saved sign-in either
    job = finish(client, client.post("/api/runs", json={"model": "claude-opus-5-6", "version": 1}))
    assert job["status"] == "stopped" and "not signed in" in job["message"]
    assert store.runs() == []


def test_mostly_failed_run_is_not_saved(client, monkeypatch):
    monkeypatch.setattr(server.extractors, "run", lambda model, text, docs, on_progress=None:
                        {d["id"]: {"error": "rate limit"} for d in docs})
    job = finish(client, client.post("/api/runs", json={"model": "practice-ai-basic", "version": 1}))
    assert job["status"] == "stopped" and "nothing was saved" in job["message"]
    assert store.runs() == []


def test_retry_fills_in_unanswered_notes(client):
    truth = store.load(store.DEMO_TRUTH)
    store.save_run("practice-ai-improved", 1, {"note-001": {"error": "rate limit"}, "note-002": truth["note-002"]})
    job = finish(client, client.post("/api/runs/run-001/retry"))
    assert job["message"] == "1 notes now have an answer."
    assert "error" not in store.runs()[0]["answers"]["note-001"]
    assert client.post("/api/runs/run-001/retry").status_code == 400


def test_page_and_files_are_served(client):
    assert "Regrade" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200
