# Regrade

[![tests](https://github.com/Shubhamnish1030/regrade/actions/workflows/tests.yml/badge.svg)](https://github.com/Shubhamnish1030/regrade/actions/workflows/tests.yml)

**Turn an AI's mistakes into tests, then prove each change made it better.**

Website: https://shubhamnish1030.github.io/regrade/

Companies change their AI all the time: a new model, a new instruction, a cheaper
provider. Most cannot say whether the change helped or quietly broke something.
Regrade keeps every answer a person has approved as a permanent test. After any
change you run the tests again and see exactly which cases were fixed, which
broke, and which are still wrong.

The tests belong to you, not to the AI provider. When a better or cheaper model
comes out, you run the same tests on it and switch with evidence.

![Results page comparing two runs](docs/results.png)

## A real result

The task: read a clinic note and pull out current medicines, stopped medicines,
allergies and days until follow-up. All four must match for a note to count.

| Run | Model | Instructions | Correct (of 50) |
|---|---|---|---|
| run-001 | `gpt-oss-120b` | version 1 | 50 |
| run-002 | `gpt-oss-20b` | version 1 | 41 |
| run-003 | `qwen3.8-27b` | version 1 | 49 |
| run-004 | `gpt-oss-20b` | version 2 | 49 |

What the tests showed:

- **The small model had one repeated mistake.** In 8 of its 9 failures it wrote
  `3` for "follow up in 3 weeks" instead of 21 days.
- **Two added rules fixed all 9.** Version 2 of the instructions says how to
  convert weeks and months to days, and how to treat a switched medicine.
- **Nothing else got worse.** The one note run-004 still misses got no answer at
  all, because the provider's daily rate limit was reached. Regrade shows that
  as "No answer" and lets you retry it.
- **The small model with good instructions matched the mid-size one**, and came
  within one note of the largest.

These runs are in `data/runs/`, so you can open the app and inspect each case.

Limits of this result: the 50 notes are made up by a script and follow a small
set of sentence patterns, so real clinical notes would be much harder. The tests
here come from the script's own answer key, not from human review.

## How it works

```
documents → the AI → answers saved as a run
                          ↓
            a person reviews → approved answers saved as tests
                          ↓
          every run is graded on the tests → compare any two runs
```

1. **Run the AI** on all the notes. Each run is saved.
2. **Review answers.** Fix what the AI got wrong and save. That note is now a test.
3. **Results.** Compare two runs: fixed, newly broken, still wrong.
4. **Instructions.** Add a rule for a repeated mistake, save a new version, run again.

![Review page: the note, the AI's answer and the form](docs/review.png)

The AI is a plug. Anything that takes a note and returns the four facts fits:

| Models | What they are | Needs |
|---|---|---|
| `practice-ai-basic`, `practice-ai-improved` | Hand-written rules, not a real model. They ignore the instructions. | Nothing |
| `groq/openai/gpt-oss-120b`, `groq/openai/gpt-oss-20b`, `groq/qwen/qwen3.8-27b` | Open models, run on Groq's servers | `GROQ_API_KEY` |
| `claude-opus-5-6`, `claude-sonnet-5-6`, `claude-haiku-5-5` | Claude models through the Anthropic API. Written but not yet run. | Anthropic sign-in |

## Run it

```bash
git clone https://github.com/Shubhamnish1030/regrade.git
cd regrade
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python server.py
```

Then open http://localhost:8000. The practice models work straight away.

For the Groq models, put your key in a file named `.env` in this folder. That
file is never uploaded to GitHub.

```
GROQ_API_KEY=your-key-here
```

For Claude:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

This needs a Claude Console account, which is separate from claude.ai.
Claude Opus 5.6 needs 30-day data retention on the account.

## Files

```
server.py               the web server (FastAPI)
web/                    the pages: plain HTML, CSS and JavaScript
docs/                   the public website
oyi/make_documents.py   makes the 50 practice notes and their answer key
oyi/extractors.py       the AIs: practice rules, Groq and Claude
oyi/grading.py          compares an answer with the approved answer
oyi/store.py            reads and writes the JSON files in data/
data/                   notes, tests, instruction versions, runs
tests/                  automatic checks: .venv/bin/python -m pytest
```

The tests drive the server through the whole loop: run, review, run again, compare.

## Not built yet

- Uploading your own documents and choosing your own fields.
- Training a model on the corrections, not only improving its instructions.
- Real documents. Everything here is made-up practice data.
- Logins and more than one reviewer.

## Background

Built as an answer to Y Combinator's Winter 2027 request for startups
"Own Your Intelligence": companies should own the tests and data that make their
AI good, and carry them from one model to the next.

## Licence

MIT. See [LICENSE](LICENSE).
