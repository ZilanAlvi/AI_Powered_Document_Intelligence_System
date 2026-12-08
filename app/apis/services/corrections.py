from __future__ import annotations

import logging
import time
from decimal import Decimal

from psycopg.types.json import Jsonb

from app.apis.services import results
from app.db import repository
from app.extraction.extractor import mentions_field
from app.extraction.schemas import parse_decimal
from app.reporting.report import _add_duplicate_issue
from app.services.retrieval.indexing import index_document
from app.validation.validator import validate_invoice


logger = logging.getLogger(__name__)

FIELD_KINDS = {
    "invoice_number": "text",
    "invoice_date": "text",
    "supplier_name": "text",
    "customer_name": "text",
    "currency": "text",
    "subtotal": "number",
    "tax": "number",
    "tax_rate": "number",
    "total": "number",
}

LINE_ITEM_KINDS = {
    "description": "text",
    "quantity": "number",
    "unit_price": "number",
    "amount": "number",
}

STATUS_TO_DB = {"PASSED": "passed", "NEEDS REVIEW": "needs_review", "FAILED": "failed"}


class CorrectionError(ValueError):
    pass


def _coerce(kind: str, value, label: str):
    if value is None:
        return None

    if kind == "text":
        text = " ".join(str(value).split())
        return text or None

    if isinstance(value, bool):
        raise CorrectionError(f"'{label}' must be a number.")

    number, valid = parse_decimal(value)

    if not valid or number is None:
        raise CorrectionError(f"'{label}' is not a valid number: {value!r}.")

    return number


def _same(old, new) -> bool:
    if isinstance(old, Decimal) or isinstance(new, Decimal):
        if old is None or new is None:
            return old is new
        return Decimal(str(old)) == Decimal(str(new))
    return old == new


def _plain(value):
    if isinstance(value, Decimal):
        return Decimal(format(value.normalize(), "f"))
    return value


def _json_value(value):
    return str(_plain(value)) if isinstance(value, Decimal) else value


CONFIRM_REASON = "Confirmed as correct."


def _is_uncertain(invoice: dict, field: str) -> bool:
    details = (invoice.get("field_details") or {}).get(field) or {}
    return field in (invoice["uncertain_fields"] or []) or details.get("status") == "uncertain"


def apply_corrections(conn, invoice_id, fields: dict, line_items: list[dict],
                      corrected_by: str | None, reason: str | None,
                      confirm_fields: list[str] | None = None) -> dict:
    invoice = results.get_invoice_row(conn, invoice_id=invoice_id, for_update=True)

    if invoice is None:
        raise LookupError(f"Invoice {invoice_id} not found.")

    changes = []
    corrected_fields = set()
    confirmed_fields = set()
    confirmed = set()

    for field, raw in (fields or {}).items():
        if field not in FIELD_KINDS:
            raise CorrectionError(
                f"Unknown field '{field}'. Allowed: {', '.join(FIELD_KINDS)}."
            )

        new = _coerce(FIELD_KINDS[field], raw, field)
        old = invoice[field]

        if _same(old, new):
            continue

        conn.execute(f"update invoices set {field} = %s where id = %s", (new, invoice_id))

        if field == "invoice_date":
            conn.execute(
                "update invoices set invoice_date_parsed = %s where id = %s",
                (repository.parse_unambiguous_date(new), invoice_id),
            )

        changes.append((field, None, _json_value(old), _json_value(new)))
        corrected_fields.add(field)
        invoice[field] = new

    for field in dict.fromkeys(confirm_fields or []):
        if field not in FIELD_KINDS:
            raise CorrectionError(
                f"Unknown field '{field}'. Allowed: {', '.join(FIELD_KINDS)}."
            )
        if field in corrected_fields:
            continue
        if invoice[field] is None:
            raise CorrectionError(
                f"'{field}' is empty, so there is nothing to confirm; enter its value instead."
            )
        if not _is_uncertain(invoice, field):
            raise CorrectionError(f"'{field}' is not marked uncertain; nothing to confirm.")

        value = _json_value(invoice[field])
        changes.append((field, None, value, value))
        confirmed_fields.add(field)
        confirmed.add(field)

    existing = {item["line_no"]: item for item in results.get_line_items(conn, invoice_id)}
    next_line_no = max(existing, default=0) + 1
    seen = set()

    for change in line_items or []:
        line_no = change.get("line_no")

        if line_no is not None:
            if line_no in seen:
                raise CorrectionError(f"Line item {line_no} appears more than once.")
            seen.add(line_no)
        values = {k: v for k, v in change.items() if k in LINE_ITEM_KINDS}
        unknown = set(change) - set(LINE_ITEM_KINDS) - {"line_no", "delete", "confirm"}

        if unknown:
            raise CorrectionError(
                f"Unknown line item field(s): {', '.join(sorted(unknown))}."
            )

        to_confirm = list(dict.fromkeys(change.get("confirm") or []))
        if to_confirm and (line_no is None or line_no not in existing):
            raise CorrectionError(f"Line item {line_no} does not exist, so it cannot be confirmed.")
        bad = [name for name in to_confirm if name not in LINE_ITEM_KINDS]
        if bad:
            raise CorrectionError(
                f"Unknown line item field(s) to confirm: {', '.join(bad)}. "
                f"Allowed: {', '.join(LINE_ITEM_KINDS)}."
            )

        if change.get("delete"):
            item = existing.get(line_no)
            if item is None:
                raise CorrectionError(f"Line item {line_no} does not exist.")

            conn.execute("delete from line_items where id = %s", (item["id"],))
            changes.append((
                f"line_items[{line_no}]", None,
                {k: _json_value(item[k]) for k in LINE_ITEM_KINDS}, None,
            ))
            del existing[line_no]
            continue

        coerced = {
            name: _coerce(kind, values[name], f"line_items[{line_no}].{name}")
            for name, kind in LINE_ITEM_KINDS.items() if name in values
        }

        if line_no is None or line_no not in existing:
            if not coerced:
                raise CorrectionError("A new line item needs at least one value.")

            line_no = line_no or next_line_no
            next_line_no = max(next_line_no, line_no + 1)
            seen.add(line_no)

            conn.execute(
                """
                insert into line_items (invoice_id, line_no, description, quantity,
                                        unit_price, amount)
                values (%s, %s, %s, %s, %s, %s)
                """,
                (invoice_id, line_no, coerced.get("description"), coerced.get("quantity"),
                 coerced.get("unit_price"), coerced.get("amount")),
            )
            changes.append((
                f"line_items[{line_no}]", None, None,
                {k: _json_value(v) for k, v in coerced.items()},
            ))
            existing[line_no] = {"line_no": line_no}
            continue

        item = existing[line_no]
        uncertain = list(item["uncertain_fields"] or [])

        for name, new in coerced.items():
            if _same(item[name], new):
                continue

            conn.execute(
                f"update line_items set {name} = %s where id = %s", (new, item["id"])
            )
            changes.append((f"line_items[{line_no}].{name}", item["id"],
                            _json_value(item[name]), _json_value(new)))
            uncertain = [f for f in uncertain if f != name]
            item[name] = new

        for name in to_confirm:
            if name in coerced:
                continue
            if item[name] is None:
                raise CorrectionError(
                    f"Line item {line_no} {name} is empty, so there is nothing to confirm."
                )
            if name not in uncertain:
                raise CorrectionError(
                    f"Line item {line_no} {name} is not marked uncertain; nothing to confirm."
                )
            value = _json_value(item[name])
            label = f"line_items[{line_no}].{name}"
            changes.append((label, item["id"], value, value))
            confirmed.add(label)
            uncertain = [f for f in uncertain if f != name]

        if uncertain != list(item["uncertain_fields"] or []):
            conn.execute("update line_items set uncertain_fields = %s where id = %s",
                         (uncertain, item["id"]))

    if not changes:
        return {"changed": 0, "changes": []}

    with conn.cursor() as cur:
        cur.executemany(
            """
            insert into corrections
                (invoice_id, line_item_id, field, old_value, new_value, corrected_by, reason)
            values (%s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (invoice_id, line_item_id, field, Jsonb(old), Jsonb(new), corrected_by,
                 (reason or CONFIRM_REASON) if field in confirmed else reason)
                for field, line_item_id, old, new in changes
            ],
        )

    _update_field_details(conn, invoice, corrected_fields, corrected_by, reason,
                          confirmed_fields)
    outcome = revalidate(conn, invoice_id, corrected_fields | confirmed_fields, corrected_by)

    repository.add_event(
        conn, invoice["document_id"], "correction", "succeeded",
        details={
            "invoice_id": invoice_id,
            "fields": [field for field, *_ in changes if field not in confirmed],
            "confirmed": sorted(confirmed),
            "corrected_by": corrected_by,
            "status": outcome["status"],
        },
    )

    step = time.perf_counter()
    try:
        with conn.transaction():
            chunks = index_document(conn, invoice["document_id"])
        repository.add_event(conn, invoice["document_id"], "indexing", "succeeded",
                             time.perf_counter() - step, {"chunks": chunks})
        outcome["search_reindexed"] = True
    except Exception as exc:
        logger.exception("Re-indexing after correction failed for %s", invoice_id)
        repository.add_event(conn, invoice["document_id"], "indexing", "failed",
                             time.perf_counter() - step, {"error": str(exc)})
        outcome["search_reindexed"] = False
        outcome["search_error"] = str(exc)

    return {
        "changed": len(changes),
        "changes": [
            {"field": field, "old_value": old, "new_value": new,
             "action": "confirmed" if field in confirmed else "corrected"}
            for field, _, old, new in changes
        ],
        **outcome,
    }


def _update_field_details(conn, invoice: dict, corrected: set, corrected_by, reason,
                          confirmed: set = frozenset()):
    details = dict(invoice.get("field_details") or {})

    for field in confirmed:
        entry = dict(details.get(field) or {})
        entry.update({
            "value": _json_value(invoice[field]),
            "status": "confirmed",
            "confirmed_by": corrected_by,
            "uncertainty_note": entry.get("note"),
            "note": reason or CONFIRM_REASON,
        })
        details[field] = entry

    for field in corrected:
        previous = details.get(field) or {}
        value = invoice[field]
        entry = {
            "value": _json_value(value),
            "status": "corrected" if value is not None else "missing",
            "corrected_by": corrected_by,
            "note": reason or "Corrected manually.",
            "original_value": previous.get("original_value", previous.get("value")),
        }
        details[field] = entry

    conn.execute(
        "update invoices set field_details = %s where id = %s",
        (Jsonb(repository._json_safe(details)), invoice["id"]),
    )


def revalidate(conn, invoice_id, corrected_fields: set, reviewed_by: str | None) -> dict:
    invoice = results.get_invoice_row(conn, invoice_id=invoice_id)
    items = results.get_line_items(conn, invoice_id)

    uncertain = [
        name for name in invoice["uncertain_fields"] or []
        if not name.startswith("line_items[") and name not in corrected_fields
    ] + [
        f"line_items[{index}].{name}"
        for index, item in enumerate(items)
        for name in item["uncertain_fields"] or []
    ]

    missing = [
        name for name in FIELD_KINDS
        if invoice[name] is None
        and (name in (invoice["missing_fields"] or []) or name in corrected_fields)
        and name != "tax_rate"
    ]

    open_fields = set(uncertain) | set(missing)
    previous_reasons = invoice["review_reasons"] or []
    kept_reasons = [
        reason for reason in previous_reasons
        if any(mentions_field(reason, field.split(".")[0].split("[")[0]) for field in open_fields)
    ]

    data = {
        name: _plain(invoice[name]) for name in FIELD_KINDS
    } | {
        "supplier_basis": invoice["supplier_basis"],
        "line_items": [
            {k: _plain(item[k]) for k in LINE_ITEM_KINDS} for item in items
        ],
        "uncertain_fields": uncertain,
        "missing_fields": missing,
        "requires_review": bool(kept_reasons),
    }

    validation = validate_invoice(data)

    duplicate = repository.find_duplicate_invoice(
        conn, invoice["supplier_name"], invoice["invoice_number"],
        exclude_document_id=invoice["document_id"],
    )
    if duplicate:
        _add_duplicate_issue(validation, duplicate)

    issues = validation.get("issues") or []
    errors = [i for i in issues if i.get("severity") == "error"]
    warnings = [i for i in issues if i.get("severity") == "warning"] + [
        {"code": "CHECK_NOT_RUN", "field": None, "message": note, "severity": "warning"}
        for note in validation.get("notes") or []
    ]

    if errors:
        status = "FAILED"
    elif warnings or kept_reasons:
        status = "NEEDS REVIEW"
    else:
        status = "PASSED"

    reasons = [error["message"] for error in errors] + kept_reasons
    for warning in warnings:
        if warning["code"] == "UNCERTAIN_EXTRACTION":
            continue
        explained = warning.get("field") and any(
            mentions_field(reason, warning["field"]) for reason in kept_reasons
        )
        if not explained and warning["message"] not in reasons:
            reasons.append(warning["message"])

    conn.execute(
        """
        update invoices
        set status = %s, requires_review = %s, review_reasons = %s,
            uncertain_fields = %s, missing_fields = %s,
            duplicate_of_invoice_id = %s,
            reviewed_at = now(), reviewed_by = %s
        where id = %s
        """,
        (
            STATUS_TO_DB[status], status != "PASSED", Jsonb(reasons),
            uncertain, missing,
            duplicate["id"] if duplicate else None,
            reviewed_by, invoice_id,
        ),
    )

    conn.execute("delete from validation_issues where invoice_id = %s", (invoice_id,))

    with conn.cursor() as cur:
        rows = [
            (invoice_id, issue["code"], issue.get("field"), issue["severity"], issue["message"])
            for issue in errors + warnings
        ]
        if rows:
            cur.executemany(
                "insert into validation_issues (invoice_id, code, field, severity, message) "
                "values (%s, %s, %s, %s, %s)",
                rows,
            )

    return {
        "status": status,
        "requires_review": status != "PASSED",
        "errors": [e["message"] for e in errors],
        "warnings": [w["message"] for w in warnings],
    }
