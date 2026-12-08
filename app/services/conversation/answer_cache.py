from __future__ import annotations

import json
import logging
import os
import re

from psycopg.types.json import Jsonb

from app.db.repository import _json_safe
from app.services.retrieval.embedding import to_pgvector


logger = logging.getLogger(__name__)

ENABLED = os.getenv("ANSWER_CACHE", "true").lower() in ("1", "true", "yes")
MIN_SIMILARITY = float(os.getenv("ANSWER_CACHE_MIN_SIMILARITY", "0.85"))
TTL_HOURS = int(os.getenv("ANSWER_CACHE_TTL_HOURS", "168"))
MAX_CANDIDATES = 3

JUDGE_PROMPT = """You decide whether a NEW question about business documents \
asks for exactly the same information as one of the CANDIDATE questions, so \
that the candidate's answer would answer the new question completely and \
correctly.

They are NOT the same if they differ in any of: the document, invoice number, \
person or company, the field asked for (tax vs total vs subtotal; supplier vs \
customer - "who issued X" asks for the supplier, "who was X issued to" asks \
for the customer), status (failed vs passed), dates or periods, amounts, \
conditions, exclusions, or the kind of answer wanted (a list vs a count vs a \
reason). Rewording alone does not make them different.

Reply with JSON only: {"match": <candidate number>} or {"match": null}."""


def normalize(question: str) -> str:
    text = " ".join(question.lower().split())
    return text.rstrip(" ?!.")


def identifiers(question: str) -> set[str]:
    tokens = (token.rstrip(".,/-") for token in re.findall(r"\w*\d[\w.,/-]*", question.lower()))
    return {token.lstrip("0") or "0" for token in tokens}


def scope_key(mode: str, limit: int, filters: dict | None) -> str:
    active = {key: str(value) for key, value in (filters or {}).items()
              if value not in (None, "", [])}
    return f"{mode}|{limit}|{json.dumps(active, sort_keys=True)}"


DATA_CHANGED_AT = """
    coalesce(greatest(
        (select max(updated_at) from documents where status = 'completed'),
        (select max(updated_at) from invoices)
    ), '-infinity'::timestamptz)
"""

FRESH = f"""
    created_at > now() - make_interval(hours => {TTL_HOURS})
    and created_at > {DATA_CHANGED_AT}
"""


def _judge(question: str, candidates: list[dict]) -> dict | None:
    from app.services.retrieval.answer import ANSWER_MODEL

    listing = "\n".join(
        f"{number}. {candidate['question']}"
        for number, candidate in enumerate(candidates, start=1)
    )

    try:
        from app.services import llm

        content = llm.complete(
            [{"role": "system", "content": JUDGE_PROMPT},
             {"role": "user", "content": f"NEW question: {question}\n\nCANDIDATES:\n{listing}"}],
            model=os.getenv("CACHE_JUDGE_MODEL") or ANSWER_MODEL, purpose="answer cache check",
            temperature=0, response_format={"type": "json_object"},
        ).content
        match = json.loads(content or "{}").get("match")
    except Exception:
        logger.warning("Answer cache check failed; answering normally.", exc_info=True)
        return None

    if isinstance(match, int) and 1 <= match <= len(candidates):
        return candidates[match - 1]
    return None


def lookup_exact(conn, question: str, scope: str) -> dict | None:
    if not ENABLED:
        return None

    row = conn.execute(
        f"""
        update answer_cache set hit_count = hit_count + 1, last_hit_at = now()
        where id = (
            select id from answer_cache
            where scope_key = %s and question_normalized = %s and {FRESH}
            order by created_at desc limit 1
        )
        returning id, question, answer, sources, model
        """,
        (scope, normalize(question)),
    ).fetchone()

    return _result(row, similarity=1.0, how="exact") if row else None


def similar_candidates(conn, question: str, vector: list[float] | None,
                       scope: str) -> list[dict]:
    if not ENABLED or vector is None:
        return []

    rows = conn.execute(
        f"""
        select id, question, answer, sources, model,
               1 - (embedding <=> %s::vector) as similarity
        from answer_cache
        where scope_key = %s and {FRESH}
        order by embedding <=> %s::vector
        limit %s
        """,
        (to_pgvector(vector), scope, to_pgvector(vector), MAX_CANDIDATES),
    ).fetchall()

    wanted_ids = identifiers(question)
    return [
        {"row": row, "question": row[1], "similarity": float(row[5])}
        for row in rows
        if float(row[5]) >= MIN_SIMILARITY and identifiers(row[1]) == wanted_ids
    ]


def judge(question: str, candidates: list[dict]) -> dict | None:
    return _judge(question, candidates) if candidates else None


def use(conn, candidate: dict) -> dict:
    conn.execute(
        "update answer_cache set hit_count = hit_count + 1, last_hit_at = now() where id = %s",
        (candidate["row"][0],),
    )
    return _result(candidate["row"], similarity=candidate["similarity"], how="same meaning")


def _result(row, similarity: float, how: str) -> dict:
    return {
        "cache_id": row[0],
        "cached_question": row[1],
        "answer": row[2],
        "sources": row[3],
        "model": row[4],
        "similarity": round(similarity, 3),
        "matched_by": how,
    }


def store(conn, question: str, vector: list[float] | None, scope: str,
          answer: str, sources: list[dict], model: str | None):
    if not ENABLED or vector is None:
        return

    conn.execute(
        f"""
        with purge as (
            delete from answer_cache where not ({FRESH})
        )
        insert into answer_cache
            (question, question_normalized, embedding, scope_key, answer, sources, model)
        values (%s, %s, %s::vector, %s, %s, %s, %s)
        """,
        (question, normalize(question), to_pgvector(vector), scope, answer,
         Jsonb(_json_safe(sources)), model),
    )
