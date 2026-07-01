from uuid import uuid4

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from detection import analyze_text
from storage import (
    append_audit_entry,
    get_content,
    recent_audit_entries,
    save_content,
    update_content,
    utc_timestamp,
)


load_dotenv()

app = Flask(__name__)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)


def validation_error(message: str, status_code: int = 400):
    response = jsonify({"error": message})
    response.status_code = status_code
    return response


@app.errorhandler(429)
def rate_limit_handler(error):
    return (
        jsonify(
            {
                "error": "rate_limit_exceeded",
                "message": "Too many submissions. Please wait before trying again.",
                "details": str(error.description),
            }
        ),
        429,
    )


@app.get("/")
def index():
    return jsonify(
        {
            "service": "Provenance Guard",
            "endpoints": ["POST /submit", "POST /appeal", "GET /log"],
        }
    )


@app.post("/submit")
@limiter.limit("10 per minute;100 per day")
def submit():
    payload = request.get_json(silent=True) or {}
    text = str(payload.get("text", "")).strip()
    creator_id = str(payload.get("creator_id", "")).strip()

    if not creator_id:
        return validation_error("creator_id is required.")
    if not text:
        return validation_error("text is required.")

    content_id = str(uuid4())
    analysis = analyze_text(text)
    created_at = utc_timestamp()

    content_record = {
        "content_id": content_id,
        "creator_id": creator_id,
        "text": text,
        "created_at": created_at,
        "status": "classified",
        "attribution": analysis["attribution"],
        "confidence": analysis["confidence"],
        "label": analysis["label"],
        "signals": analysis["signals"],
        "appeals": [],
    }
    save_content(content_record)

    append_audit_entry(
        {
            "event_type": "submission",
            "content_id": content_id,
            "creator_id": creator_id,
            "attribution": analysis["attribution"],
            "confidence": analysis["confidence"],
            "label": analysis["label"],
            "status": "classified",
            "signals": analysis["signals"],
            "signal_scores": {
                "groq": analysis["signals"]["groq"]["ai_likelihood"],
                "stylometric": analysis["signals"]["stylometric"]["ai_likelihood"],
            },
        }
    )

    return jsonify(
        {
            "content_id": content_id,
            "creator_id": creator_id,
            "attribution": analysis["attribution"],
            "confidence": analysis["confidence"],
            "label": analysis["label"],
            "status": "classified",
            "signals": analysis["signals"],
        }
    )


@app.post("/appeal")
def appeal():
    payload = request.get_json(silent=True) or {}
    content_id = str(payload.get("content_id", "")).strip()
    creator_reasoning = str(payload.get("creator_reasoning", "")).strip()

    if not content_id:
        return validation_error("content_id is required.")
    if not creator_reasoning:
        return validation_error("creator_reasoning is required.")

    original = get_content(content_id)
    if original is None:
        return validation_error("No content exists for that content_id.", 404)

    previous_status = original.get("status", "classified")
    appeal_record = {
        "submitted_at": utc_timestamp(),
        "creator_reasoning": creator_reasoning,
        "previous_status": previous_status,
        "status": "under_review",
    }
    appeals = original.get("appeals", [])
    appeals.append(appeal_record)
    updated = update_content(
        content_id,
        {
            "status": "under_review",
            "appeals": appeals,
        },
    )

    append_audit_entry(
        {
            "event_type": "appeal",
            "content_id": content_id,
            "creator_id": original["creator_id"],
            "creator_reasoning": creator_reasoning,
            "previous_status": previous_status,
            "status": "under_review",
            "original_attribution": original["attribution"],
            "original_confidence": original["confidence"],
            "original_label": original["label"],
            "signal_scores": {
                "groq": original["signals"]["groq"]["ai_likelihood"],
                "stylometric": original["signals"]["stylometric"]["ai_likelihood"],
            },
        }
    )

    return jsonify(
        {
            "content_id": content_id,
            "status": updated["status"],
            "message": "Appeal received and queued for human review.",
        }
    )


@app.get("/log")
def log():
    raw_limit = request.args.get("limit", "25")
    try:
        limit = max(1, min(100, int(raw_limit)))
    except ValueError:
        limit = 25
    return jsonify({"entries": recent_audit_entries(limit)})


if __name__ == "__main__":
    app.run(debug=True)
