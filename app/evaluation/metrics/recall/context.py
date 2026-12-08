from __future__ import annotations

import re
from statistics import mean

from app.extraction.schemas import parse_decimal

_NUMBER = re.compile(r"\d[\d.,]*\d|\d")


def _name(text) -> str:
    return re.sub(r"[^0-9a-z]", "", str(text).lower())


def numbers_in(text: str) -> list[float]:
    found = []
    for token in _NUMBER.findall(text or ""):
        value, valid = parse_decimal(token)
        if valid and value is not None:
            found.append(float(value))
        if re.fullmatch(r"\d{1,3},\d{3}", token):
            found.append(float(token.replace(",", "")))
    return found


def passage_text(passage: dict) -> str:
    return passage.get("content") or passage.get("text") or ""


def fact_in_text(fact: dict, text: str) -> bool:
    if fact["type"] == "number":
        target = float(fact["value"])
        return any(abs(number - target) <= 0.01 for number in numbers_in(text))
    return _name(fact["value"]) in _name(text)


def context_recall(passages: list[dict], facts: list[dict]) -> dict | None:
    if not facts:
        return None

    texts = [passage_text(passage) for passage in passages]
    found = []
    for fact in facts:
        where = next((rank for rank, text in enumerate(texts, start=1) if fact_in_text(fact, text)), None)
        found.append({"fact": fact, "found": where is not None, "rank": where})

    hits = sum(item["found"] for item in found)
    return {"context_recall": round(hits / len(facts), 4), "facts": len(facts),
            "found": hits, "detail": found}


def summarize(scores: list[dict | None]) -> dict:
    scored = [score for score in scores if score is not None]
    if not scored:
        return {"questions": 0, "context_recall": None}
    return {
        "questions": len(scored),
        "context_recall": round(mean(score["context_recall"] for score in scored), 4),
        "complete": sum(score["context_recall"] == 1.0 for score in scored),
        "facts": sum(score["facts"] for score in scored),
        "facts_found": sum(score["found"] for score in scored),
    }
