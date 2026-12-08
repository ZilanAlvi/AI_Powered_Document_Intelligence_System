from __future__ import annotations

import logging
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from app.apis.deps import get_conn, get_pool
from app.apis.schemas import AskRequest
from app.services.conversation import chat, memory
from app.services.retrieval.answer import answer_configured
from app.services.retrieval.search_service import hybrid_search, keyword_search, semantic_search


logger = logging.getLogger(__name__)

router = APIRouter(tags=["search"])

SEARCHES = {"hybrid": hybrid_search, "semantic": semantic_search, "keyword": keyword_search}


def _search(conn, query: str, mode: str, limit: int, filters: dict, rerank: bool = False):
    filters = {key: value for key, value in filters.items() if value not in (None, "")}

    try:
        if mode == "hybrid":
            return hybrid_search(query, limit=limit, filters=filters, rerank=rerank, conn=conn)
        return SEARCHES[mode](query, limit=limit, filters=filters, conn=conn)
    except RuntimeError as exc:
        logger.exception("Search failed")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Search failed: {exc}")


@router.get("/search", summary="Search documents (with sources)")
def search(
    q: str = Query(..., min_length=1, max_length=1000, description="Search text."),
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid",
    limit: int = Query(10, ge=1, le=50),
    rerank: bool = Query(False, description="Hybrid only: re-rank with FlashRank if installed."),
    status_filter: Optional[Literal["passed", "needs_review", "failed"]] = Query(None, alias="status"),
    supplier: Optional[str] = None,
    customer: Optional[str] = None,
    invoice_number: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    min_total: Optional[float] = None,
    max_total: Optional[float] = None,
    chunk_type: Optional[Literal["invoice_summary", "page_text"]] = None,
    document_id: Optional[str] = None,
    conn=Depends(get_conn),
):
    """
    * **keyword** — exact words (PostgreSQL full-text search); supports
      "exact phrase", OR and -excluded.
    * **semantic** — meaning (Gemini embeddings + pgvector).
    * **hybrid** — both, merged with Reciprocal Rank Fusion (default).

    Every result includes its source: file, page, invoice, supplier,
    customer, total and validation status.
    """

    filters = {
        "status": status_filter, "supplier": supplier, "customer": customer,
        "invoice_number": invoice_number, "date_from": date_from, "date_to": date_to,
        "min_total": min_total, "max_total": max_total, "chunk_type": chunk_type,
        "document_id": document_id,
    }

    hits = _search(conn, q, mode, limit, filters, rerank)
    return {"query": q, "mode": mode, "count": len(hits), "results": hits}


@router.post(
    "/ask",
    summary="Answer a question from the documents, with memory and cited sources",
    responses={
        404: {"description": "Unknown conversation_id."},
        503: {"description": "No answer model configured."},
    },
)
def ask(body: AskRequest, background: BackgroundTasks, conn=Depends(get_conn)):
    """
    Answers ONLY from retrieved passages, citing them as [1], [2], ...
    matching `sources`.

    **Memory:** send back the returned `conversation_id` to continue the
    conversation. Follow-ups ("and its tax?", "why did it fail?") are
    rewritten into standalone questions using the conversation, and the
    search is focused on the documents being discussed. Long conversations
    are summarized automatically in the background.
    """

    if not answer_configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "LLM_API_KEY / LLM_MODEL are not set.")

    try:
        result = chat.ask(
            conn,
            body.question,
            conversation_id=body.conversation_id,
            mode=body.mode,
            limit=body.limit,
            filters=body.filters.model_dump(),
            focus_document_ids=body.focus_document_ids,
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    except Exception as exc:
        logger.exception("Answer generation failed")
        reason = "the AI service is rate-limited; try again shortly" if "429" in str(exc) else \
            "the AI service did not answer"
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Answer generation failed: {reason}.")

    conn.commit()
    background.add_task(memory.summarize_if_needed, get_pool(), result["conversation_id"])

    return result
