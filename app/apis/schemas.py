from __future__ import annotations

from datetime import date
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LineItemCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_no: Optional[int] = Field(
        None, ge=1,
        description="Line to change or delete. Omit (or use a new number) to add a line.",
    )
    delete: bool = Field(False, description="Remove this line item.")
    confirm: list[str] = Field(
        default_factory=list,
        description="Uncertain fields of this line whose value is right (kept, marked confirmed).",
    )
    description: Optional[str] = None
    quantity: Optional[Any] = Field(None, description="Number, e.g. 2 or \"2\".")
    unit_price: Optional[Any] = Field(None, description="Number, e.g. 100 or \"1,250.00\".")
    amount: Optional[Any] = None


class CorrectionRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "fields": {"subtotal": 600, "currency": "USD"},
                "line_items": [{"line_no": 2, "amount": 100}],
                "confirm_fields": ["supplier_name"],
                "corrected_by": "reviewer@example.com",
                "reason": "Subtotal misread by OCR.",
            }
        },
    )

    fields: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Invoice fields to set: invoice_number, invoice_date, supplier_name, "
            "customer_name, subtotal, tax, tax_rate, total, currency. "
            "null clears a value."
        ),
    )
    line_items: list[LineItemCorrection] = Field(default_factory=list)
    confirm_fields: list[str] = Field(
        default_factory=list,
        description=(
            "Uncertain invoice fields whose extracted value is right: the value is "
            "kept, the field is marked confirmed and the invoice is validated again."
        ),
    )
    corrected_by: Optional[str] = Field(None, max_length=200)
    reason: Optional[str] = Field(None, max_length=2000)


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[Literal["passed", "needs_review", "failed"]] = None
    supplier: Optional[str] = None
    customer: Optional[str] = None
    invoice_number: Optional[str] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    min_total: Optional[float] = None
    max_total: Optional[float] = None
    chunk_type: Optional[Literal["invoice_summary", "page_text"]] = None
    document_id: Optional[str] = None


class AskRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "question": "What was billed to Richard Sanchez?",
                "limit": 5,
            }
        },
    )

    question: str = Field(..., min_length=1, max_length=2000)
    conversation_id: Optional[UUID] = Field(
        None, description="Continue this conversation (memory). Omit to start a new one.",
    )
    focus_document_ids: list[UUID] = Field(
        default_factory=list, max_length=3,
        description="Documents the user is looking at right now (e.g. opened in the UI).",
    )
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    limit: int = Field(5, ge=1, le=20)
    filters: SearchFilters = Field(default_factory=SearchFilters)
