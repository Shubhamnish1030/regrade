# Own Your Intelligence (beta)

Turn an AI's mistakes into tests, so you can prove it is getting better.

The AI reads a clinic note and pulls out four facts: current medicines, stopped
medicines, allergies, and days until the follow-up visit. You check its answers.
Every answer you approve becomes a permanent test. After each change to the AI,
you run the tests again and see what was fixed and what broke.

All 50 notes are made up by `oyi/make_documents.py`. There is no real patient data.

## Start it

```bash
cd ~/own-your-intelligence
.venv/bin/streamlit run app.py
```

Then open http://localhost:8501.

First time on a new machine:

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m oyi.make_documents
```

## The four steps

1. **Run the AI** on all 50 notes. Each run is saved.
2. **Review answers.** Read the note, fix what the AI got wrong, save. That note is now a test.
3. **Results.** Every run is graded on your tests. Compare two runs to see fixed, newly broken and still wrong notes.
4. **Instructions.** Add a rule for a mistake you keep seeing, save a new version, and run again.

A note counts as correct only when all four facts match. Upper and lower case,
order and extra spaces do not matter. In the practice notes, 1 week is 7 days
and 1 month is 30 days.

## Which AI

| Model | What it is | Cost |
|---|---|---|
| `practice-ai-basic`, `practice-ai-improved` | Simple hand-written rules, not a real model. They ignore the instructions. | Free, no account |
| `groq/openai/gpt-oss-120b`, `groq/openai/gpt-oss-20b`, `groq/qwen/qwen3.8-27b` | Real open models, run on Groq's servers | Uses your Groq key and limits |
| `claude-opus-5-6`, `claude-sonnet-5-6`, `claude-haiku-5-5` | Real Claude models through the Anthropic API | Billed per run |

To use the Groq models, put your key in a file named `.env` in this folder:

```
GROQ_API_KEY=your-key-here
```

The `.env` file is never uploaded to GitHub.

To use Claude, sign in once:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

This needs a Claude Console account, which is separate from claude.ai.
Claude Opus 5.6 needs 30-day data retention on the account.

## Files

```
app.py                  the web page
oyi/make_documents.py   makes the 50 practice notes
oyi/extractors.py       the AIs: practice rules, Groq and Claude
oyi/grading.py          compares an answer with the approved answer
oyi/store.py            reads and writes the JSON files in data/
data/                   notes, your tests, instructions, runs
tests/                  automatic checks: .venv/bin/python -m pytest
```

## Not built yet

- Training your own model on the corrections (version 2).
- Uploading your own documents and choosing your own fields.
- Logins and more than one user.
