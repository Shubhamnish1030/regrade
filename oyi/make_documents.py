"""Makes 50 made-up clinic notes for practice.

Every patient, medicine list and visit here is invented by this script.
Because the script builds each note itself, it also knows the right answer
for each one. Those answers go in demo_truth.json and are only used by the
tests and by the "load demo reviews" button.

The notes live in their own project, data/projects/clinic-notes/.

Run it with:  python -m oyi.make_documents
"""

import random

from oyi import store

DRUGS = [
    "metformin", "lisinopril", "atorvastatin", "amlodipine", "levothyroxine",
    "omeprazole", "sertraline", "warfarin", "losartan", "gabapentin",
    "prednisone", "albuterol", "amoxicillin", "ibuprofen", "aspirin",
    "penicillin", "codeine",
]
OTHER_ALLERGENS = ["latex", "peanuts", "sulfa"]
ALLERGENS = ["penicillin", "codeine", "aspirin", "ibuprofen"] + OTHER_ALLERGENS

PROJECT_ID = "clinic-notes"
TASK = (
    "You read a clinic note and pull out key facts about the patient.\n"
    "Give medicine and allergy names only, in lowercase, without doses."
)
FIELDS = [
    {"key": "current_medications", "label": "Current medicines", "type": "list",
     "description": "Medicines the patient is taking now."},
    {"key": "stopped_medications", "label": "Stopped medicines", "type": "list",
     "description": "Medicines the patient used to take and has stopped."},
    {"key": "allergies", "label": "Allergies", "type": "list",
     "description": "Things the patient is allergic to."},
    {"key": "follow_up_days", "label": "Follow-up (days)", "type": "number",
     "description": "Days until the follow-up visit."},
]

DOSES = ["5 mg", "10 mg", "20 mg", "50 mg", "100 mg", "500 mg"]
MONTHS = ["January", "March", "May", "July", "September", "November"]
REASONS = ["dizziness", "stomach upset", "a dry cough", "muscle pain", "no benefit"]
COMPLAINTS = ["a cough", "knee pain", "headaches", "tiredness", "heartburn", "back pain"]
FAMILY = ["Mother", "Father", "Brother", "Sister"]


def make_note(rng, number):
    """Returns (note text, right answer) for one invented patient."""
    pool = DRUGS[:]
    rng.shuffle(pool)

    current, stopped, sentences = [], [], []

    for _ in range(rng.randint(1, 3)):
        drug = pool.pop()
        current.append(drug)
        sentences.append(rng.choice([
            f"Currently taking {drug} {rng.choice(DOSES)}.",
            f"Continues on {drug}.",
            f"{drug.capitalize()} {rng.choice(DOSES)} daily, tolerating it well.",
        ]))

    for _ in range(rng.choice([0, 0, 1, 1, 2])):
        drug = pool.pop()
        stopped.append(drug)
        sentences.append(rng.choice([
            f"Stopped {drug} in {rng.choice(MONTHS)} due to {rng.choice(REASONS)}.",
            f"{drug.capitalize()} was discontinued at the last visit.",
            f"No longer on {drug}.",
        ]))

    # A switch: the old medicine is stopped, the new one is current.
    if rng.random() < 0.15:
        old, new = pool.pop(), pool.pop()
        stopped.append(old)
        current.append(new)
        sentences.append(f"Switched from {old} to {new} last month.")

    # Sentences that mention a medicine the patient is NOT taking.
    if rng.random() < 0.3:
        sentences.append(f"{rng.choice(FAMILY)} takes {pool.pop()} for a long-term condition.")
    if rng.random() < 0.3:
        sentences.append(f"Discussed starting {pool.pop()} if there is no improvement.")
    if rng.random() < 0.15:
        sentences.append(f"Patient asked about {pool.pop()} but it was not prescribed.")

    rng.shuffle(sentences)

    # Allergies. Never an allergy to something the patient takes or took.
    free = [a for a in ALLERGENS if a not in current + stopped]
    allergies = rng.sample(free, rng.choice([0, 0, 1, 1, 2]))
    if not allergies:
        allergy_line = rng.choice(["No known drug allergies.", "Denies any allergies."])
    elif len(allergies) == 2:
        allergy_line = f"Allergies: {allergies[0]}, {allergies[1]}."
    else:
        allergy_line = rng.choice([
            f"Allergic to {allergies[0]} (rash).",
            f"Reports a {allergies[0]} allergy.",
        ])

    # Follow-up. In this practice set, 1 week = 7 days and 1 month = 30 days.
    kind = rng.choice(["days", "weeks", "weeks", "months", "none"])
    if kind == "none":
        follow_up_days = None
        plan = rng.choice(["No follow-up needed.", "Return only if symptoms come back."])
    else:
        n = {"days": rng.choice([5, 10]), "weeks": rng.randint(2, 6), "months": rng.randint(2, 6)}[kind]
        follow_up_days = n * {"days": 1, "weeks": 7, "months": 30}[kind]
        plan = rng.choice([
            f"Follow up in {n} {kind}.",
            f"Return in {n} {kind} for review.",
            f"Recheck after {n} {kind}.",
        ])

    age = rng.randint(24, 81)
    sex = rng.choice(["male", "female"])
    weeks = rng.randint(1, 4)
    text = "\n".join([
        f"Clinic note #{number} (made-up practice data)",
        f"{age}-year-old {sex}. Here with {rng.choice(COMPLAINTS)} for {weeks} week{'s' if weeks > 1 else ''}.",
        " ".join(sentences),
        allergy_line,
        plan,
    ])
    answer = {
        "current_medications": sorted(current),
        "stopped_medications": sorted(stopped),
        "allergies": sorted(allergies),
        "follow_up_days": follow_up_days,
    }
    return text, answer


def make_all(count=50, seed=7):
    rng = random.Random(seed)
    documents, truth = [], {}
    for number in range(1, count + 1):
        doc_id = f"note-{number:03d}"
        text, answer = make_note(rng, number)
        documents.append({"id": doc_id, "text": text})
        truth[doc_id] = answer
    return documents, truth


def install():
    """Creates the clinic-notes project if it is missing, and (re)writes its notes."""
    if not store.project(PROJECT_ID):
        store.create_project("Clinic notes (demo)", TASK, FIELDS, practice=True, project_id=PROJECT_ID)
    documents, truth = make_all()
    store.save(store.folder(PROJECT_ID) / "documents.json", documents)
    store.save(store.folder(PROJECT_ID) / "demo_truth.json", truth)
    return len(documents)


if __name__ == "__main__":
    print(f"Wrote {install()} made-up notes to {store.folder(PROJECT_ID)}")
