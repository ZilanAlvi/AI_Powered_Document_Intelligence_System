from __future__ import annotations

from datetime import date
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.apis.deps import get_conn
from app.apis.schemas import CorrectionRequest
from app.apis.services import results
from app.apis.services.corrections import CorrectionError, apply_corrections


router = APIRouter(prefix="/invoices", tags=["invoices"])


def _invoice_or_404(conn, invoice_id) -> dict:
    invoice = results.get_invoice_row(conn, invoice_id=invoice_id)
    if invoice is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Invoice {invoice_id} not found.")
    return invoice


@router.get("", summary="List and filter extracted invoices")
def list_invoices(
    status_filter: Optional[Literal["passed", "needs_review", "failed"]] = Query(None, alias="status"),
    requires_review: Optional[bool] = None,
    supplier: Optional[str] = Query(None, description="Supplier name contains."),
    customer: Optional[str] = Query(None, description="Customer name contains."),
    invoice_number: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    min_total: Optional[float] = None,
    max_total: Optional[float] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    filters = {
        "status": status_filter, "requires_review": requires_review,
        "supplier": supplier, "customer": customer, "invoice_number": invoice_number,
        "date_from": date_from, "date_to": date_to,
        "min_total": min_total, "max_total": max_total,
    }
    return results.list_invoices(conn, filters, limit, offset)


@router.get("/{invoice_id}", summary="Invoice fields, line items and validation")
def get_invoice(invoice_id: UUID, conn=Depends(get_conn)):
    return results.invoice_result(conn, _invoice_or_404(conn, invoice_id))


@router.patch(
    "/{invoice_id}",
    summary="Correct extracted values (re-validates and re-indexes)",
    responses={422: {"description": "Unknown field or unreadable value."}},
)
def correct_invoice(invoice_id: UUID, body: CorrectionRequest, conn=Depends(get_conn)):
    """
    Set invoice fields and/or change, add or delete line items. Every change
    is recorded with its old and new value. The invoice is then validated
    again, so its status and issues reflect the corrected values, and its
    search entries are rebuilt.
    """

    _invoice_or_404(conn, invoice_id)

    try:
        outcome = apply_corrections(
            conn,
            invoice_id,
            body.fields,
            [item.model_dump(exclude_unset=True) for item in body.line_items],
            body.corrected_by,
            body.reason,
            body.confirm_fields,
        )
    except CorrectionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))

    if not outcome["changed"]:
        return {"changed": 0, "message": "No values differ from the stored ones.",
                "result": results.invoice_result(conn, _invoice_or_404(conn, invoice_id))}

    return {
        **outcome,
        "result": results.invoice_result(conn, _invoice_or_404(conn, invoice_id)),
    }


@router.get("/{invoice_id}/corrections", summary="History of manual corrections")
def list_corrections(invoice_id: UUID, conn=Depends(get_conn)):
    _invoice_or_404(conn, invoice_id)
    return {"invoice_id": invoice_id, "corrections": results.get_corrections(conn, invoice_id)}
