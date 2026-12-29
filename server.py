"""Regrade: the web server.

Start it with:  .venv/bin/python server.py
Then open:      http://localhost:8000

The pages in web/ are plain HTML, CSS and JavaScript. They talk to the
/api/... addresses below, which read and write the files in data/.
"""

import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from oyi import extractors, grading, store

WEB = Path(__file__).resolve().parent / "web"

app = FastAPI(title="Regrade")
app.mount("/static", StaticFiles(directory=WEB), name="static")

# Long runs happen in the background. The page asks for progress once a second.
JOBS = {}


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


# --- reading ---------------------------------------------------------------

def summary(run, tests):
    result = grading.score(run, tests)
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


def find_run(run_id):
    for run in store.runs():
        if run["id"] == run_id:
            return run
    raise HTTPException(404, f"There is no run called {run_id}.")


def model_kind(model):
    if model in extractors.PRACTICE_MODELS:
        return "practice"
    return "groq" if model in extractors.GROQ_MODELS else "claude"


@app.get("/api/state")
def state():
    """Everything the page needs to draw itself."""
    tests = store.tests()
    return {
        "documents": store.documents(),
        "tests": tests,
        "runs": [summary(run, tests) for run in store.runs()],
        "instructions": store.instructions(),
        "models": [{"id": m, "kind": model_kind(m)} for m in extractors.MODELS],
        "fields": grading.FIELDS,
        "labels": grading.LABELS,
    }


@app.get("/api/runs/{run_id}")
def one_run(run_id: str):
    """One run's answers, and which fields are wrong on each tested note."""
    run = find_run(run_id)
    tests = store.tests()
    wrong = {
        doc_id: grading.wrong_fields(run["answers"][doc_id], test["expected"])
        for doc_id, test in tests.items() if doc_id in run["answers"]
    }
    return {**summary(run, tests), "answers": run["answers"], "wrong": wrong}


@app.get("/api/compare")
def compare(before: str, after: str):
    return grading.compare(find_run(before), find_run(after), store.tests())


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


@app.post("/api/runs")
def new_run(request: RunRequest):
    if request.model not in extractors.MODELS:
        raise HTTPException(400, "Unknown model.")
    text = next((v["text"] for v in store.instructions() if v["version"] == request.version), None)
    if text is None:
        raise HTTPException(400, "Unknown instructions version.")
    documents = store.documents()

    def work(on_progress):
        answers = extractors.run(request.model, text, documents, on_progress)
        failed = [a["error"] for a in answers.values() if "error" in a]
        if len(failed) > len(answers) / 2:
            raise extractors.RunStopped(
                f"{len(failed)} of {len(answers)} notes got no answer, so nothing was saved. First problem: {failed[0]}"
            )
        run = store.save_run(request.model, request.version, answers)
        return f"Saved {run['id']}." + (f" {len(failed)} notes got no answer; you can retry them." if failed else "")

    return start_job(work, len(documents))


@app.post("/api/runs/{run_id}/retry")
def retry(run_id: str):
    """Tries again on the notes that got no answer (for example, after a rate limit)."""
    run = find_run(run_id)
    missing = grading.unanswered(run)
    if not missing:
        raise HTTPException(400, "Every note in this run already has an answer.")
    text = next(v["text"] for v in store.instructions() if v["version"] == run["instructions_version"])
    documents = [d for d in store.documents() if d["id"] in missing]

    def work(on_progress):
        again = extractors.run(run["model"], text, documents, on_progress)
        store.add_answers(run, {d: a for d, a in again.items() if "error" not in a})
        left = len(grading.unanswered(run))
        return f"{len(missing) - left} notes now have an answer." + (f" {left} still have none." if left else "")

    return start_job(work, len(documents))


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "There is no such job.")
    return JOBS[job_id]


# --- reviewing -------------------------------------------------------------

class Answer(BaseModel):
    current_medications: list[str]
    stopped_medications: list[str]
    allergies: list[str]
    follow_up_days: int | None = Field(default=None, ge=0)


class Review(BaseModel):
    expected: Answer
    note: str = ""
    run_id: str | None = None


@app.post("/api/tests/{doc_id}")
def save_test(doc_id: str, review: Review):
    if doc_id not in {d["id"] for d in store.documents()}:
        raise HTTPException(404, f"There is no note called {doc_id}.")
    expected = grading.clean(review.expected.model_dump())
    verdict = "corrected"
    if review.run_id:
        answer = find_run(review.run_id)["answers"].get(doc_id)
        if not grading.wrong_fields(answer, expected):
            verdict = "ai_was_right"
    store.save_test(doc_id, expected, verdict, review.note.strip())
    return {"verdict": verdict}


@app.post("/api/demo-reviews")
def demo_reviews():
    """Fills in the answer key for the first 20 notes, without replacing your own reviews."""
    truth, tests, added = store.load(store.DEMO_TRUTH, {}), store.tests(), 0
    for doc in store.documents()[:20]:
        if doc["id"] not in tests and doc["id"] in truth:
            store.save_test(doc["id"], truth[doc["id"]], "answer_key")
            added += 1
    return {"added": added}


# --- instructions ----------------------------------------------------------

class NewInstructions(BaseModel):
    text: str


@app.post("/api/instructions")
def new_instructions(new: NewInstructions):
    text = new.text.strip()
    if not text:
        raise HTTPException(400, "The instructions are empty.")
    if text == store.instructions()[-1]["text"].strip():
        raise HTTPException(400, "Nothing changed, so no new version was saved.")
    return {"version": store.add_instructions(text)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
