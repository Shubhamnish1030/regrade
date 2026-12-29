"""The "AI under test": something that reads a document and returns the project's fields.

Three kinds:
- Practice AI: small hand-written rules for the clinic-notes demo only. Needs
  no account, costs nothing, and makes real mistakes. It ignores the instructions.
- Groq: real open models (anyone can download and own these), run on Groq's
  servers. Needs GROQ_API_KEY.
- Claude: a real AI model, called through the Anthropic API. Costs money per run.
"""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from oyi.make_documents import ALLERGENS, DRUGS

PRACTICE_MODELS = ["practice-ai-basic", "practice-ai-improved"]
GROQ_MODELS = ["groq/openai/gpt-oss-120b", "groq/openai/gpt-oss-20b", "groq/qwen/qwen3.8-27b"]
CLAUDE_MODELS = ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"]

# Where to look for GROQ_API_KEY if it is not already set in the terminal.
KEY_FILES = [
    Path(__file__).resolve().parent.parent / ".env",
    Path.home() / "padho-ai-engineer" / ".env",
]

UNIT_DAYS = {"day": 1, "week": 7, "month": 30}


class RunStopped(Exception):
    """The whole run cannot continue (for example: not signed in)."""


def models_for(project):
    """The practice AI only knows the clinic-notes task."""
    return (PRACTICE_MODELS if project.get("practice") else []) + GROQ_MODELS + CLAUDE_MODELS


# --- Practice AI (clinic notes only) ---------------------------------------

def _found(words, text):
    return [w for w in words if re.search(rf"\b{w}\b", text.lower())]


def _last_duration(text):
    matches = re.findall(r"(\d+) (day|week|month)", text)
    return int(matches[-1][0]) * UNIT_DAYS[matches[-1][1]] if matches else None


def practice_basic(text):
    """Naive on purpose: every medicine it sees is 'current', nothing is 'stopped'."""
    allergies = re.findall(r"[Aa]llergic to (\w+)", text)
    listed = re.search(r"Allergies: ([^.]+)\.", text)
    if listed:
        allergies += [name.strip() for name in listed.group(1).split(",")]
    return {
        "current_medications": _found(DRUGS, text),
        "stopped_medications": [],
        "allergies": allergies,
        "follow_up_days": _last_duration(text),
    }


def practice_improved(text):
    """Reads one sentence at a time and looks for clue words."""
    current, stopped, allergies, follow_up = [], [], [], None
    for sentence in re.split(r"(?<=\.)\s+|\n", text):
        low = sentence.lower()
        if re.search(r"allerg", low):
            if not re.search(r"no known|denies", low):
                allergies += _found(ALLERGENS, sentence)
        elif re.search(r"stopped|discontinued|no longer", low):
            stopped += _found(DRUGS, sentence)
        elif re.search(r"mother|father|brother|sister|discussed starting|not prescribed", low):
            pass  # someone else's medicine, or one that was never started
        elif re.search(r"follow up|return in|recheck", low):
            follow_up = _last_duration(sentence)
        else:
            current += _found(DRUGS, sentence)
    return {
        "current_medications": current,
        "stopped_medications": stopped,
        "allergies": allergies,
        "follow_up_days": follow_up,
    }


# --- the shape of an answer ------------------------------------------------

def schema_for(fields):
    """The exact shape a model must answer in, built from the project's fields."""
    properties = {}
    for field in fields:
        about = field.get("description") or field["label"]
        if field["type"] == "list":
            properties[field["key"]] = {"type": "array", "items": {"type": "string"}, "description": about}
        elif field["type"] == "number":
            properties[field["key"]] = {"anyOf": [{"type": "integer"}, {"type": "null"}],
                                        "description": f"{about} A whole number, or null if there is none."}
        else:
            properties[field["key"]] = {"anyOf": [{"type": "string"}, {"type": "null"}],
                                        "description": f"{about} Null if there is none."}
    return {"type": "object", "properties": properties,
            "required": [field["key"] for field in fields], "additionalProperties": False}


def check_shape(answer, fields):
    """Makes sure a model's JSON has every field in the right type."""
    if not isinstance(answer, dict):
        raise ValueError("the answer is not a JSON object")
    for field in fields:
        value = answer.get(field["key"])
        if field["type"] == "list":
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError(f"{field['key']} is not a list of names")
        elif field["type"] == "number":
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
                raise ValueError(f"{field['key']} is not a whole number or null")
        elif value is not None and not isinstance(value, str):
            raise ValueError(f"{field['key']} is not text or null")
    return {field["key"]: answer.get(field["key"]) for field in fields}


def _in_parallel(one, documents, on_progress, workers):
    """Runs `one` on every document, a few at a time."""
    answers = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one, doc): doc["id"] for doc in documents}
        try:
            for done, future in enumerate(as_completed(futures), start=1):
                answers[futures[future]] = future.result()
                on_progress(done, len(documents))
        except RunStopped:
            pool.shutdown(cancel_futures=True)
            raise
    return answers


# --- Claude ----------------------------------------------------------------

def claude_extract(client, model, instructions, text, fields):
    request = dict(
        model=model,
        max_tokens=16000,
        system=instructions,
        messages=[{"role": "user", "content": f"<document>\n{text}\n</document>"}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema_for(fields)}},
    )
    if model == "claude-haiku-5-5":
        response = client.messages.create(**request)
    else:
        # If the model declines a document, the API retries it on a fallback model.
        response = client.beta.messages.create(
            **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
        )
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"no usable answer ({response.stop_reason})")
    answer_text = next(b.text for b in reversed(response.content) if b.type == "text")
    return check_shape(json.loads(answer_text), fields)


def _claude_run(model, instructions, documents, fields, on_progress):
    import anthropic

    try:
        client = anthropic.Anthropic()
    except anthropic.AnthropicError as error:
        raise RunStopped(f"Not signed in to the Claude API: {error}") from error

    def one(doc):
        try:
            return claude_extract(client, model, instructions, doc["text"], fields)
        except TypeError as error:  # the SDK raises this when it finds no sign-in at all
            raise RunStopped("You are not signed in to the Claude API.") from error
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
            raise RunStopped(f"The Claude API did not accept the sign-in: {error.message}") from error
        except anthropic.NotFoundError as error:
            raise RunStopped(f"The Claude API does not know this model: {error.message}") from error
        except anthropic.APIConnectionError as error:
            raise RunStopped("Could not reach the Claude API. Check the internet connection.") from error
        except anthropic.APIStatusError as error:
            return {"error": f"API error {error.status_code}: {error.message}"}
        except (RuntimeError, ValueError, StopIteration) as error:
            return {"error": str(error) or "no usable answer"}

    return _in_parallel(one, documents, on_progress, workers=4)


# --- Groq (open models) ----------------------------------------------------

def groq_key():
    """The Groq key from the terminal, or from a .env file. Never printed."""
    if os.environ.get("GROQ_API_KEY"):
        return os.environ["GROQ_API_KEY"]
    for path in KEY_FILES:
        if path.exists():
            for line in path.read_text().splitlines():
                name, _, value = line.partition("=")
                if name.strip() == "GROQ_API_KEY" and value.strip():
                    return value.strip().strip("\"'")
    return None


def groq_extract(client, model, instructions, text, fields):
    shape = json.dumps(schema_for(fields)["properties"], indent=2)
    response = client.chat.completions.create(
        model=model.removeprefix("groq/"),
        messages=[
            {"role": "system", "content": f"{instructions}\n\nAnswer with one JSON object with exactly these fields:\n{shape}"},
            {"role": "user", "content": f"<document>\n{text}\n</document>"},
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )
    return check_shape(json.loads(response.choices[0].message.content or ""), fields)


def _groq_run(model, instructions, documents, fields, on_progress):
    import groq

    key = groq_key()
    if not key:
        raise RunStopped("No GROQ_API_KEY found. Put it in a .env file in this folder.")
    client = groq.Groq(api_key=key, max_retries=6)

    def one(doc):
        try:
            return groq_extract(client, model, instructions, doc["text"], fields)
        except (groq.AuthenticationError, groq.PermissionDeniedError) as error:
            raise RunStopped(f"Groq did not accept the key: {error.message}") from error
        except groq.NotFoundError as error:
            raise RunStopped(f"Groq does not know this model: {error.message}") from error
        except groq.APIConnectionError as error:
            raise RunStopped("Could not reach Groq. Check the internet connection.") from error
        except groq.RateLimitError:
            return {"error": "Groq's rate limit was reached. Wait a while, then retry."}
        except groq.APIStatusError as error:
            return {"error": f"API error {error.status_code}: {error.message}"}
        except ValueError as error:  # includes JSON that could not be read
            return {"error": f"bad answer: {error}"}

    # One at a time: Groq's free plan allows only a few requests per minute.
    return _in_parallel(one, documents, on_progress, workers=1)


# --- one entry point -------------------------------------------------------

def run(model, instructions, documents, fields, on_progress=lambda done, total: None):
    """Runs one model over the documents. Returns {document id: answer}."""
    if model in PRACTICE_MODELS:
        extract = practice_basic if model == "practice-ai-basic" else practice_improved
        answers = {}
        for done, doc in enumerate(documents, start=1):
            answers[doc["id"]] = extract(doc["text"])
            on_progress(done, len(documents))
        return answers
    if model in GROQ_MODELS:
        return _groq_run(model, instructions, documents, fields, on_progress)
    return _claude_run(model, instructions, documents, fields, on_progress)
