"""Reads and writes the app's data. Everything is a plain JSON file in data/.

documents.json     the 50 notes the AI reads
tests.json         your reviews: for each note, the answer a person approved
instructions.json  every version of the instructions given to the AI
runs/              one file per exam run, holding the AI's answers
demo_truth.json    right answers for the made-up notes (tests and demo only)
"""

import json
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
DOCUMENTS = DATA / "documents.json"
DEMO_TRUTH = DATA / "demo_truth.json"
TESTS = DATA / "tests.json"
INSTRUCTIONS = DATA / "instructions.json"
RUNS = DATA / "runs"

FIRST_INSTRUCTIONS = (
    "You read a clinic note and pull out key facts about the patient.\n"
    "Give medicine and allergy names only, in lowercase, without doses."
)


def load(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2))


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# --- documents -------------------------------------------------------------

def documents():
    return load(DOCUMENTS, [])


# --- tests (your reviews) --------------------------------------------------

def tests():
    return load(TESTS, {})


def save_test(doc_id, expected, verdict, note=""):
    """verdict is "ai_was_right" or "corrected"."""
    all_tests = tests()
    all_tests[doc_id] = {
        "expected": expected,
        "verdict": verdict,
        "note": note,
        "reviewed_at": now(),
    }
    save(TESTS, all_tests)


# --- instructions ----------------------------------------------------------

def instructions():
    versions = load(INSTRUCTIONS)
    if not versions:
        versions = [{"version": 1, "text": FIRST_INSTRUCTIONS, "created": now()}]
        save(INSTRUCTIONS, versions)
    return versions


def add_instructions(text):
    versions = instructions()
    version = versions[-1]["version"] + 1
    versions.append({"version": version, "text": text, "created": now()})
    save(INSTRUCTIONS, versions)
    return version


# --- runs ------------------------------------------------------------------

def runs():
    """All runs, oldest first."""
    if not RUNS.exists():
        return []
    return [load(path) for path in sorted(RUNS.glob("run-*.json"))]


def save_run(model, instructions_version, answers):
    number = len(runs()) + 1
    run = {
        "id": f"run-{number:03d}",
        "created": now(),
        "model": model,
        "instructions_version": instructions_version,
        "answers": answers,
    }
    save(RUNS / f"{run['id']}.json", run)
    return run


def add_answers(run, answers):
    """Puts new answers into a saved run (used when retrying notes that got none)."""
    run["answers"].update(answers)
    save(RUNS / f"{run['id']}.json", run)
