from __future__ import annotations

import re
from statistics import mean

from app.evaluation.metrics.recall.context import fact_in_text, numbers_in

NOT_FOUND = re.compile(
    r"\b(not (found|available|printed|stated|shown|mentioned|listed|included|provided|given|specified|present)"
    r"|no (information|tax|record|mention|such|data|value|amount|invoice)"
    r"|(could|can)\s?not (find|be found|determine|locate)|couldn't find|can't find|cannot find"
    r"|(does|do|did) not (contain|include|show|state|list|mention|appear|have)"
    r"|(doesn|don|didn)'t (contain|include|show|state|list|mention|appear|have)"
    r"|isn't (printed|stated|shown|listed|available)|is missing|unavailable|unknown)\b",
    re.IGNORECASE,
)

STATUS_WORDS = {
    "PASSED": re.compile(r"\bpass(ed)?\b", re.IGNORECASE),
    "NEEDS REVIEW": re.compile(r"\bneeds?[ _-]review\b|\brequires? (human )?review\b", re.IGNORECASE),
    "FAILED": re.compile(r"\bfail(ed|s)?\b", re.IGNORECASE),
}


def says_not_found(answer: str) -> bool:
    return bool(NOT_FOUND.search(answer or ""))


def _strip_citations(answer: str) -> str:
    return re.sub(r"\[\d+\]", " ", answer or "")


def fact_in_answer(fact: dict, answer: str) -> bool:
    if fact["type"] == "status":
        return bool(STATUS_WORDS[fact["value"]].search(answer))
    return fact_in_text(fact, answer)


def answer_correctness(answer: str, expected: list[dict]) -> dict:
    text = _strip_citations(answer)

    if expected and expected[0]["type"] == "not_found":
        forbidden = expected[0].get("forbidden") or []
        stated = [value for value in forbidden
                  if any(abs(number - float(value)) <= 0.01 for number in numbers_in(text))]
        refused = says_not_found(text)
        return {"correct": refused and not stated, "score": 1.0 if refused and not stated else 0.0,
                "kind": "not_found", "said_not_found": refused, "stated_forbidden_values": stated}

    found = [{"fact": fact, "found": fact_in_answer(fact, text)} for fact in expected]
    hits = sum(item["found"] for item in found)
    return {"correct": hits == len(expected), "score": round(hits / len(expected), 4) if expected else None,
            "kind": "facts", "facts": len(expected), "found": hits, "detail": found}


def summarize(scores: list[dict], groups: list[str] | None = None) -> dict:
    scored = [score for score in scores if score and score.get("score") is not None]
    if not scored:
        return {"questions": 0, "accuracy": None}
    summary = {
        "questions": len(scored),
        "accuracy": round(sum(score["correct"] for score in scored) / len(scored), 4),
        "mean_score": round(mean(score["score"] for score in scored), 4),
    }
    refusals = [score for score in scored if score["kind"] == "not_found"]
    if refusals:
        summary["not_found_questions"] = len(refusals)
        summary["refusal_accuracy"] = round(sum(score["correct"] for score in refusals) / len(refusals), 4)
    if groups:
        by_group = {}
        for score, group in zip(scores, groups):
            if score and score.get("score") is not None:
                by_group.setdefault(group, []).append(score["correct"])
        summary["by_type"] = {group: round(sum(marks) / len(marks), 4) for group, marks in sorted(by_group.items())}
    return summary
