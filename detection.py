import json
import os
import re
from typing import Any

from groq import Groq


AI_LABEL = (
    "Provenance Guard found strong signs that this text may have been "
    "AI-generated. This label is based on automated signals and may be "
    "appealed by the creator."
)

HUMAN_LABEL = (
    "Provenance Guard found strong signs that this text was written by a "
    "person. Automated checks are not perfect, but this submission does not "
    "show strong AI-generation patterns."
)

UNCERTAIN_LABEL = (
    "Provenance Guard could not confidently determine whether this text was "
    "written by a person or generated with AI. Readers should treat the "
    "attribution as uncertain, and the creator may request review."
)


FORMULAIC_PHRASES = [
    "it is important to note",
    "furthermore",
    "moreover",
    "in conclusion",
    "as a result",
    "plays a crucial role",
    "transformative",
    "paradigm shift",
    "stakeholders",
    "ethical implications",
    "responsible deployment",
    "various sectors",
    "delve into",
    "landscape",
    "underscores",
]

CASUAL_MARKERS = [
    "honestly",
    "ok",
    "okay",
    "like",
    "kinda",
    "sorta",
    "gonna",
    "wanna",
    "way too",
    "probably",
    "lol",
    "honestly?",
    "won't",
    "can't",
    "don't",
    "i've",
    "i'm",
]

FIRST_PERSON_MARKERS = [
    " i ",
    " me ",
    " my ",
    " mine ",
    " myself ",
    " i've ",
    " i'm ",
    " i'd ",
    " we ",
    " our ",
]


def clamp(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def round_score(value: float) -> float:
    return round(clamp(value), 3)


def split_sentences(text: str) -> list[str]:
    sentences = [s.strip() for s in re.split(r"[.!?]+", text) if s.strip()]
    return sentences or [text.strip()]


def tokenize(text: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", text.lower())


def count_occurrences(text: str, phrases: list[str]) -> int:
    lowered = f" {text.lower()} "
    return sum(lowered.count(phrase) for phrase in phrases)


def fallback_llm_signal(text: str) -> dict[str, Any]:
    """Deterministic fallback used when Groq is not configured."""
    lowered = f" {text.lower()} "
    formulaic_count = count_occurrences(text, FORMULAIC_PHRASES)
    casual_count = count_occurrences(text, CASUAL_MARKERS)
    first_person_count = count_occurrences(lowered, FIRST_PERSON_MARKERS)
    words = tokenize(text)

    score = 0.5
    score += min(0.36, formulaic_count * 0.09)
    score += 0.08 if len(words) > 70 and formulaic_count > 0 else 0.0
    score -= min(0.28, casual_count * 0.07)
    score -= min(0.20, first_person_count * 0.05)

    if "?" in text or "!" in text:
        score -= 0.04
    if any(word.isupper() and len(word) > 2 for word in text.split()):
        score -= 0.06

    return {
        "name": "groq_llm",
        "ai_likelihood": round_score(score),
        "rationale": (
            "Groq API key was not configured, so this demo used a deterministic "
            "semantic fallback based on formulaic and personal-language cues."
        ),
        "available": False,
        "fallback_details": {
            "formulaic_phrase_count": formulaic_count,
            "casual_marker_count": casual_count,
            "first_person_marker_count": first_person_count,
        },
    }


def parse_json_object(raw_text: str) -> dict[str, Any]:
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def groq_signal(text: str) -> dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return fallback_llm_signal(text)

    client = Groq(api_key=api_key)
    prompt = (
        "You are part of a content provenance system. Assess whether the text "
        "appears AI-generated or human-written. Return only JSON with keys "
        "ai_likelihood, rationale. ai_likelihood must be a number from 0 to 1. "
        "Be conservative: if evidence is mixed, use the 0.30 to 0.74 range.\n\n"
        f"TEXT:\n{text}"
    )

    try:
        completion = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {
                    "role": "system",
                    "content": "Return strict JSON only. Do not use markdown.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=250,
        )
        content = completion.choices[0].message.content or "{}"
        parsed = parse_json_object(content)
        score = round_score(float(parsed.get("ai_likelihood", 0.5)))
        rationale = str(parsed.get("rationale", "No rationale returned."))
        return {
            "name": "groq_llm",
            "ai_likelihood": score,
            "rationale": rationale,
            "available": True,
        }
    except Exception as exc:
        fallback = fallback_llm_signal(text)
        fallback["rationale"] = (
            "Groq request failed, so this demo used the deterministic fallback. "
            f"Error: {exc}"
        )
        return fallback


def stylometric_signal(text: str) -> dict[str, Any]:
    sentences = split_sentences(text)
    words = tokenize(text)
    word_count = len(words)
    sentence_lengths = [len(tokenize(sentence)) for sentence in sentences]
    avg_sentence_length = (
        sum(sentence_lengths) / len(sentence_lengths) if sentence_lengths else 0
    )
    variance = (
        sum((length - avg_sentence_length) ** 2 for length in sentence_lengths)
        / len(sentence_lengths)
        if sentence_lengths
        else 0
    )
    unique_words = len(set(words))
    type_token_ratio = unique_words / word_count if word_count else 0
    punctuation_count = len(re.findall(r"[,.!?;:]", text))
    punctuation_density = punctuation_count / max(len(text), 1)
    formulaic_count = count_occurrences(text, FORMULAIC_PHRASES)
    casual_count = count_occurrences(text, CASUAL_MARKERS)
    first_person_count = count_occurrences(f" {text.lower()} ", FIRST_PERSON_MARKERS)

    score = 0.5

    if len(sentences) <= 1 or word_count < 25:
        score += 0.08

    if variance < 8:
        score += 0.18
    elif variance > 35:
        score -= 0.14
    elif variance > 18:
        score -= 0.06

    if 12 <= avg_sentence_length <= 28:
        score += 0.06
    elif avg_sentence_length < 8:
        score -= 0.04

    if type_token_ratio > 0.78 and word_count > 35:
        score += 0.06
    elif type_token_ratio < 0.48 and word_count > 35:
        score -= 0.04

    score += min(0.30, formulaic_count * 0.10)
    score -= min(0.24, casual_count * 0.06)
    score -= min(0.18, first_person_count * 0.045)

    if punctuation_density > 0.055:
        score -= 0.06
    if any(word.isupper() and len(word) > 2 for word in text.split()):
        score -= 0.05

    metrics = {
        "sentence_count": len(sentences),
        "word_count": word_count,
        "avg_sentence_length": round(avg_sentence_length, 2),
        "sentence_length_variance": round(variance, 2),
        "type_token_ratio": round(type_token_ratio, 3),
        "punctuation_density": round(punctuation_density, 3),
        "formulaic_phrase_count": formulaic_count,
        "casual_marker_count": casual_count,
        "first_person_marker_count": first_person_count,
    }

    return {
        "name": "stylometric",
        "ai_likelihood": round_score(score),
        "metrics": metrics,
    }


def combine_scores(groq_score: float, stylometric_score: float) -> float:
    return round_score((0.65 * groq_score) + (0.35 * stylometric_score))


def classify_attribution(ai_likelihood: float) -> str:
    if ai_likelihood >= 0.75:
        return "likely_ai"
    if ai_likelihood <= 0.29:
        return "likely_human"
    return "uncertain"


def label_for_attribution(attribution: str) -> str:
    if attribution == "likely_ai":
        return AI_LABEL
    if attribution == "likely_human":
        return HUMAN_LABEL
    return UNCERTAIN_LABEL


def analyze_text(text: str) -> dict[str, Any]:
    groq = groq_signal(text)
    stylometric = stylometric_signal(text)
    confidence = combine_scores(
        float(groq["ai_likelihood"]),
        float(stylometric["ai_likelihood"]),
    )
    attribution = classify_attribution(confidence)

    return {
        "attribution": attribution,
        "confidence": confidence,
        "label": label_for_attribution(attribution),
        "signals": {
            "groq": groq,
            "stylometric": stylometric,
        },
    }
