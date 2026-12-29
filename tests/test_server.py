import time

from fastapi.testclient import TestClient

import server
from oyi import store
from oyi.make_documents import make_all

client = TestClient(server.app)
TRUTH = make_all()[1]
P = "/api/p/clinic-notes"

INVOICES = {"name": "Supplier invoices", "task": "You read a supplier invoice and pull out the facts.",
            "fields": [{"label": "Supplier", "type": "text"}, {"label": "Total", "type": "number"},
                       {"label": "Items", "type": "list", "description": "Things bought."}]}


def run(project, model, version=1):
    job = client.post(f"/api/p/{project}/runs", json={"model": model, "version": version}).json()
    for _ in range(100):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the run never finished")


def test_a_fresh_copy_starts_with_the_demo_project():
    listed = client.get("/api/projects").json()
    assert [p["id"] for p in listed] == ["clinic-notes"] and listed[0]["documents"] == 50
    state = client.get(f"{P}/state").json()
    assert state["has_answer_key"] and state["models"][0]["kind"] == "practice"
    assert len(state["project"]["fields"]) == 4
    assert client.get("/api/p/nope/state").status_code == 404


def test_the_whole_loop_through_the_api(clinic):
    assert run(clinic, "practice-ai-basic")["message"] == "Saved run-001."
    assert client.post(f"{P}/demo-reviews").json() == {"added": 20}
    assert client.post(f"{P}/demo-reviews").json() == {"added": 0}
    run(clinic, "practice-ai-improved")

    runs = client.get(f"{P}/state").json()["runs"]
    assert [r["total"] for r in runs] == [20, 20]
    assert runs[0]["percent"] < runs[1]["percent"]

    change = client.get(f"{P}/compare?before=run-001&after=run-002").json()
    assert sum(len(group) for group in change.values()) == 20
    assert change["fixed"] and not change["broke"]

    detail = client.get(f"{P}/runs/run-001").json()
    assert set(detail["wrong"]) == set(change["fixed"]) | set(change["still_wrong"]) | set(change["still_right"])


def test_saving_a_review_marks_whether_the_ai_was_right(clinic):
    run(clinic, "practice-ai-improved")
    answers = client.get(f"{P}/runs/run-001").json()["answers"]

    same = client.post(f"{P}/tests/note-001", json={"expected": answers["note-001"], "run_id": "run-001"})
    assert same.json() == {"verdict": "ai_was_right"}

    fixed = {**answers["note-002"], "follow_up_days": 999}
    changed = client.post(f"{P}/tests/note-002", json={"expected": fixed, "run_id": "run-001", "note": "wrong day"})
    assert changed.json() == {"verdict": "corrected"}
    assert store.tests(clinic)["note-002"]["note"] == "wrong day"


def test_bad_requests_are_refused(clinic):
    good = TRUTH["note-001"]
    assert client.post(f"{P}/tests/note-999", json={"expected": good}).status_code == 404
    assert client.post(f"{P}/tests/note-001", json={"expected": {**good, "follow_up_days": -1}}).status_code == 422
    assert client.post(f"{P}/tests/note-001", json={"expected": {**good, "allergies": "penicillin"}}).status_code == 422
    assert client.post(f"{P}/runs", json={"model": "made-up-model", "version": 1}).status_code == 400
    assert client.post(f"{P}/runs", json={"model": "practice-ai-basic", "version": 9}).status_code == 400
    assert client.get(f"{P}/runs/run-404").status_code == 404
    assert store.tests(clinic) == {}


def test_your_own_project_from_start_to_export(clinic):
    made = client.post("/api/projects", json=INVOICES).json()
    assert made["id"] == "supplier-invoices" and [f["key"] for f in made["fields"]] == ["supplier", "total", "items"]
    q = "/api/p/supplier-invoices"

    state = client.get(f"{q}/state").json()
    assert state["documents"] == [] and not state["has_answer_key"]
    assert all(m["kind"] != "practice" for m in state["models"])
    assert state["instructions"][0]["text"] == INVOICES["task"]

    # No documents yet, and the practice AI only knows clinic notes.
    assert client.post(f"{q}/runs", json={"model": "groq/openai/gpt-oss-20b", "version": 1}).status_code == 400
    assert client.post(f"{q}/runs", json={"model": "practice-ai-basic", "version": 1}).status_code == 400

    added = client.post(f"{q}/documents", json={"documents": [
        {"name": "a.txt", "text": "Invoice from Acme Tools Ltd. 2 hammers, 1 saw. Total 1200."},
        {"name": "", "text": "   "}, {"name": "b.txt", "text": "Invoice from Birla Paper. Total 80."}]})
    assert added.json() == {"added": 2}
    assert [d["id"] for d in store.documents("supplier-invoices")] == ["doc-001", "doc-002"]

    saved = client.post(f"{q}/tests/doc-001", json={"expected": {"supplier": " Acme Tools Ltd ", "total": 1200, "items": ["Hammer", "saw"]}})
    assert saved.json() == {"verdict": "corrected"}
    assert store.tests("supplier-invoices")["doc-001"]["expected"] == {"supplier": "Acme Tools Ltd", "total": 1200, "items": ["hammer", "saw"]}
    assert client.post(f"{q}/tests/doc-001", json={"expected": {"supplier": "Acme", "total": "1200", "items": []}}).status_code == 422

    # A saved run is graded on the new fields.
    store.save_run("supplier-invoices", "groq/openai/gpt-oss-20b", 1, {
        "doc-001": {"supplier": "acme tools ltd", "total": 1200, "items": ["saw", "hammer"]}, "doc-002": {"error": "rate limit"}})
    summary = client.get(f"{q}/state").json()["runs"][0]
    assert (summary["passed"], summary["total"], summary["unanswered"]) == (1, 1, 1)

    exported = client.get(f"{q}/export")
    assert "supplier-invoices-tests.json" in exported.headers["content-disposition"]
    body = exported.json()
    assert body["tests"][0]["document"].startswith("Invoice from Acme") and body["tests"][0]["expected"]["total"] == 1200

    # The demo project is untouched.
    assert len(client.get(f"{P}/state").json()["documents"]) == 50


def test_bad_projects_and_documents_are_refused():
    assert client.post("/api/projects", json={**INVOICES, "fields": []}).status_code == 422
    assert client.post("/api/projects", json={**INVOICES, "name": "   "}).status_code == 400
    twice = [{"label": "Total", "type": "number"}, {"label": "total", "type": "text"}]
    assert client.post("/api/projects", json={**INVOICES, "fields": twice}).status_code == 400
    assert client.post("/api/projects", json={**INVOICES, "fields": [{"label": "X", "type": "date"}]}).status_code == 422
    client.post("/api/projects", json=INVOICES)
    q = "/api/p/supplier-invoices"
    assert client.post(f"{q}/documents", json={"documents": [{"text": "  "}]}).status_code == 400
    assert client.post(f"{q}/documents", json={"documents": [{"text": "x" * (server.MAX_CHARACTERS + 1)}]}).status_code == 400
    assert client.post("/api/p/nope/documents", json={"documents": [{"text": "x"}]}).status_code == 404
    assert store.documents("supplier-invoices") == []


def test_instruction_versions(clinic):
    first = store.instructions(clinic)[0]["text"]
    assert client.post(f"{P}/instructions", json={"text": first}).status_code == 400
    assert client.post(f"{P}/instructions", json={"text": "  "}).status_code == 400
    assert client.post(f"{P}/instructions", json={"text": first + "\nNew rule."}).json() == {"version": 2}


def test_a_run_that_mostly_failed_is_not_saved(clinic, monkeypatch):
    monkeypatch.setattr(server.extractors, "run", lambda model, text, docs, fields, on_progress: {d["id"]: {"error": "rate limit"} for d in docs})
    job = run(clinic, "practice-ai-basic")
    assert job["status"] == "stopped" and "nothing was saved" in job["message"]
    assert store.runs(clinic) == []


def test_retry_fills_in_unanswered_documents(clinic, monkeypatch):
    answers = {**TRUTH, "note-007": {"error": "rate limit"}}
    store.save_run(clinic, "practice-ai-improved", 1, answers)
    assert client.get(f"{P}/state").json()["runs"][0]["unanswered"] == 1

    job = client.post(f"{P}/runs/run-001/retry").json()
    for _ in range(100):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] != "running":
            break
        time.sleep(0.05)
    assert job["message"] == "1 documents now have an answer."
    assert client.get(f"{P}/state").json()["runs"][0]["unanswered"] == 0
    assert client.post(f"{P}/runs/run-001/retry").status_code == 400
