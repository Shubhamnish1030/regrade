from oyi import extractors, grading, store
from oyi.make_documents import make_all

DOCUMENTS, TRUTH = make_all()
TESTS = {doc_id: {"expected": answer} for doc_id, answer in TRUTH.items()}


def run_of(model):
    return {"answers": extractors.run(model, "", DOCUMENTS)}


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
    assert grading.wrong_fields(answer, expected) == []


def test_grading_names_the_wrong_fields():
    expected = {"current_medications": ["aspirin"], "stopped_medications": ["metformin"],
                "allergies": [], "follow_up_days": None}
    answer = {"current_medications": ["aspirin", "metformin"], "stopped_medications": [],
              "allergies": [], "follow_up_days": None}
    assert grading.wrong_fields(answer, expected) == ["current_medications", "stopped_medications"]
    assert grading.wrong_fields({"error": "boom"}, expected) == grading.FIELDS


def test_improved_practice_ai_beats_basic_but_is_not_perfect():
    basic = grading.score(run_of("practice-ai-basic"), TESTS)
    improved = grading.score(run_of("practice-ai-improved"), TESTS)
    assert basic["total"] == improved["total"] == 50
    assert basic["percent"] < improved["percent"] < 100


def test_compare_sorts_every_test_into_one_group():
    change = grading.compare(run_of("practice-ai-basic"), run_of("practice-ai-improved"), TESTS)
    assert sum(len(group) for group in change.values()) == 50
    assert change["fixed"] and not change["broke"]


def test_unanswered_notes_are_listed_and_can_be_filled_in():
    run = store.save_run("m", 1, {"note-001": TRUTH["note-001"], "note-002": {"error": "rate limit"}})
    assert grading.unanswered(run) == ["note-002"]
    store.add_answers(run, {"note-002": TRUTH["note-002"]})
    assert grading.unanswered(store.runs()[0]) == []


def test_store_round_trip():
    store.save_test("note-001", TRUTH["note-001"], "corrected", "stopped, not current")
    assert store.tests()["note-001"]["expected"] == TRUTH["note-001"]
    assert store.instructions()[0]["version"] == 1
    assert store.add_instructions("be careful") == 2
    run = store.save_run("practice-ai-basic", 1, {"note-001": TRUTH["note-001"]})
    assert run["id"] == "run-001"
    assert store.runs()[0]["answers"] == run["answers"]
