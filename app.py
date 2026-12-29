"""Regrade (beta): turn an AI's mistakes into tests.

Start it with:  .venv/bin/streamlit run app.py
"""

import streamlit as st

from oyi import extractors, grading, store

st.set_page_config(page_title="Regrade", layout="wide")

documents = store.documents()
tests = store.tests()
runs = store.runs()
doc_text = {doc["id"]: doc["text"] for doc in documents}


def run_label(run):
    result = grading.score(run, tests)
    mark = "not graded yet" if result["percent"] is None else f"{result['percent']}%"
    return f"{run['id']} · {run['model']} · instructions v{run['instructions_version']} · {mark}"


def show_answer(answer, wrong=()):
    """Shows the four facts. Fields listed in `wrong` are marked."""
    if not answer or "error" in answer:
        st.error(f"The AI gave no answer: {(answer or {}).get('error', 'missing')}")
        return
    for field in grading.FIELDS:
        value = answer.get(field)
        text = ", ".join(value) if isinstance(value, list) else value
        shown = "none" if text in ("", None) else text
        flag = " ❌" if field in wrong else ""
        st.markdown(f"**{grading.LABELS[field]}:** {shown}{flag}")


def as_list(text):
    return [part.strip().lower() for part in text.split(",") if part.strip()]


# --- sidebar ---------------------------------------------------------------

st.sidebar.title("Regrade")
st.sidebar.caption("Turn an AI's mistakes into tests. Beta: all notes are made-up practice data.")
STEPS = ["1. Run the AI", "2. Review answers", "3. Results", "4. Instructions"]
# A link such as http://localhost:8501/?step=3 opens that step directly.
linked = st.query_params.get("step", "1")
page = st.sidebar.radio("Step", STEPS, index=int(linked) - 1 if linked in ("1", "2", "3", "4") else 0)
st.sidebar.divider()
st.sidebar.metric("Notes", len(documents))
st.sidebar.metric("Tests (reviewed notes)", len(tests))
st.sidebar.metric("Runs", len(runs))

if not documents:
    st.error("No notes found. Run:  .venv/bin/python -m oyi.make_documents")
    st.stop()


# --- 1. run ----------------------------------------------------------------

if page == "1. Run the AI":
    st.header("1. Run the AI on all notes")
    st.write("The AI reads every note and pulls out four facts. Each run is saved, so you can compare runs later.")

    versions = store.instructions()
    model = st.selectbox("AI model", extractors.MODELS)
    version = st.selectbox(
        "Instructions", [v["version"] for v in versions],
        index=len(versions) - 1, format_func=lambda v: f"version {v}",
    )
    if model in extractors.PRACTICE_MODELS:
        st.info("The practice AI is a set of simple rules, not a real model. It is free, needs no account, "
                "and ignores the instructions. Use it to try the steps.")
    elif model in extractors.GROQ_MODELS:
        st.info(f"An open model, run on Groq's servers. This sends all {len(documents)} notes to Groq "
                "using your Groq key, and counts against your Groq limits.")
    else:
        st.warning(f"This sends all {len(documents)} notes to the Claude API and is billed to your "
                   "Claude Console account. You must be signed in first (see the README).")

    if st.button("Run", type="primary"):
        bar = st.progress(0.0)
        text = next(v["text"] for v in versions if v["version"] == version)
        try:
            answers = extractors.run(model, text, documents, lambda done, total: bar.progress(done / total))
        except extractors.RunStopped as stopped:
            st.error(f"Run stopped, nothing was saved. {stopped}")
            st.stop()
        failed = [a["error"] for a in answers.values() if "error" in a]
        if len(failed) > len(answers) / 2:
            st.error(f"Run stopped, nothing was saved. {len(failed)} of {len(answers)} notes got no answer. "
                     f"First problem: {failed[0]}")
            st.stop()
        run = store.save_run(model, version, answers)
        st.success(f"Saved {run['id']}." + (f" {len(failed)} notes got no answer; you can retry them below." if failed else ""))
        result = grading.score(run, tests)
        if result["percent"] is None:
            st.write("No tests yet. Go to **2. Review answers** to check the AI's work.")
        else:
            st.metric("Score on your tests", f"{result['percent']}%", f"{len(result['passed'])} of {result['total']} correct", delta_color="off")


    # Notes that got no answer (for example, a rate limit) can be tried again.
    for run in store.runs():
        missing = grading.unanswered(run)
        if missing and st.button(f"Retry {len(missing)} unanswered notes in {run['id']} ({run['model']})"):
            text = next(v["text"] for v in versions if v["version"] == run["instructions_version"])
            try:
                again = extractors.run(run["model"], text, [d for d in documents if d["id"] in missing])
            except extractors.RunStopped as stopped:
                st.error(f"Retry stopped, nothing changed. {stopped}")
                st.stop()
            store.add_answers(run, {d: a for d, a in again.items() if "error" not in a})
            left = len(grading.unanswered(run))
            st.success(f"{len(missing) - left} notes now have an answer." + (f" {left} still have none." if left else ""))


# --- 2. review -------------------------------------------------------------

elif page == "2. Review answers":
    st.header("2. Review the AI's answers")
    if not runs:
        st.info("Run the AI first (step 1).")
        st.stop()
    st.write("Read the note, then check the AI's answer. What you approve becomes a permanent test.")

    run = st.selectbox("Answers from", runs[::-1], format_func=run_label)
    only_new = st.checkbox("Only notes I have not reviewed", value=True)
    todo = [d["id"] for d in documents if not (only_new and d["id"] in tests)]

    with st.expander("Just want to see it work? Load 20 demo reviews"):
        st.write("Fills in the right answers for the first 20 notes, so you can skip to Results. "
                 "Reviewing them yourself teaches you more.")
        if st.button("Load demo reviews"):
            truth = store.load(store.DEMO_TRUTH, {})
            for doc in documents[:20]:
                if doc["id"] not in tests:
                    store.save_test(doc["id"], truth[doc["id"]], "demo", "loaded from demo answers")
            st.rerun()

    if not todo:
        st.success("Every note is reviewed. Go to **3. Results**.")
        st.stop()

    doc_id = st.selectbox(f"Note ({len(todo)} to go)", todo)
    answer = run["answers"].get(doc_id, {})
    usable = bool(answer) and "error" not in answer
    start = tests[doc_id]["expected"] if doc_id in tests else (grading.clean(answer) if usable else {})

    left, right = st.columns(2)
    with left:
        st.subheader("The note")
        st.text(doc_text[doc_id])
    with right:
        st.subheader("The AI's answer")
        show_answer(answer)

    st.subheader("The right answer")
    with st.form(f"review-{doc_id}-{run['id']}"):
        st.caption("Change anything the AI got wrong. Separate names with commas. Leave follow-up empty if there is none.")
        current = st.text_input(grading.LABELS["current_medications"], ", ".join(start.get("current_medications", [])))
        stopped = st.text_input(grading.LABELS["stopped_medications"], ", ".join(start.get("stopped_medications", [])))
        allergies = st.text_input(grading.LABELS["allergies"], ", ".join(start.get("allergies", [])))
        days = st.text_input(grading.LABELS["follow_up_days"], "" if start.get("follow_up_days") is None else str(start["follow_up_days"]))
        note = st.text_input("What did the AI get wrong? (optional)", tests.get(doc_id, {}).get("note", ""))
        if st.form_submit_button("Save as a test", type="primary"):
            if days.strip() and not days.strip().isdigit():
                st.error("Follow-up must be a whole number of days, or empty.")
            else:
                expected = {
                    "current_medications": as_list(current),
                    "stopped_medications": as_list(stopped),
                    "allergies": as_list(allergies),
                    "follow_up_days": int(days) if days.strip() else None,
                }
                was_right = usable and not grading.wrong_fields(answer, expected)
                store.save_test(doc_id, grading.clean(expected), "ai_was_right" if was_right else "corrected", note)
                st.rerun()


# --- 3. results ------------------------------------------------------------

elif page == "3. Results":
    st.header("3. Results")
    if not runs or not tests:
        st.info("You need at least one run (step 1) and one reviewed note (step 2).")
        st.stop()
    st.write(f"Every run, graded on your {len(tests)} tests. A note counts as correct only if all four facts match.")

    rows = []
    for run in runs:
        result = grading.score(run, tests)
        rows.append({
            "Run": run["id"], "When": run["created"], "Model": run["model"],
            "Instructions": f"v{run['instructions_version']}",
            "Correct": f"{len(result['passed'])} of {result['total']}",
            "No answer": len(grading.unanswered(run)),
            "Score %": result["percent"],
        })
    st.dataframe(rows, hide_index=True, width="stretch")

    st.subheader("Compare two runs")
    if len(runs) < 2:
        st.info("Do a second run to compare.")
        st.stop()
    col_a, col_b = st.columns(2)
    # Start with the previous run of the same model, which is the fairest "before".
    same_model = [i for i, r in enumerate(runs[:-1]) if r["model"] == runs[-1]["model"]]
    before = col_a.selectbox("Before", runs, index=same_model[-1] if same_model else len(runs) - 2, format_func=run_label)
    after = col_b.selectbox("After", runs, index=len(runs) - 1, format_func=run_label)
    change = grading.compare(before, after, tests)

    a, b = grading.score(before, tests), grading.score(after, tests)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Score", f"{b['percent']}%", f"{b['percent'] - a['percent']} points")
    m2.metric("Fixed", len(change["fixed"]))
    m3.metric("Newly broken", len(change["broke"]))
    m4.metric("Still wrong", len(change["still_wrong"]))

    groups = [("Newly broken", "broke"), ("Still wrong", "still_wrong"), ("Fixed", "fixed")]
    for title, key in groups:
        if not change[key]:
            continue
        st.markdown(f"**{title}**")
        for doc_id in change[key]:
            with st.expander(doc_id + (f" · {tests[doc_id]['note']}" if tests[doc_id].get("note") else "")):
                st.text(doc_text[doc_id])
                c1, c2, c3 = st.columns(3)
                with c1:
                    st.caption("Right answer")
                    show_answer(tests[doc_id]["expected"])
                with c2:
                    st.caption(f"Before ({before['id']})")
                    show_answer(before["answers"][doc_id], a["failed"].get(doc_id, ()))
                with c3:
                    st.caption(f"After ({after['id']})")
                    show_answer(after["answers"][doc_id], b["failed"].get(doc_id, ()))


# --- 4. instructions -------------------------------------------------------

elif page == "4. Instructions":
    st.header("4. Instructions for the AI")
    st.write("This is what the AI is told before it reads a note. When you see a repeated mistake in Results, "
             "add a rule here, save a new version, and run again. Old versions are kept.")
    st.caption("The practice AI ignores these. They only change what Claude does.")

    versions = store.instructions()
    text = st.text_area(f"New version (starts from version {versions[-1]['version']})", versions[-1]["text"], height=220)
    if st.button("Save as new version", type="primary"):
        if text.strip() == versions[-1]["text"].strip():
            st.warning("Nothing changed, so no new version was saved.")
        else:
            st.success(f"Saved version {store.add_instructions(text.strip())}.")

    st.subheader("All versions")
    for v in versions[::-1]:
        with st.expander(f"version {v['version']} · {v['created']}"):
            st.text(v["text"])
