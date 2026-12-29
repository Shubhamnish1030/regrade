"""Reads and writes the app's data. Everything is a plain JSON file.

Each project has its own folder in data/projects/:

project.json       its name, the task, and the fields the AI must pull out
documents.json     the documents the AI reads
tests.json         your reviews: for each document, the answer a person approved
instructions.json  every version of the instructions given to the AI
runs/              one file per run, holding the AI's answers
demo_truth.json    only in the clinic-notes demo: the right answers
"""

import json
import re
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
PROJECTS = DATA / "projects"

FIELD_TYPES = ["list", "text", "number"]


def load(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2))


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def slug(text):
    """ "Invoice checks!" becomes "invoice-checks": safe for a folder name or a field key."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# --- projects --------------------------------------------------------------

def folder(project_id):
    return PROJECTS / project_id


def projects():
    """All projects, oldest first."""
    if not PROJECTS.exists():
        return []
    found = [load(path) for path in PROJECTS.glob("*/project.json")]
    return sorted(found, key=lambda p: (p["created"], p["id"]))


def project(project_id):
    return load(folder(project_id) / "project.json")


def create_project(name, task, fields, practice=False, project_id=None):
    """fields is a list of {"label", "type", "description"}. Returns the new project."""
    base = project_id or slug(name) or "project"
    project_id, number = base, 2
    while folder(project_id).exists() and (folder(project_id) / "project.json").exists():
        project_id, number = f"{base}-{number}", number + 1

    made, used = [], set()
    for field in fields:
        key = field.get("key") or slug(field["label"]).replace("-", "_") or "field"
        while key in used:
            key += "_2"
        used.add(key)
        made.append({
            "key": key,
            "label": field["label"].strip(),
            "type": field["type"],
            "description": (field.get("description") or "").strip(),
        })

    new = {"id": project_id, "name": name.strip(), "created": now(), "task": task.strip(),
           "fields": made, "practice": practice}
    save(folder(project_id) / "project.json", new)
    return new


# --- documents -------------------------------------------------------------

def documents(project_id):
    return load(folder(project_id) / "documents.json", [])


def add_documents(project_id, new):
    """new is a list of {"name", "text"}. Each gets the next free id, such as doc-007."""
    existing = documents(project_id)
    for number, doc in enumerate(new, start=len(existing) + 1):
        existing.append({"id": f"doc-{number:03d}", "name": doc.get("name", ""), "text": doc["text"]})
    save(folder(project_id) / "documents.json", existing)
    return len(new)


def demo_truth(project_id):
    return load(folder(project_id) / "demo_truth.json", {})


# --- tests (your reviews) --------------------------------------------------

def tests(project_id):
    return load(folder(project_id) / "tests.json", {})


def save_test(project_id, doc_id, expected, verdict, note=""):
    """verdict is "ai_was_right", "corrected" or "answer_key"."""
    all_tests = tests(project_id)
    all_tests[doc_id] = {"expected": expected, "verdict": verdict, "note": note, "reviewed_at": now()}
    save(folder(project_id) / "tests.json", all_tests)


# --- instructions ----------------------------------------------------------

def instructions(project_id):
    """Version 1 is the task written when the project was made."""
    path = folder(project_id) / "instructions.json"
    versions = load(path)
    if not versions:
        versions = [{"version": 1, "text": project(project_id)["task"], "created": now()}]
        save(path, versions)
    return versions


def add_instructions(project_id, text):
    versions = instructions(project_id)
    version = versions[-1]["version"] + 1
    versions.append({"version": version, "text": text, "created": now()})
    save(folder(project_id) / "instructions.json", versions)
    return version


# --- runs ------------------------------------------------------------------

def runs(project_id):
    """All runs, oldest first."""
    return [load(path) for path in sorted((folder(project_id) / "runs").glob("run-*.json"))]


def save_run(project_id, model, instructions_version, answers):
    number = len(runs(project_id)) + 1
    run = {"id": f"run-{number:03d}", "created": now(), "model": model,
           "instructions_version": instructions_version, "answers": answers}
    save(folder(project_id) / "runs" / f"{run['id']}.json", run)
    return run


def add_answers(project_id, run, answers):
    """Puts new answers into a saved run (used when retrying documents that got none)."""
    run["answers"].update(answers)
    save(folder(project_id) / "runs" / f"{run['id']}.json", run)
