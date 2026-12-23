# Expense pipeline

Reads employee expense claims and the attached PDF invoices, and writes `results.csv` with a
category, the amount in EUR, a decision (`APPROVED`, `REJECTED`, `MANUAL_REVIEW`) and a short
explanation for each claim.

## How to run

You need Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

On Linux and macOS the second command is `source .venv/bin/activate`.

Set the API key (free, from [aistudio.google.com/api-keys](https://aistudio.google.com/api-keys)):
copy `.env.example` to `.env` and put the key after `GEMINI_API_KEY=`. The `.env` file is ignored
by git.

| Command | What it does |
|---|---|
| `python main.py` | processes `data/claims.csv` and writes `results.csv` |
| `python main.py --no-cache` | the same, but asks the AI again for every claim |
| `python evaluate.py` | compares `results.csv` with the expected answers |
| `pytest` | runs the tests, no API key needed |

A full run takes four to five minutes because of the rate limit.

## AI model

Google Gemini, `gemini-flash-lite-latest`:

- it reads PDF files directly, so scanned receipts would work without a separate OCR step,
- it can be forced to answer with JSON that follows a schema,
- the free tier allows about 500 requests a day; one run needs 40.

`GEMINI_MODEL` in `.env` selects another Gemini model.

## How it arrives at the results

The work is split by what each side is good at. **The AI judges, the code calculates.**

```
claim + PDF ──> AI: reads and judges ──> code: checks and applies policy ──> results.csv
```

1. **AI (`pipeline/ai.py`)**, one request per claim. It gets the PDF, the claim description and
   the policy. It extracts the line items, total, document number and number of nights, and judges
   what needs understanding: the category of each item, whether an item is alcohol or personal,
   whether a meal was with a named client, and whether the document supports the stated business
   purpose. It has to write its comparison down before it gives the verdict. The claimed amount is
   not sent, so it cannot influence the amount the model reads.
2. **Checks on the AI.** The answer must fit the schema (`pipeline/models.py`), the line items must
   add up to the total, and the total must be printed in the PDF text (`pipeline/pdf_check.py`).
   If the numbers do not hold, a person gets the claim.
3. **Policy (`pipeline/rules.py`)**. Limits, amount matching, duplicates and credit notes are plain
   code, so the same facts always give the same decision. The numbers are in `policy.toml`.

How the decision is chosen:

| Situation | Decision |
|---|---|
| Duplicate, credit note, or numbers that cannot be trusted | `MANUAL_REVIEW`, always |
| A definite violation (over a limit, alcohol, personal, wrong amount) | `REJECTED` |
| Missing or doubtful information, or purchases over 200 EUR | `MANUAL_REVIEW` |
| None of the above | `APPROVED` |

Where the policy leaves room, I chose:

- **Amount mismatch is rejected.** The policy says it *must* match and does not list it as a
  manual review case. `amount_eur` then shows the amount on the document.
- **An unclear purpose goes to review, not rejection**, because the employee may simply be able to
  explain it. The same goes for a taxi whose time or place does not fit the description.
- **Limits apply per category within a document.** On a hotel invoice with dinner and parking, only
  the room counts towards the 120 EUR per night and the dinner is checked as a meal.
- **All copies of a duplicate go to review**, since the pipeline cannot know which one is valid.
- **Any alcohol or personal item rejects the whole claim**, because the amount has to match the
  document and so cannot be partly approved.
- **Items in `other` go to review**, because the policy has no rule for them.

### Results of the committed run

`results.csv` comes from a full run with the real model: 22 approved, 12 for manual review and 6
rejected. It agrees with `tests/golden.csv` on all 40 claims. In the first run the model missed one
case: claim 10 says "headset", but the receipt lists a game controller and a video game, and it was
sent to review instead of being rejected as personal. I fixed that by defining personal items more
clearly in the prompt and schema, not by adding a rule for that claim. Since the prompt was adjusted
on the same 40 claims, full agreement here does not promise the same on new documents.

### Rate limits and errors

- Requests are spaced to 12 per minute (`GEMINI_RPM`), and retries count too.
- HTTP 429, 5xx, network errors and malformed answers are retried up to 6 times with growing waits,
  or for as long as the API asks.
- If one document still fails, only that claim goes to `MANUAL_REVIEW` with the cause.
- With an invalid key or a used-up daily quota the run stops and leaves `results.csv` untouched.
- Finished answers are cached in `.cache/`, so a stopped run continues where it left off. Changing
  the prompt, model, claim or PDF makes the cached answer invalid.

## Protecting against regressions

`tests/golden.csv` holds the category, amount and decision expected for all 40 claims. It was written
from the documents and the policy before the first run, not from the model's answers, and the
pipeline never reads it. One label was corrected later: the category of claim 10 is equipment, not other,
because the game controller is a device and the larger part of the amount. After a change to the prompt or
model, `python main.py --no-cache` followed by `python evaluate.py` lists every difference and exits
with an error code, so it can block a merge in CI.

For real use I would also:

- run each version several times, since a model can answer differently, and track how often each
  claim changes,
- treat errors by cost: a wrong `APPROVED` must block the change, an extra `MANUAL_REVIEW` only warns,
- keep a separate set of claims that is never used while tuning the prompt, and add every case that
  a reviewer corrects,
- pin an exact model version instead of `-latest`, and rerun the check before moving to a new one.

The rules are covered by unit tests that do not need the AI.

## With more time

- A second, independent AI judgement for unclear claims, sending disagreements to a person.
- Conversion of other currencies with the exchange rate on the document date (now they go to review).
- A history of processed documents, so duplicates are found across runs and not only within one file.
- A small screen where the manager sees the PDF next to the reasoning and confirms or corrects it.

## Tools used

The code, tests, expected answers and this README were written with the help of an AI assistant
(Claude).
