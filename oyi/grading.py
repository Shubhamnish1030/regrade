"""Checks an AI answer against the answer a person approved.

A project's fields say what an answer looks like. Each field has a type:
- "list":   several names, such as medicines. Order and case do not matter.
- "text":   one piece of text. Case and extra spaces do not matter.
- "number": a whole number, or nothing.
"""


def clean(answer, fields, for_compare=False):
    """Puts an answer in one standard form, so "Metformin " equals "metformin".

    With for_compare, text is also lowercased. Without it, text keeps its case,
    which is the form saved as a test.
    """
    cleaned = {}
    for field in fields:
        value = answer.get(field["key"])
        if field["type"] == "list":
            items = value if isinstance(value, list) else []
            cleaned[field["key"]] = sorted({str(item).strip().lower() for item in items if str(item).strip()})
        elif field["type"] == "number":
            cleaned[field["key"]] = value if isinstance(value, int) and not isinstance(value, bool) else None
        else:
            text = " ".join(str(value).split()) if value not in (None, "") else None
            cleaned[field["key"]] = text.lower() if (text and for_compare) else text
    return cleaned


def wrong_fields(answer, expected, fields):
    """Keys of the fields the AI got wrong. An answer that failed counts as all wrong."""
    if not answer or "error" in answer:
        return [field["key"] for field in fields]
    got, want = clean(answer, fields, True), clean(expected, fields, True)
    return [field["key"] for field in fields if got[field["key"]] != want[field["key"]]]


def unanswered(run):
    """Ids of documents where the AI gave no answer at all (for example, a rate limit)."""
    return sorted(d for d, a in run["answers"].items() if not a or "error" in a)


def score(run, tests, fields):
    """Grades one run on every test. A document passes only if every field matches."""
    passed, failed = [], {}
    for doc_id, test in tests.items():
        if doc_id not in run["answers"]:
            continue
        wrong = wrong_fields(run["answers"][doc_id], test["expected"], fields)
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


def compare(before, after, tests, fields):
    """What changed between two runs, on the tests both of them answered."""
    a, b = score(before, tests, fields), score(after, tests, fields)
    both = (set(a["passed"]) | set(a["failed"])) & (set(b["passed"]) | set(b["failed"]))
    return {
        "fixed": sorted(d for d in both if d in a["failed"] and d in b["passed"]),
        "broke": sorted(d for d in both if d in a["passed"] and d in b["failed"]),
        "still_wrong": sorted(d for d in both if d in a["failed"] and d in b["failed"]),
        "still_right": sorted(d for d in both if d in a["passed"] and d in b["passed"]),
    }
