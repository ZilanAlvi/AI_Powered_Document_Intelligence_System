from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.apis.deps import get_conn
from app.services.conversation import memory


router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", summary="List conversations (most recent first)")
def list_conversations(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    return {
        "items": [
            {key: conversation[key] for key in
             ("id", "title", "message_count", "created_at", "updated_at")}
            for conversation in memory.list_conversations(conn, limit, offset)
        ]
    }


@router.get("/{conversation_id}", summary="Messages, running summary and focus documents")
def get_conversation(conversation_id: UUID, conn=Depends(get_conn)):
    conversation = memory.get_conversation(conn, conversation_id)

    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Conversation {conversation_id} not found.")

    return {
        "id": conversation["id"],
        "title": conversation["title"],
        "summary": conversation["summary"],
        "summarized_messages": conversation["summarized_until"],
        "focus_documents": memory.focus_documents(conn, conversation["focus_document_ids"]),
        "messages": memory.get_messages(conn, conversation_id),
        "created_at": conversation["created_at"],
        "updated_at": conversation["updated_at"],
    }


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete a conversation and its messages")
def delete_conversation(conversation_id: UUID, conn=Depends(get_conn)):
    if not memory.delete_conversation(conn, conversation_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Conversation {conversation_id} not found.")
