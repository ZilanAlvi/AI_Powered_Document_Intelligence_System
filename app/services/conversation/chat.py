from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor

from app.services import llm
from app.services.conversation import answer_cache, memory
from app.services.retrieval.answer import ANSWER_MODEL, _clip, answer_with_llm, format_source
from app.services.retrieval.embedding import embed_query
from app.services.retrieval.search_service import hybrid_search, keyword_search, semantic_search


logger = logging.getLogger(__name__)

REWRITE_RECENT_MESSAGES = 4

_EMBEDDER = ThreadPoolExecutor(max_workers=4, thread_name_prefix="embed")

REWRITE_PROMPT = """You prepare a user's latest message for a document search \
system, using the conversation so far. Reply with JSON only:

{"standalone_question": string, "about_conversation_only": boolean, "about_focus_documents": boolean}

- standalone_question: the latest message rewritten so it is fully understandable \
WITHOUT the conversation. Replace references ("it", "that invoice", "the second \
one", "same supplier", "why did it fail") with the concrete filenames, invoice \
numbers, supplier or customer names from the conversation. Keep the user's \
intent and wording; do not answer it; do not add facts that are not in the \
conversation. If it already stands on its own, return it unchanged.
- about_conversation_only: true ONLY when the message is about the conversation \
itself, not about document contents: e.g. "summarize what we discussed", "what \
did you say earlier?", "repeat your last answer", "thanks", "hello". Any \
question about documents, invoices, amounts, totals, fields, line items, \
statuses, errors or review reasons is false - EVEN IF the same question was \
already answered earlier, because the documents may have been corrected or \
reprocessed since. When unsure, use false.
- about_focus_documents: true when the message is about one or more of the \
documents currently being discussed (listed below), false when it asks about \
other or all documents."""

SEARCHES = {"hybrid": hybrid_search, "semantic": semantic_search, "keyword": keyword_search}


def _describe_focus(focus: list[dict]) -> str:
    if not focus:
        return "(none)"
    return "\n".join(
        f"- {doc['filename']}: invoice {doc['invoice_number'] or '?'}, "
        f"supplier {doc['supplier'] or '?'}, customer {doc['customer'] or '?'}, "
        f"status {doc['status'] or '?'}"
        for doc in focus
    )


def _normalize(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", " ", text.lower()).strip()


def _asked_before(question: str, standalone: str, mem: dict) -> bool:
    asked = {_normalize(m["content"]) for m in mem["recent"] if m["role"] == "user"}
    return _normalize(question) in asked or _normalize(standalone) in asked


def understand(question: str, mem: dict) -> dict:
    default = {"standalone_question": question, "needs_retrieval": True,
               "about_focus_documents": False, "rewritten": False}

    if not mem["recent"] and not mem["summary"] and not mem["focus"]:
        return default


    recent = "\n".join(
        f"{m['role'].upper()}: {_clip(m['content'], 600)}"
        for m in mem["recent"][-REWRITE_RECENT_MESSAGES:]
    ) or "(none)"

    prompt = (
        f"Summary of earlier conversation:\n{mem['summary'] or '(none)'}\n\n"
        f"Recent messages:\n{recent}\n\n"
        f"Documents currently being discussed:\n{_describe_focus(mem['focus'])}\n\n"
        f"Latest message: {question}"
    )

    try:
        content = llm.complete(
            [{"role": "system", "content": REWRITE_PROMPT}, {"role": "user", "content": prompt}],
            model=ANSWER_MODEL, purpose="question rewriting", temperature=0,
            response_format={"type": "json_object"},
        ).content
        data = json.loads(content or "{}")
    except Exception:
        logger.warning("Question rewriting failed; using the question as asked.", exc_info=True)
        return default | {"about_focus_documents": bool(mem["focus"])}

    standalone = " ".join(str(data.get("standalone_question") or "").split()) or question

    conversation_only = data.get("about_conversation_only") is True
    if conversation_only and _asked_before(question, standalone, mem):
        conversation_only = False

    return {
        "standalone_question": standalone,
        "needs_retrieval": not conversation_only,
        "about_focus_documents": bool(data.get("about_focus_documents")) and bool(mem["focus"]),
        "rewritten": standalone != question,
    }


def clean_filters(filters: dict | None) -> dict:
    return {key: value for key, value in (filters or {}).items() if value not in (None, "", [])}


_FILENAME_HINT = re.compile(r"\.[a-z0-9]{2,5}\b", re.IGNORECASE)


def named_documents(conn, question: str, limit: int = 3) -> list[dict]:
    numbers = sorted(answer_cache.identifiers(question))
    if not numbers and not _FILENAME_HINT.search(question):
        return []

    text = question.lower()
    rows = conn.execute(
        """
        select distinct on (d.id) d.id, d.filename, i.invoice_number, d.created_at
        from documents d
        left join invoices i on i.document_id = d.id
        where d.duplicate_of_document_id is null
          and (
                (i.invoice_number is not null
                 and (coalesce(nullif(ltrim(lower(i.invoice_number), '0'), ''), '0') = any(%s)
                      or (length(i.invoice_number) >= 4
                          and position(lower(i.invoice_number) in %s) > 0)))
             or position(lower(d.filename) in %s) > 0
          )
        """,
        (numbers, text, text),
    ).fetchall()

    def mentioned(word: str | None) -> bool:
        return bool(word) and re.search(
            rf"(?<![\w.-]){re.escape(word.lower())}(?![\w-])", text) is not None

    found = []
    for document_id, filename, number, created_at in rows:
        by_number = number is not None and (
            (number.lower().lstrip("0") or "0") in numbers or mentioned(number))
        if by_number or mentioned(filename):
            found.append((created_at, {"id": str(document_id), "filename": filename}))

    found.sort(key=lambda item: item[0], reverse=True)
    return [doc for _, doc in found[:limit]]


def retrieve(conn, query: str, mode: str, limit: int, filters: dict,
             focus_ids: list, vector: list[float] | None,
             only_focus: bool = False) -> list[dict]:
    filters = clean_filters(filters)

    def run(extra: dict, count: int) -> list[dict]:
        merged_filters = filters | extra
        if mode == "keyword":
            return keyword_search(query, count, merged_filters, conn, match_all=False)
        return SEARCHES[mode](query, count, merged_filters, conn=conn, query_vector=vector)

    hits = run({"document_ids": focus_ids}, limit) if focus_ids else []
    seen = {hit["source"]["chunk_id"] for hit in hits}

    if len(hits) < limit and not (only_focus and focus_ids):
        for hit in run({}, limit):
            if hit["source"]["chunk_id"] not in seen:
                hits.append(hit)
                seen.add(hit["source"]["chunk_id"])

    return hits[:limit]


STATUS_LABELS = {"passed": "PASSED", "needs_review": "NEEDS REVIEW", "failed": "FAILED"}


def _show(value) -> str:
    if value is None or value == "":
        return "empty"
    if isinstance(value, dict):
        return ", ".join(f"{key} {val}" for key, val in value.items())
    return str(value)


def _describe_correction(field, line_no, original, current, _who) -> str:
    name = field.replace("_", " ")
    if line_no:
        name = f"line item {line_no} {name}"
    if original is None:
        return f"{name}: set to {_show(current)} (not on the document)"
    if current is None:
        return f"{name}: {_show(original)} removed"
    return f"{name}: {_show(original)} -> {_show(current)}"


def validation_passages(conn, hits: list[dict], limit: int = 3) -> list[dict]:
    invoice_ids = []
    for hit in hits:
        invoice_id = hit["source"].get("invoice_id")
        if invoice_id and invoice_id not in invoice_ids:
            invoice_ids.append(invoice_id)
    invoice_ids = invoice_ids[:limit]

    if not invoice_ids:
        return []

    rows = conn.execute(
        """
        select i.id, i.invoice_number, i.invoice_date, i.supplier_name, i.customer_name,
               i.total, i.currency, i.status, i.review_reasons, i.reviewed_by,
               d.id, d.filename,
               -- per corrected field: the ORIGINAL value and the CURRENT one
               -- (equal for a field confirmed as correct)
               (select coalesce(json_agg(json_build_array(
                           x.field, x.line_no, x.original, x.current, x.corrected_by)
                           order by x.line_no nulls first, x.field), '[]'::json)
                from (select co.field,
                             (select count(*) from line_items l2
                              where l2.invoice_id = i.id and l2.id <= co.line_item_id) as line_no,
                             (array_agg(co.old_value order by co.created_at, co.id))[1] as original,
                             (array_agg(co.new_value order by co.created_at desc, co.id desc))[1] as current,
                             (array_agg(co.corrected_by order by co.created_at desc, co.id desc))[1] as corrected_by
                      from corrections co
                      where co.invoice_id = i.id
                      group by co.field, co.line_item_id) x)
        from invoices i join documents d on d.id = i.document_id
        where i.id = any(%s::uuid[])
        """,
        (invoice_ids,),
    ).fetchall()

    by_id = {str(row[0]): row for row in rows}
    passages = []

    for invoice_id in invoice_ids:
        row = by_id.get(str(invoice_id))
        if row is None:
            continue

        (_, number, date, supplier, customer, total, currency, status,
         reasons, reviewed_by, document_id, filename, history) = row
        corrections = [item for item in history if item[2] != item[3]]
        confirmations = [item for item in history if item[2] == item[3] and item[2] is not None]
        label = STATUS_LABELS.get(status, status)

        lines = [f"Validation result of invoice {number or '(no number)'} ({filename}): {label}."]
        if reasons:
            lines.append("Review reasons:")
            lines += [f"- {reason}" for reason in reasons]
        else:
            lines.append("No problems were found.")
        if corrections:
            who = reviewed_by or corrections[-1][4] or "a reviewer"
            lines.append(f"Manual corrections by {who} (already included in the "
                         "invoice summary):")
            lines += [f"- {_describe_correction(*item)}" for item in corrections]
        if confirmations:
            who = confirmations[-1][4] or reviewed_by or "a reviewer"
            names = ", ".join(
                (f"line item {line_no} " if line_no else "") + field.split(".")[-1].replace("_", " ")
                for field, line_no, *_ in confirmations
            )
            lines.append(f"Confirmed as correct by {who} (verified, no longer uncertain): {names}.")
        if reviewed_by and not corrections and not confirmations:
            lines.append(f"Values were reviewed manually by {reviewed_by}.")

        passages.append({
            "score": 0.0,
            "match": "validation",
            "content": "\n".join(lines),
            "source": {
                "chunk_id": f"validation:{invoice_id}",
                "chunk_type": "validation_result",
                "page": None,
                "document_id": str(document_id),
                "filename": filename,
                "invoice_id": str(invoice_id),
                "invoice_number": number,
                "invoice_date": date,
                "supplier": supplier,
                "customer": customer,
                "total": float(total) if total is not None else None,
                "currency": currency,
                "status": status,
            },
        })

    return passages


def cited_numbers(answer: str, count: int) -> list[int]:
    numbers = []
    for match in re.finditer(r"\[(\d+)\]", answer):
        number = int(match.group(1))
        if 1 <= number <= count and number not in numbers:
            numbers.append(number)
    return numbers


def ask(conn, question: str, conversation_id=None, mode: str = "hybrid",
        limit: int = 5, filters: dict | None = None,
        focus_document_ids: list | None = None) -> dict:
    timing = {}
    started = time.perf_counter()

    if conversation_id is None:
        conversation = {"id": None, "summary": None, "summarized_until": 0,
                        "focus_document_ids": []}
    else:
        conversation = memory.get_conversation(conn, conversation_id)
        if conversation is None:
            raise LookupError(f"Conversation {conversation_id} not found.")

    focus_ids = memory.merge_focus(focus_document_ids or [], conversation["focus_document_ids"])
    conversation["focus_document_ids"] = focus_ids

    mem = memory.load_memory(conn, conversation)

    step = time.perf_counter()
    intent = understand(question, mem)
    timing["understand"] = round(time.perf_counter() - step, 2)
    standalone = intent["standalone_question"]

    hits, cached, vector, retrieved = [], None, None, False
    answer_model = ANSWER_MODEL
    scope = answer_cache.scope_key(mode, limit, clean_filters(filters))

    named = named_documents(conn, standalone) if intent["needs_retrieval"] else []
    named_ids = [doc["id"] for doc in named]

    def search_documents() -> list[dict]:
        if named_ids:
            target, only = named_ids, True
        else:
            target, only = (focus_ids if intent["about_focus_documents"] else []), False
        found = retrieve(conn, standalone, mode, limit, filters or {}, target, vector, only)
        return found + validation_passages(conn, found)

    if intent["needs_retrieval"]:
        step = time.perf_counter()

        pending = (_EMBEDDER.submit(embed_query, standalone)
                   if mode in ("hybrid", "semantic") else None)

        try:
            cached = answer_cache.lookup_exact(conn, standalone, scope)
            if cached is None:
                vector = pending.result() if pending else None
                candidates = answer_cache.similar_candidates(conn, standalone, vector, scope)

                if candidates:
                    judging = _EMBEDDER.submit(answer_cache.judge, standalone, candidates)
                    hits, retrieved = search_documents(), True
                    chosen = judging.result()
                    if chosen is not None:
                        cached = answer_cache.use(conn, chosen)
        except Exception:
            logger.warning("Answer cache lookup failed; answering normally.", exc_info=True)
            conn.rollback()
            cached, hits, retrieved = None, [], False

        if cached is None and vector is None and pending is not None:
            vector = pending.result()

        timing["cache_lookup"] = round(time.perf_counter() - step, 2)

    if cached:
        answer = cached["answer"]
        sources = cached["sources"]
    else:
        if intent["needs_retrieval"] and not retrieved:
            step = time.perf_counter()
            hits = search_documents()
            timing["retrieve"] = round(time.perf_counter() - step, 2)

        step = time.perf_counter()
        answer = answer_with_llm(question, hits, mem["summary"], mem["recent"], standalone)
        answer_model = llm.last_model() or ANSWER_MODEL
        timing["answer"] = round(time.perf_counter() - step, 2)

        cited = cited_numbers(answer, len(hits))
        sources = [
            {
                "number": number,
                "label": format_source(number, hit),
                "cited": number in cited,
                "score": hit["score"],
                "source": hit["source"],
                "content": hit["content"],
            }
            for number, hit in enumerate(hits, start=1)
        ]

        if hits:
            try:
                answer_cache.store(conn, standalone, vector, scope, answer,
                                   sources, answer_model)
            except Exception:
                logger.warning("Could not store the answer in the cache.", exc_info=True)
                conn.rollback()

    cited_documents = [s["source"]["document_id"] for s in sources if s.get("cited")]
    new_focus = memory.merge_focus(named_ids + cited_documents, focus_ids)

    stored_sources = [
        {key: source[key] for key in ("number", "label", "cited")}
        | {key: source["source"].get(key)
           for key in ("document_id", "filename", "invoice_id", "invoice_number",
                       "chunk_type", "page", "status")}
        for source in sources
    ]

    if cached:
        answer_source = "cache"
    elif intent["needs_retrieval"]:
        answer_source = "generated"
    else:
        answer_source = "memory"

    saved_id = memory.save_turn(conn, conversation["id"], question, standalone, answer,
                                stored_sources, new_focus, answer_source)

    timing["total"] = round(time.perf_counter() - started, 2)

    return {
        "conversation_id": saved_id,
        "question": question,
        "standalone_question": standalone,
        "understood_as_follow_up": intent["rewritten"],
        "searched": intent["needs_retrieval"] and not cached,
        "focused_on": [] if cached else (
            [doc["filename"] for doc in named] if named
            else [doc["filename"] for doc in mem["focus"] if intent["about_focus_documents"]]
        ),
        "answer": answer,
        "answer_source": answer_source,
        "cache": None if not cached else {
            "matched_question": cached["cached_question"],
            "matched_by": cached["matched_by"],
            "similarity": cached["similarity"],
        },
        "model": cached["model"] if cached else answer_model,
        "sources": sources,
        "memory": {
            "summary_used": bool(mem["summary"]),
            "recent_messages_used": len(mem["recent"]),
            "recent_tokens": mem["recent_tokens"],
        },
        "timing_seconds": timing,
    }
