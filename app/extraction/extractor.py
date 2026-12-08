import json
import logging
import os
import re
import time

from functools import lru_cache
from typing import Any, get_args

from openai import OpenAI
from pydantic import ValidationError

from dotenv import load_dotenv

from app.extraction.schemas import (
    InvoiceExtraction,
    SupplierBasis,
    parse_decimal,
)
from app.extraction.prompts import (
    SYSTEM_PROMPT,
    build_extraction_prompt,
)

load_dotenv()

logger = logging.getLogger(__name__)


TEXT_FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "currency",
]

NUMERIC_FIELDS = [
    "subtotal",
    "tax",
    "tax_rate",
    "total",
]

LINE_ITEM_TEXT_FIELDS = ["description"]

LINE_ITEM_NUMERIC_FIELDS = [
    "quantity",
    "unit_price",
    "amount",
]

IMPORTANT_FIELDS = [
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "total",
]

SUPPLIER_BASES = set(get_args(SupplierBasis))

WEAK_SUPPLIER_BASES = {"payment_details"}


@lru_cache(maxsize=1)
def get_llm_client() -> OpenAI:
    api_key = os.getenv("LLM_API_KEY")

    if not api_key:
        raise ValueError(
            "LLM_API_KEY environment variable is not configured."
        )

    client_args = {
        "api_key": api_key,
        "timeout": 120.0,
        "max_retries": 2,
    }

    base_url = os.getenv("LLM_BASE_URL")

    if base_url:
        client_args["base_url"] = base_url

    return OpenAI(**client_args)


def unwrap_value(value: Any) -> tuple[Any, Any]:
    if isinstance(value, dict) and "value" in value:
        return value.get("value"), value.get("evidence")

    return value, None


def normalize_evidence(evidence: Any) -> list[dict]:
    if evidence is None:
        return []

    if isinstance(evidence, str):
        quote = evidence.strip()
        return [{"quote": quote}] if quote else []

    if isinstance(evidence, dict):
        quote = evidence.get(
            "quote", evidence.get("text", evidence.get("evidence"))
        )

        if not isinstance(quote, str) or not quote.strip():
            return []

        item = {"quote": quote.strip()}

        for key in ("page_number", "sheet_name", "cell_reference"):
            if evidence.get(key) is not None:
                item[key] = evidence[key]

        return [item]

    if isinstance(evidence, list):
        normalized = []

        for item in evidence:
            normalized.extend(normalize_evidence(item))

        return normalized

    return []


FIELD_KEYWORDS = {
    "invoice_number": ["invoice_number", "invoice number"],
    "invoice_date": ["invoice_date", "invoice date"],
    "supplier_name": ["supplier"],
    "customer_name": ["customer"],
    "subtotal": ["'subtotal'"],
    "tax": ["tax amount", "'tax'"],
    "tax_rate": ["'tax_rate'"],
    "total": ["'total'"],
    "currency": ["currency"],
}


def mentions_field(reason: str, field: str) -> bool:
    keywords = FIELD_KEYWORDS.get(field, [f"'{field}'"])
    text = reason.lower()
    return any(keyword in text for keyword in keywords)


def _canonical(text: Any) -> str:
    return re.sub(r"[^0-9a-z]", "", str(text).lower())


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None

    text = " ".join(str(value).split())

    return text or None


def normalize_llm_extraction(
    data: dict,
    document_text: str | None = None,
) -> dict:
    if not isinstance(data, dict):
        raise ValueError("LLM response must be a JSON object.")

    normalized: dict[str, Any] = {}
    evidence_output: dict[str, list] = {}

    uncertain_fields = list(data.get("uncertain_fields") or [])
    missing_fields = list(data.get("missing_fields") or [])
    llm_reasons = [
        str(reason) for reason in (data.get("review_reasons") or []) if reason
    ]
    review_reasons = []
    explained_fields: set[str] = set()
    unreadable_numbers: set[str] = set()
    requires_review = bool(data.get("requires_review", False))

    def flag(field: str, reason: str):
        nonlocal requires_review
        requires_review = True

        if field not in uncertain_fields:
            uncertain_fields.append(field)

        review_reasons.append(reason)
        explained_fields.add(field)


    aliases = {
        "tax": ("tax_amount",),
        "supplier_name": ("vendor_name", "seller_name"),
        "customer_name": ("buyer_name", "client_name"),
    }

    nested_party = {"supplier_name": "supplier", "customer_name": "customer"}

    for field in TEXT_FIELDS + NUMERIC_FIELDS:
        raw = data.get(field)

        for alias in aliases.get(field, ()):
            if raw is None:
                raw = data.get(alias)

        if raw is None and field in nested_party:
            party = data.get(nested_party[field])
            if isinstance(party, dict):
                raw = party.get("name")

        value, evidence = unwrap_value(raw)
        normalized[field] = value

        field_evidence = normalize_evidence(evidence)
        if field_evidence:
            evidence_output[field] = field_evidence

    extra_evidence = data.get("evidence")

    if isinstance(extra_evidence, dict):
        for field, items in extra_evidence.items():
            current = evidence_output.get(field, [])
            evidence_output[field] = current + [
                item for item in normalize_evidence(items) if item not in current
            ]

    for field in TEXT_FIELDS:
        normalized[field] = _clean_text(normalized[field])


    supplier_raw = data.get("supplier_name")
    basis = (
        supplier_raw.get("basis") if isinstance(supplier_raw, dict) else None
    ) or data.get("supplier_basis")
    basis = str(basis).strip().lower() if basis else None

    if basis not in SUPPLIER_BASES:
        basis = None

    if normalized["supplier_name"] is None:
        basis = None

    elif basis is None:
        flag(
            "supplier_name",
            "The supplier was returned without stating how it was identified.",
        )

    elif basis in WEAK_SUPPLIER_BASES:
        flag(
            "supplier_name",
            "The supplier was inferred from payment details only "
            f"({normalized['supplier_name']!r}); no supplier label, "
            "letterhead or registration name was found.",
        )

    normalized["supplier_basis"] = basis


    line_items = data.get("line_items") or []

    if not isinstance(line_items, list):
        line_items = []
        requires_review = True
        review_reasons.append("LLM returned line_items in an unexpected format.")

    normalized_line_items = []

    for index, line_item in enumerate(line_items):
        if not isinstance(line_item, dict):
            requires_review = True
            review_reasons.append(
                f"Line item {index + 1} has an invalid structure."
            )
            continue

        item = {}
        item_evidence = []

        for field in LINE_ITEM_TEXT_FIELDS + LINE_ITEM_NUMERIC_FIELDS:
            raw = line_item.get(field)

            if field == "amount" and raw is None:
                raw = line_item.get("line_total")

            value, evidence = unwrap_value(raw)
            item[field] = value
            item_evidence.extend(normalize_evidence(evidence))

        item["description"] = _clean_text(item["description"])
        item_evidence.extend(normalize_evidence(line_item.get("evidence")))

        unique = []
        for entry in item_evidence:
            if entry not in unique:
                unique.append(entry)

        item["evidence"] = unique
        normalized_line_items.append(item)

    normalized["line_items"] = normalized_line_items


    if document_text:
        document_key = _canonical(document_text)

        for field in ("invoice_number", "supplier_name", "customer_name"):
            value = normalized.get(field)

            if value and _canonical(value) not in document_key:
                normalized[field] = None
                if field == "supplier_name":
                    normalized["supplier_basis"] = None

                flag(
                    field,
                    f"'{field}' value {value!r} was not found in the "
                    "document text and was discarded.",
                )


    supplier = normalized.get("supplier_name")
    customer = normalized.get("customer_name")

    if supplier and customer and _canonical(supplier) == _canonical(customer):
        flag(
            "supplier_name",
            f"Supplier and customer were both identified as {supplier!r}; "
            "the roles could not be separated.",
        )


    currency = normalized.get("currency")
    quotes = [
        item.get("quote", "").strip()
        for item in evidence_output.get("currency", [])
    ]
    symbol_only = bool(quotes) and all(
        re.fullmatch(r"[^\w\s]+", quote or "") for quote in quotes
    )

    if currency:
        normalized["currency"] = currency.upper()

    if symbol_only:
        normalized["currency"] = None
        flag(
            "currency",
            f"Only the symbol {quotes[0]!r} is shown; the currency code "
            "is not stated explicitly.",
        )


    def check_number(container: dict, key: str, label: str):
        raw = container.get(key)
        number, valid = parse_decimal(raw)

        if valid:
            container[key] = number
        else:
            container[key] = None
            unreadable_numbers.add(label)
            flag(label, f"'{label}' value {raw!r} is not a readable number.")

    for field in NUMERIC_FIELDS:
        check_number(normalized, field, field)

    for index, item in enumerate(normalized_line_items):
        for field in LINE_ITEM_NUMERIC_FIELDS:
            check_number(item, field, f"line_items[{index}].{field}")


    for field in IMPORTANT_FIELDS:
        if normalized.get(field) is None:
            requires_review = True

            if field not in uncertain_fields and field not in missing_fields:
                missing_fields.append(field)

            already_explained = field in explained_fields or any(
                mentions_field(reason, field) for reason in llm_reasons
            )

            if not already_explained:
                review_reasons.append(
                    f"Important field '{field}' could not be extracted."
                )

    if normalized.get("tax") is None and "tax" not in unreadable_numbers:
        requires_review = True
        uncertain_fields = [field for field in uncertain_fields if field != "tax"]

        if "tax" not in missing_fields:
            missing_fields.append("tax")

        if normalized.get("tax_rate") is not None:
            review_reasons.append(
                "Tax amount is not printed; only a tax rate of "
                f"{normalized['tax_rate']}% is shown. The amount was not "
                "calculated."
            )
        else:
            review_reasons.append("No tax amount was found on the invoice.")

        explained_fields.add("tax")

    review_reasons = [
        reason for reason in llm_reasons
        if not any(mentions_field(reason, field) for field in explained_fields)
    ] + review_reasons

    missing_fields = [field for field in missing_fields if field != "tax_rate"]

    missing_fields = [
        field for field in missing_fields if field not in uncertain_fields
    ]

    normalized["evidence"] = {
        field: items
        for field, items in evidence_output.items()
        if field in normalized
    }
    normalized["uncertain_fields"] = list(dict.fromkeys(uncertain_fields))
    normalized["missing_fields"] = list(dict.fromkeys(missing_fields))
    normalized["requires_review"] = requires_review
    normalized["review_reasons"] = list(dict.fromkeys(review_reasons))


    detected_type = str(data.get("document_type") or "invoice").strip().lower()
    normalized["document_type"] = "invoice"

    if detected_type != "invoice":
        normalized["requires_review"] = True
        normalized["review_reasons"].append(
            f"The model classified this document as '{detected_type}', "
            "not as an invoice."
        )

    return normalized


def extract_invoice(
    document: dict,
    client: OpenAI | None = None,
) -> InvoiceExtraction:
    if not isinstance(document, dict):
        raise TypeError("Document must be a dictionary.")

    if document.get("status") == "empty":
        raise ValueError(
            "Cannot extract invoice information from an empty document."
        )

    if (
        not document.get("text")
        and not document.get("tables")
        and not document.get("sheets")
    ):
        raise ValueError(
            "Document contains no usable content for extraction."
        )

    from app.services import llm

    model = os.getenv("LLM_MODEL")

    if not model:
        raise ValueError(
            "LLM_MODEL environment variable is not configured."
        )

    filename = document.get("filename", "unknown")

    logger.info("Starting invoice extraction: %s", filename)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_extraction_prompt(document)},
    ]

    try:
        extracted_data = None

        for attempt in (1, 2):
            started = time.perf_counter()

            if client is not None:
                response = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=0,
                    response_format={"type": "json_object"},
                )
                response_content = response.choices[0].message.content
                used_model = model
            else:
                result = llm.complete(messages, model=model, purpose=f"extraction of {filename}",
                                      temperature=0, response_format={"type": "json_object"})
                response, response_content, used_model = result.raw, result.content, result.model

            logger.info(
                "LLM call %d for %s with %s took %.2fs (usage: %s)",
                attempt,
                filename,
                used_model,
                time.perf_counter() - started,
                getattr(response, "usage", None),
            )

            try:
                if not response_content:
                    raise ValueError("LLM returned an empty response.")

                extracted_data = json.loads(response_content)

                if not isinstance(extracted_data, dict):
                    raise ValueError("LLM response must contain a JSON object.")

                break

            except (json.JSONDecodeError, ValueError):
                if attempt == 2:
                    raise

                logger.warning(
                    "Invalid JSON from LLM for %s; retrying once.", filename
                )

        canonical_data = normalize_llm_extraction(
            extracted_data,
            document_text=document.get("text"),
        )

        result = InvoiceExtraction.model_validate(canonical_data)

        logger.info("Invoice extraction completed: %s", filename)

        return result

    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        logger.exception("Invalid extraction output for %s", filename)

        raise ValueError(
            f"LLM returned invalid invoice extraction data: {exc}"
        ) from exc

    except Exception:
        logger.exception("Invoice extraction failed: %s", filename)
        raise
