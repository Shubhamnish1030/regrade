"""Drives the web page without a browser: run, review, run again, compare."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from oyi import store
from oyi.make_documents import make_all

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def fill_notes():
    documents, truth = make_all()
    store.save(store.DOCUMENTS, documents)
    store.save(store.DEMO_TRUTH, truth)
    return truth


def open_page(name):
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.sidebar.radio[0].set_value(name).run()
    assert not app.exception, app.exception
    return app


def click(app, label):
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception, app.exception
    return app


def test_whole_loop():
    truth = fill_notes()

    # Step 1: a run with the basic practice AI.
    app = open_page("1. Run the AI")
    click(app, "Run")
    assert store.runs()[0]["model"] == "practice-ai-basic"
    assert len(store.runs()[0]["answers"]) == 50

    # Step 2: review note-001 by hand. The AI missed the stopped medicine.
    app = open_page("2. Review answers")
    stopped = next(t for t in app.text_input if t.label == "Stopped medicines")
    assert stopped.value == ""
    current = next(t for t in app.text_input if t.label == "Current medicines")
    current.set_value("prednisone")
    stopped.set_value("Levothyroxine")
    click(app, "Save as a test")
    saved = store.tests()["note-001"]
    assert saved["verdict"] == "corrected"
    assert saved["expected"] == truth["note-001"]

    # A bad follow-up value is refused, nothing is saved.
    days = next(t for t in app.text_input if t.label == "Follow-up (days)")
    days.set_value("two weeks")
    click(app, "Save as a test")
    assert len(store.tests()) == 1

    # Demo reviews fill the first 20 notes without overwriting mine.
    click(app, "Load demo reviews")
    assert len(store.tests()) == 20
    assert store.tests()["note-001"]["verdict"] == "corrected"

    # Second run with the improved practice AI.
    app = open_page("1. Run the AI")
    app.selectbox[0].set_value("practice-ai-improved").run()
    click(app, "Run")
    assert len(store.runs()) == 2

    # Step 3: the comparison shows an improvement and no regressions.
    app = open_page("3. Results")
    metrics = {m.label: m.value for m in app.metric}
    assert int(metrics["Fixed"]) > 0
    assert metrics["Newly broken"] == "0"

    # Step 4: saving changed instructions makes version 2; unchanged does not.
    app = open_page("4. Instructions")
    click(app, "Save as new version")
    assert len(store.instructions()) == 1
    app.text_area[0].set_value("Family members' medicines do not count.").run()
    click(app, "Save as new version")
    assert store.instructions()[-1]["version"] == 2


def test_claude_run_without_sign_in_saves_nothing(monkeypatch, tmp_path):
    fill_notes()
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # no saved sign-in either
    app = open_page("1. Run the AI")
    app.selectbox[0].set_value("claude-opus-5-6").run()
    click(app, "Run")
    assert any("Run stopped" in e.value for e in app.error)
    assert store.runs() == []
