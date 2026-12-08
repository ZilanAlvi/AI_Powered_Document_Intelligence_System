from __future__ import annotations

from statistics import mean


def passage_file(passage: dict) -> str | None:
    source = passage.get("source") or passage
    return source.get("filename")


def relevance(passages: list[dict], relevant_files: set[str]) -> list[int]:
    return [1 if passage_file(passage) in relevant_files else 0 for passage in passages]


def context_precision(passages: list[dict], relevant_files: set[str] | list[str]) -> dict | None:
    relevant_files = set(relevant_files)
    if not relevant_files:
        return None

    flags = relevance(passages, relevant_files)
    hits = 0
    weighted = 0.0
    for rank, flag in enumerate(flags, start=1):
        if flag:
            hits += 1
            weighted += hits / rank

    return {
        "average_precision": round(weighted / hits, 4) if hits else 0.0,
        "precision_at_k": round(hits / len(flags), 4) if flags else 0.0,
        "k": len(flags),
        "relevant_retrieved": hits,
        "relevance": flags,
    }


def summarize(scores: list[dict | None]) -> dict:
    scored = [score for score in scores if score is not None]
    if not scored:
        return {"questions": 0, "context_precision": None, "precision_at_k": None}
    return {
        "questions": len(scored),
        "context_precision": round(mean(score["average_precision"] for score in scored), 4),
        "precision_at_k": round(mean(score["precision_at_k"] for score in scored), 4),
        "no_relevant_passage": sum(score["relevant_retrieved"] == 0 for score in scored),
    }
