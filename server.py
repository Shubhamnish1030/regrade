"""Regrade: the web server.

Start it with:  .venv/bin/python server.py
Then open:      http://localhost:8000

The pages in web/ are plain HTML, CSS and JavaScript. They talk to the
/api/... addresses below, which read and write the files in data/projects/.
"""

import threading
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from oyi import extractors, grading, make_documents, store

WEB = Path(__file__).resolve().parent / "web"
MAX_DOCUMENTS = 500          # per project
MAX_CHARACTERS = 20_000      # per document

app = FastAPI(title="Regrade")
app.mount("/static", StaticFiles(directory=WEB), name="static")

# Long runs happen in the background. The page asks for progress once a second.
JOBS = {}


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


# --- projects --------------------------------------------------------------

def need_project(project_id):
    found = store.project(project_id)
    if not found:
        raise HTTPException(404, f"There is no project called {project_id}.")
    return found


class NewField(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    type: Literal["list", "text", "number"]
    description: str = Field(default="", max_length=300)


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    task: str = Field(min_length=1, max_length=4000)
    fields: list[NewField] = Field(min_length=1, max_length=12)


@app.get("/api/projects")
def list_projects():
    if not store.projects():
        make_documents.install()   # a fresh copy always starts with the demo project
    return [{"id": p["id"], "name": p["name"], "documents": len(store.documents(p["id"])),
             "tests": len(store.tests(p["id"])), "runs": len(store.runs(p["id"]))} for p in store.projects()]


@app.post("/api/projects")
def new_project(new: NewProject):
    if not new.name.strip() or not new.task.strip() or any(not f.label.strip() for f in new.fields):
        raise HTTPException(400, "The name, the task and every field name need some text.")
    labels = [f.label.strip().lower() for f in new.fields]
    if len(set(labels)) != len(labels):
        raise HTTPException(400, "Two fields have the same name.")
    return store.create_project(new.name, new.task, [f.model_dump() for f in new.fields])


# --- reading ---------------------------------------------------------------

def summary(run, tests, fields):
    result = grading.score(run, tests, fields)
    return {
        "id": run["id"],
        "created": run["created"],
        "model": run["model"],
        "instructions_version": run["instructions_version"],
        "passed": len(result["passed"]),
        "total": result["total"],
        "percent": result["percent"],
        "unanswered": len(grading.unanswered(run)),
    }


def find_run(project_id, run_id):
    for run in store.runs(project_id):
        if run["id"] == run_id:
            return run
    raise HTTPException(404, f"There is no run called {run_id}.")


def model_kind(model):
    if model in extractors.PRACTICE_MODELS:
        return "practice"
    return "groq" if model in extractors.GROQ_MODELS else "claude"


@app.get("/api/p/{project_id}/state")
def state(project_id: str):
    """Everything the page needs to draw one project."""
    project = need_project(project_id)
    tests = store.tests(project_id)
    return {
        "project": project,
        "documents": store.documents(project_id),
        "tests": tests,
        "runs": [summary(run, tests, project["fields"]) for run in store.runs(project_id)],
        "instructions": store.instructions(project_id),
        "models": [{"id": m, "kind": model_kind(m)} for m in extractors.models_for(project)],
        "has_answer_key": bool(store.demo_truth(project_id)),
    }


@app.get("/api/p/{project_id}/runs/{run_id}")
def one_run(project_id: str, run_id: str):
    """One run's answers, and which fields are wrong on each tested document."""
    project = need_project(project_id)
    run, tests = find_run(project_id, run_id), store.tests(project_id)
    wrong = {
        doc_id: grading.wrong_fields(run["answers"][doc_id], test["expected"], project["fields"])
        for doc_id, test in tests.items() if doc_id in run["answers"]
    }
    return {**summary(run, tests, project["fields"]), "answers": run["answers"], "wrong": wrong}


@app.get("/api/p/{project_id}/compare")
def compare(project_id: str, before: str, after: str):
    project = need_project(project_id)
    return grading.compare(find_run(project_id, before), find_run(project_id, after),
                           store.tests(project_id), project["fields"])


@app.get("/api/p/{project_id}/export")
def export(project_id: str):
    """Your tests as one file you can keep or take elsewhere."""
    project = need_project(project_id)
    texts = {d["id"]: d["text"] for d in store.documents(project_id)}
    body = {
        "project": project["name"],
        "fields": project["fields"],
        "tests": [{"document_id": doc_id, "document": texts.get(doc_id), "expected": test["expected"],
                   "note": test.get("note", "")} for doc_id, test in store.tests(project_id).items()],
    }
    return JSONResponse(body, headers={"Content-Disposition": f'attachment; filename="{project_id}-tests.json"'})


# --- documents -------------------------------------------------------------

class NewDocument(BaseModel):
    name: str = Field(default="", max_length=200)
    text: str


class NewDocuments(BaseModel):
    documents: list[NewDocument] = Field(min_length=1)


@app.post("/api/p/{project_id}/documents")
def add_documents(project_id: str, new: NewDocuments):
    need_project(project_id)
    wanted = [{"name": d.name.strip(), "text": d.text.strip()} for d in new.documents if d.text.strip()]
    if not wanted:
        raise HTTPException(400, "Those documents are empty.")
    too_long = [d["name"] or "a pasted document" for d in wanted if len(d["text"]) > MAX_CHARACTERS]
    if too_long:
        raise HTTPException(400, f"{too_long[0]} is longer than {MAX_CHARACTERS:,} characters. Split it into smaller documents.")
    if len(store.documents(project_id)) + len(wanted) > MAX_DOCUMENTS:
        raise HTTPException(400, f"A project can hold at most {MAX_DOCUMENTS} documents.")
    return {"added": store.add_documents(project_id, wanted)}


# --- running the AI --------------------------------------------------------

class RunRequest(BaseModel):
    model: str
    version: int


def start_job(work, total):
    """Runs `work(on_progress)` in the background and returns a job to watch."""
    job_id = uuid.uuid4().hex[:8]
    job = JOBS[job_id] = {"id": job_id, "status": "running", "done": 0, "total": total, "message": ""}

    def on_progress(done, total):
        job["done"], job["total"] = done, total

    def target():
        try:
            job["message"] = work(on_progress)
            job["status"] = "finished"
        except extractors.RunStopped as stopped:
            job["status"], job["message"] = "stopped", str(stopped)
        except Exception as error:  # show the problem on the page instead of hiding it
            job["status"], job["message"] = "stopped", f"Unexpected problem: {error}"

    threading.Thread(target=target, daemon=True).start()
    return job


@app.post("/api/p/{project_id}/runs")
def new_run(project_id: str, request: RunRequest):
    project = need_project(project_id)
    if request.model not in extractors.models_for(project):
        raise HTTPException(400, "This project cannot use that model.")
    text = next((v["text"] for v in store.instructions(project_id) if v["version"] == request.version), None)
    if text is None:
        raise HTTPException(400, "Unknown instructions version.")
    documents = store.documents(project_id)
    if not documents:
        raise HTTPException(400, "This project has no documents yet. Add some first.")

    def work(on_progress):
        answers = extractors.run(request.model, text, documents, project["fields"], on_progress)
        failed = [a["error"] for a in answers.values() if "error" in a]
        if len(failed) > len(answers) / 2:
            raise extractors.RunStopped(
                f"{len(failed)} of {len(answers)} documents got no answer, so nothing was saved. First problem: {failed[0]}"
            )
        run = store.save_run(project_id, request.model, request.version, answers)
        return f"Saved {run['id']}." + (f" {len(failed)} documents got no answer; you can retry them." if failed else "")

    return start_job(work, len(documents))


@app.post("/api/p/{project_id}/runs/{run_id}/retry")
def retry(project_id: str, run_id: str):
    """Tries again on the documents that got no answer (for example, after a rate limit)."""
    project = need_project(project_id)
    run = find_run(project_id, run_id)
    missing = grading.unanswered(run)
    if not missing:
        raise HTTPException(400, "Every document in this run already has an answer.")
    text = next(v["text"] for v in store.instructions(project_id) if v["version"] == run["instructions_version"])
    documents = [d for d in store.documents(project_id) if d["id"] in missing]

    def work(on_progress):
        again = extractors.run(run["model"], text, documents, project["fields"], on_progress)
        store.add_answers(project_id, run, {d: a for d, a in again.items() if "error" not in a})
        left = len(grading.unanswered(run))
        return f"{len(missing) - left} documents now have an answer." + (f" {left} still have none." if left else "")

    return start_job(work, len(documents))


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "There is no such job.")
    return JOBS[job_id]


# --- reviewing -------------------------------------------------------------

class Review(BaseModel):
    expected: dict[str, Any]
    note: str = ""
    run_id: str | None = None


def check_expected(expected, fields):
    """A reviewed answer must match the project's fields exactly."""
    try:
        extractors.check_shape(expected, fields)
    except ValueError as problem:
        raise HTTPException(422, f"That answer does not fit the project's fields: {problem}.")
    for field in fields:
        value = expected.get(field["key"])
        if field["type"] == "number" and value is not None and value < 0:
            raise HTTPException(422, f"{field['label']} cannot be negative.")


@app.post("/api/p/{project_id}/tests/{doc_id}")
def save_test(project_id: str, doc_id: str, review: Review):
    project = need_project(project_id)
    if doc_id not in {d["id"] for d in store.documents(project_id)}:
        raise HTTPException(404, f"There is no document called {doc_id}.")
    check_expected(review.expected, project["fields"])
    expected = grading.clean(review.expected, project["fields"])
    verdict = "corrected"
    if review.run_id:
        answer = find_run(project_id, review.run_id)["answers"].get(doc_id)
        if not grading.wrong_fields(answer, expected, project["fields"]):
            verdict = "ai_was_right"
    store.save_test(project_id, doc_id, expected, verdict, review.note.strip())
    return {"verdict": verdict}


@app.post("/api/p/{project_id}/demo-reviews")
def demo_reviews(project_id: str):
    """Demo project only: fills in the answer key for the first 20 notes, keeping your own reviews."""
    need_project(project_id)
    truth, tests, added = store.demo_truth(project_id), store.tests(project_id), 0
    for doc in store.documents(project_id)[:20]:
        if doc["id"] not in tests and doc["id"] in truth:
            store.save_test(project_id, doc["id"], truth[doc["id"]], "answer_key")
            added += 1
    return {"added": added}


# --- instructions ----------------------------------------------------------

class NewInstructions(BaseModel):
    text: str


@app.post("/api/p/{project_id}/instructions")
def new_instructions(project_id: str, new: NewInstructions):
    need_project(project_id)
    text = new.text.strip()
    if not text:
        raise HTTPException(400, "The instructions are empty.")
    if text == store.instructions(project_id)[-1]["text"].strip():
        raise HTTPException(400, "Nothing changed, so no new version was saved.")
    return {"version": store.add_instructions(project_id, text)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
