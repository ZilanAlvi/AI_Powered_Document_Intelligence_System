from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from statistics import mean

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

DEFAULT_JUDGE_MODEL = "gemini-3-flash-preview"

JUDGE_PROMPT = """You are a strict fact-checking judge for a document question-answering system.

You get numbered CONTEXT PASSAGES (the only evidence) and an ANSWER that was written from them.

Task:
1. Split the ANSWER into atomic factual claims: each claim states ONE fact (a value, a name, a date, a
   status, a reason, a count). Ignore citation markers like [1], greetings and phrases that only say
   information is missing or unavailable.
2. For each claim decide:
   - "supported": the passages state it, or it follows directly from them without outside knowledge.
     Equivalent number formats ("2,196.50" = "2196.5" = "2.196,50") and paraphrases count as supported.
   - "not_supported": the passages do not contain it, or contradict it. A claim that is plausible but not
     in the passages is NOT supported. A calculation not shown in the passages is NOT supported.
3. For a supported claim, quote the shortest exact text from the passages that supports it.

Return JSON only:
{"claims": [{"claim": "...", "verdict": "supported" | "not_supported", "quote": "exact passage text or empty",
             "reason": "one short sentence"}]}
If the answer makes no factual claims, return {"claims": []}."""


def judge_configured() -> bool:
    return bool(os.getenv("JUDGE_API_KEY"))


def judge_model() -> str:
    return os.getenv("JUDGE_MODEL") or DEFAULT_JUDGE_MODEL


DEFAULT_JUDGE_FALLBACKS = "gemini-3.5-flash,fallback:openai/gpt-oss-120b"


def judge_models() -> list[str]:
    fallbacks = os.getenv("JUDGE_FALLBACK_MODELS", DEFAULT_JUDGE_FALLBACKS)
    models = [judge_model()] + [m.strip() for m in fallbacks.split(",") if m.strip()]
    answering = os.getenv("ANSWER_MODEL") or os.getenv("LLM_MODEL")
    return [m for i, m in enumerate(models) if m not in models[:i] and m != answering]


def _unavailable(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(token in text for token in ("429", "rate", "quota", "resource_exhausted", "404", "not found",
                                           "503", "unavailable", "timed out", "timeout"))


@lru_cache(maxsize=1)
def judge_client() -> OpenAI:
    key = os.getenv("JUDGE_API_KEY")
    if not key:
        raise RuntimeError("JUDGE_API_KEY is not set in .env.")
    return OpenAI(api_key=key, base_url=os.getenv("JUDGE_BASE_URL") or os.getenv("LLM_BASE_URL"),
                  timeout=60.0, max_retries=2)


def _flat(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())


def quote_in_passages(quote: str, evidence: str) -> bool:
    pieces = [_flat(piece) for piece in re.split(r"\||\.\.\.|…|\n", quote or "")]
    pieces = [piece for piece in pieces if piece]
    return bool(pieces) and all(piece in evidence for piece in pieces)


def format_passages(passages: list[dict]) -> str:
    blocks = []
    for number, passage in enumerate(passages, start=1):
        source = passage.get("source") or {}
        header = f"[{number}] {source.get('filename', '')} ({source.get('chunk_type', 'passage')})".strip()
        blocks.append(f"{header}\n{passage.get('content') or passage.get('text') or ''}")
    return "\n\n".join(blocks)


def strip_citations(answer: str) -> str:
    return re.sub(r"\s*\[\d+\](\[\d+\])*", "", answer)


def judge_faithfulness(answer: str, passages: list[dict], client: OpenAI | None = None,
                       model: str | None = None) -> dict:
    if model is None:
        errors = []
        for candidate in judge_models():
            try:
                if candidate.startswith("fallback:"):
                    if not os.getenv("FALLBACK_LLM_API_KEY"):
                        continue
                    from app.services.llm import fallback_client
                    result = _judge_with(answer, passages, client or fallback_client(), candidate.split(":", 1)[1])
                    result["judge_model"] = candidate
                    return result
                return _judge_with(answer, passages, client or judge_client(), candidate)
            except Exception as exc:
                if not _unavailable(exc):
                    raise
                errors.append(f"{candidate}: {exc}")
        raise RuntimeError("Every judge model is unavailable (rate limit?): " + " | ".join(errors))
    return _judge_with(answer, passages, client or judge_client(), model)


def _judge_with(answer: str, passages: list[dict], client: OpenAI, model: str) -> dict:
    messages = [
        {"role": "system", "content": JUDGE_PROMPT},
        {"role": "user", "content": f"CONTEXT PASSAGES:\n\n{format_passages(passages)}\n\n"
                                    f"ANSWER:\n{strip_citations(answer)}"},
    ]

    data = None
    for attempt in (1, 2):
        response = client.chat.completions.create(
            model=model, messages=messages, temperature=0,
            response_format={"type": "json_object"},
        )
        try:
            data = json.loads(response.choices[0].message.content or "")
            if isinstance(data, dict) and isinstance(data.get("claims"), list):
                break
        except json.JSONDecodeError:
            pass
        if attempt == 2:
            raise ValueError("The judge did not return valid JSON.")

    evidence = _flat(" ".join(passage.get("content") or passage.get("text") or "" for passage in passages))
    claims = []
    for item in data["claims"]:
        if not isinstance(item, dict) or not item.get("claim"):
            continue
        supported = item.get("verdict") == "supported"
        quote = str(item.get("quote") or "")
        quote_found = quote_in_passages(quote, evidence)
        if supported and not quote_found:
            supported = False
            item["reason"] = f"Judge's quote not found in the passages. {item.get('reason', '')}".strip()
        claims.append({"claim": item["claim"], "supported": supported, "quote": quote,
                       "reason": item.get("reason", "")})

    if not claims:
        return {"faithfulness": None, "claims": [], "supported": 0, "total": 0,
                "note": "no factual claims", "judge_model": model}

    supported_count = sum(claim["supported"] for claim in claims)
    return {"faithfulness": round(supported_count / len(claims), 4), "claims": claims,
            "supported": supported_count, "total": len(claims), "judge_model": model}


def summarize(scores: list[dict | None]) -> dict:
    scored = [score for score in scores if score and score.get("faithfulness") is not None]
    if not scored:
        return {"answers": 0, "faithfulness": None}
    return {
        "answers": len(scored),
        "faithfulness": round(mean(score["faithfulness"] for score in scored), 4),
        "fully_faithful": sum(score["faithfulness"] == 1.0 for score in scored),
        "claims": sum(score["total"] for score in scored),
        "unsupported_claims": sum(score["total"] - score["supported"] for score in scored),
        "not_scored_no_claims": sum(1 for score in scores if score and score.get("faithfulness") is None),
    }
