from __future__ import annotations

import logging
import os
import time

from psycopg.types.json import Jsonb

from app.db.repository import _json_safe


logger = logging.getLogger(__name__)

HISTORY_TOKEN_BUDGET = int(os.getenv("HISTORY_TOKEN_BUDGET", "2000"))
HISTORY_MAX_MESSAGES = int(os.getenv("HISTORY_MAX_MESSAGES", "12"))
SUMMARY_KEEP_MESSAGES = int(os.getenv("SUMMARY_KEEP_MESSAGES", "4"))
SUMMARY_MAX_WORDS = int(os.getenv("SUMMARY_MAX_WORDS", "250"))
MAX_FOCUS_DOCUMENTS = 3

CONVERSATION_COLUMNS = [
    "id", "title", "summary", "summarized_until", "focus_document_ids",
    "message_count", "created_at", "updated_at",
]
MESSAGE_COLUMNS = [
    "seq", "role", "content", "standalone_question", "sources", "answer_source",
    "created_at",
]

SUMMARY_PROMPT = f"""You maintain the memory of a conversation between a user \
and an assistant about processed business documents (invoices).

Update the running summary with the new messages. Keep what later questions \
may depend on:
- the user's goals and what they are working on;
- every document discussed: filename, invoice number, supplier, customer;
- key facts and amounts the assistant stated, and which document they came from;
- problems found (validation errors, missing or uncertain values) and \
corrections made or planned;
- open questions and anything left unresolved.
Drop greetings, repetition and wording details. Never add facts that are not \
in the conversation.

Write at most {SUMMARY_MAX_WORDS} words as short bullet points. Output only \
the summary."""


def estimate_tokens(text: str | None) -> int:
    return len(text or "") // 4 + 1


def _conversation(row) -> dict | None:
    return dict(zip(CONVERSATION_COLUMNS, row)) if row else None


def create_conversation(conn, title: str | None = None) -> dict:
    return _conversation(conn.execute(
        f"insert into conversations (title) values (%s) "
        f"returning {', '.join(CONVERSATION_COLUMNS)}",
        (title,),
    ).fetchone())


def get_conversation(conn, conversation_id, for_update: bool = False) -> dict | None:
    return _conversation(conn.execute(
        f"select {', '.join(CONVERSATION_COLUMNS)} from conversations where id = %s"
        + (" for update" if for_update else ""),
        (conversation_id,),
    ).fetchone())


def list_conversations(conn, limit: int = 50, offset: int = 0) -> list[dict]:
    rows = conn.execute(
        f"select {', '.join(CONVERSATION_COLUMNS)} from conversations "
        "order by updated_at desc limit %s offset %s",
        (limit, offset),
    ).fetchall()
    return [_conversation(row) for row in rows]


def delete_conversation(conn, conversation_id) -> bool:
    return conn.execute(
        "delete from conversations where id = %s", (conversation_id,)
    ).rowcount > 0


def get_messages(conn, conversation_id, after_seq: int = 0) -> list[dict]:
    return [
        dict(zip(MESSAGE_COLUMNS, row))
        for row in conn.execute(
            f"select {', '.join(MESSAGE_COLUMNS)} from conversation_messages "
            "where conversation_id = %s and seq > %s order by seq",
            (conversation_id, after_seq),
        ).fetchall()
    ]


def focus_documents(conn, document_ids: list) -> list[dict]:
    if not document_ids:
        return []

    rows = conn.execute(
        """
        select d.id, d.filename, i.invoice_number, i.supplier_name,
               i.customer_name, i.status
        from documents d
        left join lateral (
            select invoice_number, supplier_name, customer_name, status
            from invoices where document_id = d.id order by invoice_index limit 1
        ) i on true
        where d.id = any(%s::uuid[])
        """,
        ([str(value) for value in document_ids],),
    ).fetchall()

    by_id = {
        str(row[0]): {
            "document_id": row[0], "filename": row[1], "invoice_number": row[2],
            "supplier": row[3], "customer": row[4], "status": row[5],
        }
        for row in rows
    }
    return [by_id[str(value)] for value in document_ids if str(value) in by_id]


def merge_focus(new_ids: list, previous_ids: list) -> list:
    merged = []
    for value in list(new_ids) + list(previous_ids):
        if value is not None and str(value) not in [str(v) for v in merged]:
            merged.append(value)
    return merged[:MAX_FOCUS_DOCUMENTS]


def load_memory(conn, conversation: dict) -> dict:
    if conversation["id"] is None:
        return {
            "summary": None, "recent": [], "recent_tokens": 0,
            "focus": focus_documents(conn, conversation["focus_document_ids"]),
        }

    unsummarized = get_messages(conn, conversation["id"], conversation["summarized_until"])

    recent, used = [], 0
    for message in reversed(unsummarized):
        tokens = estimate_tokens(message["content"])
        if recent and (used + tokens > HISTORY_TOKEN_BUDGET * 1.5
                       or len(recent) >= HISTORY_MAX_MESSAGES):
            break
        recent.insert(0, message)
        used += tokens

    while recent and recent[0]["role"] != "user" and len(recent) > 1:
        recent.pop(0)

    return {
        "summary": conversation["summary"],
        "recent": [{"role": m["role"], "content": m["content"]} for m in recent],
        "recent_tokens": used,
        "focus": focus_documents(conn, conversation["focus_document_ids"]),
    }


def save_turn(conn, conversation_id, question: str, standalone: str | None,
              answer: str, sources: list[dict], focus_ids: list,
              answer_source: str = "generated"):
    focus = [str(value) for value in focus_ids]
    standalone = standalone if standalone and standalone != question else None
    messages = """
        insert into conversation_messages
            (conversation_id, seq, role, content, standalone_question, sources, answer_source)
        select c.id, c.message_count - 1, 'user', %(question)s, %(standalone)s,
               '[]'::jsonb, null from c
        union all
        select c.id, c.message_count, 'assistant', %(answer)s, null,
               %(sources)s, %(answer_source)s from c
    """
    params = {
        "question": question, "standalone": standalone, "answer": answer,
        "sources": Jsonb(_json_safe(sources)), "answer_source": answer_source,
        "focus": focus, "title": question[:80], "id": conversation_id,
    }

    if conversation_id is None:
        sql = f"""
            with c as (
                insert into conversations (title, message_count, focus_document_ids)
                values (%(title)s, 2, %(focus)s::uuid[])
                returning id, message_count
            ), m as ({messages})
            select id from c
        """
    else:
        sql = f"""
            with c as (
                update conversations
                set message_count = message_count + 2,
                    focus_document_ids = %(focus)s::uuid[],
                    title = coalesce(title, %(title)s)
                where id = %(id)s
                returning id, message_count
            ), m as ({messages})
            select id from c
        """

    row = conn.execute(sql, params).fetchone()

    if row is None:
        raise LookupError(f"Conversation {conversation_id} not found.")

    return row[0]


def needs_summary(messages: list[dict]) -> bool:
    tokens = sum(estimate_tokens(m["content"]) for m in messages)
    return (
        len(messages) > SUMMARY_KEEP_MESSAGES
        and (tokens > HISTORY_TOKEN_BUDGET or len(messages) > HISTORY_MAX_MESSAGES)
    )


def _summarize(previous: str | None, messages: list[dict]) -> str:
    from app.services.retrieval.answer import ANSWER_MODEL, _clip

    transcript = "\n\n".join(
        f"{m['role'].upper()}: {_clip(m['content'], 2500)}" for m in messages
    )

    from app.services import llm

    result = llm.complete(
        model=os.getenv("SUMMARY_MODEL") or ANSWER_MODEL,
        purpose="conversation summary",
        temperature=0,
        messages=[
            {"role": "system", "content": SUMMARY_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Current summary:\n{previous or '(none yet)'}\n\n"
                    f"New messages:\n\n{transcript}"
                ),
            },
        ],
    )

    return result.content.strip()


def summarize_if_needed(pool, conversation_id) -> bool:
    try:
        with pool.connection() as conn:
            conversation = get_conversation(conn, conversation_id)
            if conversation is None:
                return False

            messages = get_messages(conn, conversation_id, conversation["summarized_until"])

        if not needs_summary(messages):
            return False

        fold = messages[:-SUMMARY_KEEP_MESSAGES]
        started = time.perf_counter()
        summary = _summarize(conversation["summary"], fold)

        if not summary:
            return False

        with pool.connection() as conn:
            updated = conn.execute(
                """
                update conversations
                set summary = %s, summarized_until = %s
                where id = %s and summarized_until = %s
                """,
                (summary, fold[-1]["seq"], conversation_id, conversation["summarized_until"]),
            ).rowcount

        logger.info(
            "Conversation %s: folded %d message(s) into the summary in %.1fs%s.",
            conversation_id, len(fold), time.perf_counter() - started,
            "" if updated else " (discarded: summarized concurrently)",
        )
        return bool(updated)

    except Exception:
        logger.exception("Summarizing conversation %s failed.", conversation_id)
        return False
