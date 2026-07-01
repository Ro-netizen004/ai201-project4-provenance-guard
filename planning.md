# Provenance Guard Planning

Provenance Guard is a backend service for creative writing platforms that need to
classify submitted text, communicate uncertainty clearly, and give creators a way
to contest decisions. The system is intentionally conservative: a false positive
against a human writer is worse than allowing an uncertain item through with a
clear context label.

## Architecture

### Submission Flow

```text
Client
  |
  | POST /submit { text, creator_id }
  v
Submit endpoint
  |
  +--> Groq LLM signal
  |       input: raw text
  |       output: ai_likelihood score, rationale
  |
  +--> Stylometric signal
  |       input: raw text
  |       output: ai_likelihood score, measurable metrics
  |
  v
Confidence scoring
  input: both signal scores
  output: combined AI-likelihood confidence
  |
  v
Transparency label generator
  input: attribution category and confidence
  output: plain-language reader label
  |
  v
Audit log and content store
  input: full decision record
  output: persisted structured entry
  |
  v
JSON response to client
```

### Appeal Flow

```text
Creator
  |
  | POST /appeal { content_id, creator_reasoning }
  v
Appeal endpoint
  |
  +--> Content store status update
  |       status: under_review
  |
  +--> Audit log
          input: appeal record linked to original content_id
          output: structured appeal entry
  |
  v
JSON confirmation to creator
```

When a creator submits text, the API validates the request and sends the text to
two independent signals. The Groq signal judges the text holistically, while the
stylometric signal measures structural patterns. The scoring layer combines both
scores into one AI-likelihood confidence, maps it to a conservative attribution
category, generates the reader-facing label, writes the full decision to the
audit log, and returns the decision to the platform.

When a creator appeals, the API checks that the original content exists, stores
the creator's reasoning, updates the content status to `under_review`, and writes
a linked appeal entry to the audit log. The project does not automatically
reclassify appealed work because the minimum workflow requires human review
rather than automated reversal.

## API Surface

### `POST /submit`

Request body:

```json
{
  "creator_id": "writer-123",
  "text": "Text to classify"
}
```

Response body:

```json
{
  "content_id": "uuid",
  "creator_id": "writer-123",
  "attribution": "likely_ai | likely_human | uncertain",
  "confidence": 0.82,
  "label": "reader-facing label text",
  "status": "classified",
  "signals": {
    "groq": {},
    "stylometric": {}
  }
}
```

### `POST /appeal`

Request body:

```json
{
  "content_id": "uuid-from-submit",
  "creator_reasoning": "I wrote this myself..."
}
```

Response body:

```json
{
  "content_id": "uuid-from-submit",
  "status": "under_review",
  "message": "Appeal received and queued for human review."
}
```

### `GET /log`

Returns recent structured audit entries:

```json
{
  "entries": []
}
```

## Detection Signals

### Signal 1: Groq LLM Classification

What it measures: The Groq signal asks `llama-3.3-70b-versatile` to evaluate
whether the passage reads like AI-generated or human-written creative text. It
captures semantic coherence, generic phrasing, transitions, voice, and overall
style in a way simple statistics cannot.

Output shape:

```json
{
  "name": "groq_llm",
  "ai_likelihood": 0.0,
  "rationale": "short explanation",
  "available": true
}
```

Why it differs between human and AI writing: AI-generated writing often has a
polished, balanced, and generic quality, with broad claims and predictable
transitions. A language model can recognize some of those holistic patterns.

Blind spots: The signal can be biased by genre, dialect, polished human writing,
and prompt phrasing. It may also over-trust fluent prose. If the API key is not
configured, the project uses a deterministic fallback so the demo still runs,
but that fallback is less capable and is documented as a limitation.

### Signal 2: Stylometric Heuristics

What it measures: The stylometric signal computes measurable writing features:
sentence length variation, vocabulary diversity, punctuation density, casual
markers, first-person markers, and formulaic AI-associated phrases.

Output shape:

```json
{
  "name": "stylometric",
  "ai_likelihood": 0.0,
  "metrics": {
    "sentence_count": 4,
    "avg_sentence_length": 12.5,
    "sentence_length_variance": 20.0,
    "type_token_ratio": 0.72,
    "punctuation_density": 0.04,
    "casual_marker_count": 2,
    "formulaic_phrase_count": 0
  }
}
```

Why it differs between human and AI writing: AI text often has more regular
sentence lengths, broad vocabulary without personal irregularity, and formulaic
phrasing. Human writing often has messier rhythm, punctuation quirks, contractions,
specific personal context, and uneven sentence structure.

Blind spots: Short passages are difficult to measure. Formal human essays may
look uniform, and edited AI text may include casual language. Poetry can also
break ordinary sentence metrics.

## Confidence Scoring

Each signal returns an `ai_likelihood` score from `0.0` to `1.0`, where `0.0`
means strongly human-likely and `1.0` means strongly AI-likely. The combined
confidence is an AI-likelihood score, not a general certainty score.

Combination formula:

```text
combined_ai_likelihood = (0.65 * groq_score) + (0.35 * stylometric_score)
```

The Groq signal receives more weight because it can consider context and meaning.
The stylometric signal still matters because it is independent, deterministic,
and auditable.

Thresholds:

```text
0.00 - 0.29: likely_human
0.30 - 0.74: uncertain
0.75 - 1.00: likely_ai
```

A score of `0.60` means the system sees more AI-like evidence than human-like
evidence, but not enough to label the work as likely AI. This wide uncertain band
is intentional because the platform should avoid confidently accusing human
writers when signals disagree or when the text is borderline.

## Transparency Label Design

The submission response returns one of these exact label variants.

| Variant | Exact label text |
| --- | --- |
| High-confidence AI | "Provenance Guard found strong signs that this text may have been AI-generated. This label is based on automated signals and may be appealed by the creator." |
| High-confidence human | "Provenance Guard found strong signs that this text was written by a person. Automated checks are not perfect, but this submission does not show strong AI-generation patterns." |
| Uncertain | "Provenance Guard could not confidently determine whether this text was written by a person or generated with AI. Readers should treat the attribution as uncertain, and the creator may request review." |

## Appeals Workflow

Any creator with a `content_id` can submit an appeal. The appeal must include
`creator_reasoning`, which should explain why the creator believes the decision
is wrong or provide context about their writing process.

When an appeal is received, the system:

1. Verifies that the `content_id` exists.
2. Updates the stored content status from `classified` to `under_review`.
3. Saves the appeal reasoning with the original decision record.
4. Writes a separate structured audit entry of type `appeal`.
5. Returns a confirmation that the appeal is queued for human review.

A human reviewer opening the appeal queue would see the content ID, creator ID,
original attribution, confidence score, both signal scores, original label, appeal
reasoning, and the current `under_review` status.

## Rate Limiting

The submission endpoint is limited to `10 per minute` and `100 per day` per
client IP address. A normal creator is unlikely to submit more than a few pieces
per minute, while an automated attacker could rapidly flood the classifier and
consume API quota. The daily limit keeps the local demo simple while showing a
real production control.

The appeal and log endpoints are not rate-limited in this project because the
assignment specifically requires rate limiting on the submission endpoint.

## Audit Log

Every attribution decision and appeal is recorded as structured JSON. Submission
entries include timestamp, content ID, creator ID, attribution result, confidence,
both signal scores, signal details, transparency label, and status. Appeal entries
include timestamp, content ID, creator reasoning, previous status, new status, and
a copy of the original decision fields needed for review.

## Anticipated Edge Cases

1. A poem with repetition and simple vocabulary may score as AI-like because the
stylometric signal can treat repeated words and uniform short lines as low
variation.
2. A formal academic paragraph written by a human may score as uncertain or
AI-like because polished transitions and balanced sentence structure resemble
common AI output.
3. A short text under a few sentences may produce weak stylometric evidence
because sentence variance and vocabulary diversity need enough data to be useful.
4. A lightly edited AI draft with personal details and informal punctuation may
score lower than expected because the local heuristics treat casual markers as
human-like.

## AI Tool Plan

### M3: Submission Endpoint and First Signal

Sections to provide to the AI tool: `Architecture`, `API Surface`, and the Groq
part of `Detection Signals`.

Request: Generate a Flask app skeleton with `POST /submit`, request validation,
content ID generation, and a Groq LLM signal function returning an `ai_likelihood`
score and rationale.

Verification: Test the signal function directly with a polished generic paragraph
and a casual personal paragraph before wiring it to the route. Then call
`POST /submit` and confirm the response includes `content_id`, attribution,
confidence, label, and signal data.

### M4: Second Signal and Confidence Scoring

Sections to provide to the AI tool: `Detection Signals`, `Confidence Scoring`,
and `Architecture`.

Request: Generate the stylometric signal function and scoring logic that combines
the Groq and stylometric scores using the planned weights and thresholds.

Verification: Run at least four inputs: clearly AI-like, clearly human-like,
formal human, and lightly edited AI. Confirm the scores differ meaningfully and
that each signal's individual score is visible for debugging.

### M5: Production Layer

Sections to provide to the AI tool: `Transparency Label Design`, `Appeals
Workflow`, `Rate Limiting`, `Audit Log`, and `Architecture`.

Request: Generate the label mapping function, `POST /appeal`, `GET /log`, and
Flask-Limiter configuration.

Verification: Confirm all three labels are reachable, submit an appeal and see
the status become `under_review`, fetch at least three structured audit log
entries, and send more than ten rapid submit requests to verify `429` responses.
