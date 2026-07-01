# Provenance Guard

Provenance Guard is a Flask backend for creative sharing platforms that need to
classify text submissions, show a reader-facing transparency label, and let
creators appeal automated decisions.

The project is not trying to prove authorship perfectly. It combines two signals,
returns an AI-likelihood confidence score, keeps a wide uncertainty range, and
logs every decision for review.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file for live Groq classification:

```text
GROQ_API_KEY=your_key_here
```

Run the API:

```bash
python app.py
```

If `GROQ_API_KEY` is not set, the app still runs with a deterministic local
fallback for the Groq signal. The response marks that signal with
`"available": false`.

## API

### Submit Content

```bash
curl -s -X POST http://localhost:5000/submit ^
  -H "Content-Type: application/json" ^
  -d "{\"text\":\"The sun dipped below the horizon, painting the sky amber and rose.\",\"creator_id\":\"test-user-1\"}"
```

Response fields include:

```json
{
  "content_id": "uuid",
  "creator_id": "test-user-1",
  "attribution": "likely_ai | likely_human | uncertain",
  "confidence": 0.521,
  "label": "reader-facing label text",
  "status": "classified",
  "signals": {
    "groq": {},
    "stylometric": {}
  }
}
```

### Appeal a Decision

```bash
curl -s -X POST http://localhost:5000/appeal ^
  -H "Content-Type: application/json" ^
  -d "{\"content_id\":\"PASTE-CONTENT-ID-HERE\",\"creator_reasoning\":\"I wrote this myself from personal experience and want a human review.\"}"
```

Successful response:

```json
{
  "content_id": "PASTE-CONTENT-ID-HERE",
  "message": "Appeal received and queued for human review.",
  "status": "under_review"
}
```

### View the Audit Log

```bash
curl -s http://localhost:5000/log?limit=10
```

## Architecture Overview

Submission path:

```text
POST /submit
  -> validate text and creator_id
  -> Groq LLM signal
  -> stylometric heuristic signal
  -> weighted confidence scoring
  -> attribution threshold
  -> transparency label
  -> structured audit log and content store
  -> JSON response
```

Appeal path:

```text
POST /appeal
  -> validate content_id and creator_reasoning
  -> load original decision
  -> update content status to under_review
  -> append appeal to audit log
  -> JSON confirmation
```

The architecture diagram and detailed design spec are in `planning.md` under
`## Architecture`.

## Detection Signals

Signal 1 is the Groq LLM classifier using `llama-3.3-70b-versatile`. It looks at
the whole passage for semantic and stylistic cues such as generic phrasing,
polished transitions, voice, and overall coherence. I chose it because those
holistic patterns are difficult to capture with simple statistics. It can miss
polished human writing, dialect, genre-specific writing, and any case where the
model over-trusts fluent prose.

Signal 2 is a stylometric heuristic classifier. It measures sentence length
variance, type-token ratio, punctuation density, casual markers, first-person
markers, and formulaic AI-associated phrases. I chose it because it is
transparent, deterministic, and independent from the LLM. It can perform poorly
on very short text, poetry, formal human essays, or edited AI drafts with
personal details.

## Confidence Scoring

Each signal returns an AI-likelihood score from `0.0` to `1.0`.

```text
combined_ai_likelihood = (0.65 * groq_score) + (0.35 * stylometric_score)
```

Thresholds:

```text
0.00 - 0.29: likely_human
0.30 - 0.74: uncertain
0.75 - 1.00: likely_ai
```

I used a wide uncertain range because false positives are especially harmful on a
creative writing platform. A score like `0.51` means the system sees some AI-like
evidence, but not enough to confidently label the text as AI-generated. A score
like `0.95` would mean both signals strongly agree that the text has AI-like
patterns.

I tested the scoring with clearly AI-like, clearly human-like, and borderline
inputs. These were produced by the local fallback run without a Groq API key:

```json
[
  {
    "name": "clearly_ai",
    "attribution": "likely_ai",
    "confidence": 0.86,
    "groq": 0.86,
    "stylometric": 0.86
  },
  {
    "name": "clearly_human",
    "attribution": "likely_human",
    "confidence": 0.0,
    "groq": 0.0,
    "stylometric": 0.0
  },
  {
    "name": "formal_human_borderline",
    "attribution": "uncertain",
    "confidence": 0.521,
    "groq": 0.5,
    "stylometric": 0.56
  },
  {
    "name": "lightly_edited_ai_borderline",
    "attribution": "uncertain",
    "confidence": 0.406,
    "groq": 0.38,
    "stylometric": 0.455
  }
]
```

These examples show that the score is not a binary flip at `0.5`: high-confidence
AI, high-confidence human, and uncertain results are all reachable.

## Transparency Labels

The API returns the exact label text that a platform would display to readers.

| Variant | Exact label text |
| --- | --- |
| High-confidence AI | "Provenance Guard found strong signs that this text may have been AI-generated. This label is based on automated signals and may be appealed by the creator." |
| High-confidence human | "Provenance Guard found strong signs that this text was written by a person. Automated checks are not perfect, but this submission does not show strong AI-generation patterns." |
| Uncertain | "Provenance Guard could not confidently determine whether this text was written by a person or generated with AI. Readers should treat the attribution as uncertain, and the creator may request review." |

## Appeals Workflow

Creators submit appeals through `POST /appeal` with a `content_id` and
`creator_reasoning`. The system verifies the original content exists, stores the
reasoning, updates the content status to `under_review`, and writes a linked
appeal entry to the audit log.

Automated reclassification is intentionally not part of this workflow. An appeal
means a human reviewer should look at the original decision, both signal scores,
the label, and the creator's explanation.

Verified appeal response from testing:

```json
{
  "content_id": "6122dfc7-b5ca-4487-935d-559266d3f9cd",
  "message": "Appeal received and queued for human review.",
  "status": "under_review"
}
```

## Rate Limiting

`POST /submit` is limited to:

```text
10 per minute;100 per day
```

I chose these limits because a normal writer is unlikely to submit more than a
few pieces per minute, while a script could rapidly flood the classifier and burn
API quota. The daily cap still allows repeated testing and normal creator use in
a course demo.

Rate-limit configuration lives in `app.py`:

```python
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)

@app.post("/submit")
@limiter.limit("10 per minute;100 per day")
def submit():
    ...
```

Rate-limit test output from 12 rapid requests:

```text
200
200
200
200
200
200
200
200
200
200
429
429
```

## Audit Log

Audit data is stored as structured JSON in `data/audit_log.json` and exposed
through `GET /log`. Each submission records the timestamp, content ID, creator ID,
attribution, confidence score, both signal scores, signal details, label, and
status. Each appeal records the timestamp, content ID, creator reasoning,
previous status, new status, original attribution, and original signal scores.

Sample audit entries:

```json
[
  {
    "event_type": "submission",
    "content_id": "6122dfc7-b5ca-4487-935d-559266d3f9cd",
    "creator_id": "demo-user-1",
    "attribution": "likely_ai",
    "confidence": 0.86,
    "signal_scores": {
      "groq": 0.86,
      "stylometric": 0.86
    },
    "status": "classified",
    "timestamp": "2026-07-01T14:13:27.478563Z"
  },
  {
    "event_type": "submission",
    "content_id": "6485efcd-f9f1-4d94-9418-3810ab1f6054",
    "creator_id": "demo-user-2",
    "attribution": "likely_human",
    "confidence": 0.0,
    "signal_scores": {
      "groq": 0.0,
      "stylometric": 0.0
    },
    "status": "classified",
    "timestamp": "2026-07-01T14:13:27.560982Z"
  },
  {
    "event_type": "appeal",
    "content_id": "6122dfc7-b5ca-4487-935d-559266d3f9cd",
    "creator_id": "demo-user-1",
    "creator_reasoning": "I wrote this myself from personal experience and want a human review.",
    "original_attribution": "likely_ai",
    "original_confidence": 0.86,
    "previous_status": "classified",
    "status": "under_review",
    "timestamp": "2026-07-01T14:13:27.748756Z"
  }
]
```

## Known Limitations

A repetitive poem with simple vocabulary could be mislabeled because the
stylometric signal may treat low variation as AI-like even when repetition is an
intentional human artistic choice.

Formal human writing is another weak spot. A polished academic paragraph can look
generic and balanced, which may push the Groq signal or stylometric score toward
the uncertain range.

Very short submissions also produce weak evidence because sentence variance and
vocabulary diversity are less meaningful with only one or two sentences.

## Spec Reflection

The planning spec helped by forcing the confidence thresholds and label text to
be decided before implementation. That made it easy to verify that the code did
not silently collapse into a binary AI/human classifier.

One implementation detail diverged from the original ideal: I added a deterministic
fallback for the Groq signal. The spec expected Groq as the semantic signal, but
the fallback makes the project demoable on machines without `GROQ_API_KEY` while
still marking the signal as unavailable in the response.

## AI Usage

1. I directed AI assistance to turn the planning spec into a Flask structure with
   `/submit`, `/appeal`, `/log`, a detection module, and a storage module. I
   revised the output to keep the confidence score as an AI-likelihood score and
   to preserve the wide uncertain threshold.
2. I directed AI assistance to create deterministic stylometric scoring and local
   verification cases. I adjusted the heuristic weights so the required sample
   inputs reached all three label categories instead of clustering around one
   default score.

## Portfolio Walkthrough

For the required short walkthrough video, show:

1. `planning.md`, especially the architecture and scoring sections.
2. `POST /submit` returning attribution, confidence, signal scores, and label.
3. `POST /appeal` changing a content item to `under_review`.
4. `GET /log` showing structured submission and appeal entries.
5. The rate-limit test returning `429` after ten rapid submissions.
