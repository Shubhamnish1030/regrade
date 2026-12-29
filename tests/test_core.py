from oyi import extractors, grading, store
from oyi.make_documents import FIELDS, make_all

DOCUMENTS, TRUTH = make_all()
TESTS = {doc_id: {"expected": answer} for doc_id, answer in TRUTH.items()}


def run_of(model):
    return {"answers": extractors.run(model, "", DOCUMENTS, FIELDS)}


def test_documents_are_repeatable():
    assert make_all() == (DOCUMENTS, TRUTH)
    assert len(DOCUMENTS) == 50


def test_truth_never_lists_a_medicine_twice():
    for answer in TRUTH.values():
        taken = answer["current_medications"] + answer["stopped_medications"]
        assert len(taken) == len(set(taken))
        assert not set(answer["allergies"]) & set(taken)


def test_grading_ignores_case_order_and_spaces():
    expected = {"current_medications": ["aspirin", "metformin"], "stopped_medications": [],
                "allergies": [], "follow_up_days": 14}
    answer = {"current_medications": [" Metformin", "ASPIRIN"], "stopped_medications": [],
              "allergies": [], "follow_up_days": 14}
    assert grading.wrong_fields(answer, expected, FIELDS) == []


def test_grading_names_the_wrong_fields():
    expected = {"current_medications": ["aspirin"], "stopped_medications": ["metformin"],
                "allergies": [], "follow_up_days": None}
    answer = {"current_medications": ["aspirin", "metformin"], "stopped_medications": [],
              "allergies": [], "follow_up_days": None}
    assert grading.wrong_fields(answer, expected, FIELDS) == ["current_medications", "stopped_medications"]
    assert grading.wrong_fields({"error": "boom"}, expected, FIELDS) == [f["key"] for f in FIELDS]


def test_text_and_number_fields():
    fields = [{"key": "supplier", "label": "Supplier", "type": "text"},
              {"key": "total", "label": "Total", "type": "number"}]
    expected = {"supplier": "Acme Tools Ltd", "total": 1200}
    assert grading.wrong_fields({"supplier": "  acme   tools ltd ", "total": 1200}, expected, fields) == []
    assert grading.wrong_fields({"supplier": "Acme", "total": 1200}, expected, fields) == ["supplier"]
    assert grading.wrong_fields({"supplier": "Acme Tools Ltd", "total": None}, expected, fields) == ["total"]
    # Saved tests keep the text's case; an empty text is stored as nothing.
    assert grading.clean({"supplier": " Acme  Tools ", "total": 5}, fields) == {"supplier": "Acme Tools", "total": 5}
    assert grading.clean({"supplier": "", "total": True}, fields) == {"supplier": None, "total": None}


def test_schema_and_shape_follow_the_fields():
    fields = [{"key": "tags", "label": "Tags", "type": "list", "description": "Topics."},
              {"key": "author", "label": "Author", "type": "text", "description": ""},
              {"key": "pages", "label": "Pages", "type": "number", "description": ""}]
    schema = extractors.schema_for(fields)
    assert schema["required"] == ["tags", "author", "pages"] and schema["additionalProperties"] is False
    assert schema["properties"]["tags"]["type"] == "array"
    good = {"tags": ["a"], "author": None, "pages": 3, "extra": "dropped"}
    assert extractors.check_shape(good, fields) == {"tags": ["a"], "author": None, "pages": 3}
    for bad in [{"tags": "a", "author": None, "pages": 3}, {"tags": [], "author": 7, "pages": 3},
                {"tags": [], "author": None, "pages": "3"}, {"tags": [], "author": None, "pages": True}, []]:
        try:
            extractors.check_shape(bad, fields)
        except ValueError:
            continue
        raise AssertionError(f"accepted a bad answer: {bad}")


def test_improved_practice_ai_beats_basic_but_is_not_perfect():
    basic = grading.score(run_of("practice-ai-basic"), TESTS, FIELDS)
    improved = grading.score(run_of("practice-ai-improved"), TESTS, FIELDS)
    assert basic["total"] == improved["total"] == 50
    assert basic["percent"] < improved["percent"] < 100


def test_compare_sorts_every_test_into_one_group():
    change = grading.compare(run_of("practice-ai-basic"), run_of("practice-ai-improved"), TESTS, FIELDS)
    assert sum(len(group) for group in change.values()) == 50
    assert change["fixed"] and not change["broke"]


def test_projects_keep_their_data_apart(clinic):
    other = store.create_project("Supplier invoices!", "Read the invoice.", [
        {"label": "Supplier", "type": "text"}, {"label": "Total", "type": "number"}, {"label": "Total", "type": "number"}])
    assert other["id"] == "supplier-invoices" and [f["key"] for f in other["fields"]] == ["supplier", "total", "total_2"]
    assert store.create_project("Supplier invoices", "x", [{"label": "A", "type": "text"}])["id"] == "supplier-invoices-2"
    assert store.add_documents(other["id"], [{"name": "a.txt", "text": "one"}, {"text": "two"}]) == 2
    assert [d["id"] for d in store.documents(other["id"])] == ["doc-001", "doc-002"]
    assert len(store.documents(clinic)) == 50
    assert store.instructions(other["id"])[0]["text"] == "Read the invoice."
    assert [p["id"] for p in store.projects()] == ["clinic-notes", "supplier-invoices", "supplier-invoices-2"]


def test_unanswered_documents_are_listed_and_can_be_filled_in(clinic):
    run = store.save_run(clinic, "m", 1, {"note-001": TRUTH["note-001"], "note-002": {"error": "rate limit"}})
    assert grading.unanswered(run) == ["note-002"]
    store.add_answers(clinic, run, {"note-002": TRUTH["note-002"]})
    assert grading.unanswered(store.runs(clinic)[0]) == []


def test_store_round_trip(clinic):
    store.save_test(clinic, "note-001", TRUTH["note-001"], "corrected", "stopped, not current")
    assert store.tests(clinic)["note-001"]["expected"] == TRUTH["note-001"]
    assert store.instructions(clinic)[0]["version"] == 1
    assert store.add_instructions(clinic, "be careful") == 2
    run = store.save_run(clinic, "practice-ai-basic", 1, {"note-001": TRUTH["note-001"]})
    assert run["id"] == "run-001"
    assert store.runs(clinic)[0]["answers"] == run["answers"]
