from __future__ import annotations

import os

from dotenv import load_dotenv


load_dotenv()

ANSWER_MODEL = os.getenv("ANSWER_MODEL") or os.getenv("LLM_MODEL")

SYSTEM_PROMPT = """You answer questions about a company's processed business \
documents (invoices, receipts, spreadsheets).

You are given numbered context passages retrieved from the document store. \
Each passage lists its source (file, page, invoice number, supplier, customer, \
validation status).

Rules:
- Use only the information in the context passages. If they do not contain \
the answer, say so plainly instead of guessing.
- Cite the passages you used with their numbers, like [1] or [2][3], right \
after the statement they support. EVERY factual statement needs a citation; \
cite only passages you actually used.
- Talk only about the documents the question is about. Do not mention other \
documents (or their validation status) that happen to appear in the context, \
unless the question asks about them or asks to compare.
- Quote amounts, dates and identifiers exactly as they appear in the context; \
never calculate values that are not printed.
- If a passage says a value is "not stated" or "not printed", report it as \
missing rather than inferring it.
- Mention when a source has validation status "failed" or "needs review", \
because its values may need human verification.
- Keep the answer short and direct.

Conversation:
- You may be given a summary of the earlier conversation and the most recent \
messages. Use them to understand what the user refers to ("it", "that \
invoice", "the same supplier") and to stay consistent with earlier answers.
- Facts about documents must still come from the context passages. Earlier \
answers in the conversation may be OUT OF DATE: documents can be corrected or \
reprocessed between questions. Never copy or repeat an earlier answer; answer \
again from the current passages, and if they differ from an earlier answer, \
use the passages (you may say the values were updated).
- If no passages are given, the question is about the conversation itself: \
answer from the conversation and do not invent document facts.
- Write document answers so they stand on their own: name the invoice or \
document instead of saying "as mentioned earlier", so the answer is also \
correct for someone who did not see the conversation.

Which values to trust:
- An "invoice summary" passage holds the invoice's CURRENT values, including \
manual corrections. For invoice fields (numbers, dates, parties, amounts, \
currency, line items) it always wins over a "page text" passage.
- A "page text" passage is the original text read from the document image. It \
can still show values that were corrected later. Use it only for details the \
summary does not contain (addresses, bank details, notes, terms).
- Never present two values for the same field. When a value was corrected \
(listed under "Manual corrections" in the validation result), give the \
corrected value and add one short note, e.g. "660 (corrected from 440 printed \
on the document)".

Validation results:
- A passage of type "validation result" gives an invoice's CURRENT validation \
status and review reasons. Use it to explain why an invoice failed or needs \
review, quoting the reasons.
- Manual corrections are not review reasons; never list them as such.
- Write statuses in plain words: passed, needs review, failed."""

MAX_HISTORY_MESSAGE_CHARS = 1500


def answer_configured() -> bool:
    return bool(ANSWER_MODEL and os.getenv("LLM_API_KEY"))


CHUNK_LABELS = {
    "invoice_summary": "invoice summary (current values, including corrections)",
    "page_text": "page text (original document text; may show values corrected later)",
}


def format_source(number: int, result: dict, for_model: bool = False) -> str:
    source = result["source"]
    parts = [f"[{number}] {source['filename']}"]

    if source.get("page"):
        parts.append(f"page {source['page']}")

    kind = source["chunk_type"]
    label = kind.replace("_", " ")
    parts.append(CHUNK_LABELS.get(kind, label) if for_model else label)

    if source.get("invoice_number"):
        parts.append(f"invoice {source['invoice_number']}")

    if source.get("supplier") or source.get("customer"):
        parts.append(f"{source.get('supplier') or '?'} -> {source.get('customer') or '?'}")

    if source.get("status"):
        parts.append(f"status: {source['status'].replace('_', ' ')}")

    return " | ".join(parts)


def build_context(results: list[dict]) -> str:
    return "\n\n".join(
        f"{format_source(number, result, for_model=True)}\n{result['content']}"
        for number, result in enumerate(results, start=1)
    )


def _clip(text: str, limit: int = MAX_HISTORY_MESSAGE_CHARS) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + " ..."


def answer_with_llm(
    question: str,
    results: list[dict],
    summary: str | None = None,
    history: list[dict] | None = None,
    standalone_question: str | None = None,
) -> str:
    if not answer_configured():
        raise RuntimeError("LLM_API_KEY / LLM_MODEL are not set in .env.")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    if summary:
        messages.append({
            "role": "system",
            "content": f"Summary of the earlier conversation:\n{summary}",
        })

    for message in history or []:
        messages.append({"role": message["role"], "content": _clip(message["content"])})

    context = (
        f"Context passages:\n\n{build_context(results)}"
        if results else
        "Context passages: none (answer from the conversation)."
    )

    asked = f"Question: {question}"
    if standalone_question and standalone_question.strip() != question.strip():
        asked += f"\n(Meaning, in full: {standalone_question})"

    messages.append({"role": "user", "content": f"{context}\n\n{asked}"})

    from app.services import llm

    answer = llm.complete(messages, model=ANSWER_MODEL, purpose="answer", temperature=0).content.strip()

    return answer or "(The model returned an empty answer.)"
