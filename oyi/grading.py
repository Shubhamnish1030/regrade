"""Checks an AI answer against the answer a person approved."""

LIST_FIELDS = ["current_medications", "stopped_medications", "allergies"]
FIELDS = LIST_FIELDS + ["follow_up_days"]

LABELS = {
    "current_medications": "Current medicines",
    "stopped_medications": "Stopped medicines",
    "allergies": "Allergies",
    "follow_up_days": "Follow-up (days)",
}


def clean(answer):
    """Puts an answer in one standard form, so "Metformin " equals "metformin"."""
    cleaned = {}
    for field in LIST_FIELDS:
        cleaned[field] = sorted({str(item).strip().lower() for item in answer.get(field) or [] if str(item).strip()})
    cleaned["follow_up_days"] = answer.get("follow_up_days")
    return cleaned


def wrong_fields(answer, expected):
    """Names of the fields the AI got wrong. An answer that failed counts as all wrong."""
    if not answer or "error" in answer:
        return FIELDS[:]
    got, want = clean(answer), clean(expected)
    return [field for field in FIELDS if got[field] != want[field]]


def unanswered(run):
    """Ids of notes where the AI gave no answer at all (for example, a rate limit)."""
    return sorted(d for d, a in run["answers"].items() if not a or "error" in a)


def score(run, tests):
    """Grades one run on every test. A note passes only if all four fields match."""
    passed, failed = [], {}
    for doc_id, test in tests.items():
        if doc_id not in run["answers"]:
            continue
        wrong = wrong_fields(run["answers"][doc_id], test["expected"])
        if wrong:
            failed[doc_id] = wrong
        else:
            passed.append(doc_id)
    total = len(passed) + len(failed)
    return {
        "passed": passed,
        "failed": failed,
        "total": total,
        "percent": round(100 * len(passed) / total) if total else None,
    }


def compare(before, after, tests):
    """What changed between two runs, on the tests both of them answered."""
    a, b = score(before, tests), score(after, tests)
    both = (set(a["passed"]) | set(a["failed"])) & (set(b["passed"]) | set(b["failed"]))
    return {
        "fixed": sorted(d for d in both if d in a["failed"] and d in b["passed"]),
        "broke": sorted(d for d in both if d in a["passed"] and d in b["failed"]),
        "still_wrong": sorted(d for d in both if d in a["failed"] and d in b["failed"]),
        "still_right": sorted(d for d in both if d in a["passed"] and d in b["passed"]),
    }
