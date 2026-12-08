import re
from decimal import Decimal, InvalidOperation
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def parse_decimal(value) -> tuple[Optional[Decimal], bool]:
    if value is None:
        return None, True

    if isinstance(value, bool):
        return None, False

    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value)), True
        except InvalidOperation:
            return None, False

    if not isinstance(value, str):
        return None, False

    text = value.replace(" ", " ").strip()

    if not text:
        return None, True

    negative = (
        (text.startswith("(") and text.endswith(")"))
        or bool(re.match(r"^[^\d]*-", text))
    )

    core = re.sub(r"[^0-9A-Za-z.,]", "", text)

    core = re.sub(r"^[A-Za-z]{2,}\.?", "", core)
    core = re.sub(r"[A-Za-z]{2,}$", "", core)
    core = core.strip(".,")

    if not core or re.search(r"[A-Za-z]", core) or not re.search(r"\d", core):
        return None, False

    if "," in core and "." in core:
        if core.rfind(",") > core.rfind("."):
            core = core.replace(".", "").replace(",", ".")
        else:
            core = core.replace(",", "")

    elif "," in core:
        whole, _, fraction = core.rpartition(",")
        if core.count(",") == 1 and len(fraction) in (1, 2):
            core = f"{whole}.{fraction}"
        else:
            core = core.replace(",", "")

    elif core.count(".") > 1:
        core = core.replace(".", "")

    try:
        number = Decimal(core)
    except InvalidOperation:
        return None, False

    return (-number if negative else number), True


def normalize_decimal_value(value):
    number, _ = parse_decimal(value)
    return number


class FieldEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote: str = Field(
        description="Exact text supporting the extracted value."
    )

    page_number: Optional[int] = Field(
        default=None,
        description="Page number where the value was found."
    )

    sheet_name: Optional[str] = Field(
        default=None,
        description="Spreadsheet sheet containing the value."
    )

    cell_reference: Optional[str] = Field(
        default=None,
        description="Spreadsheet cell reference, if available."
    )


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: Optional[str] = None

    quantity: Optional[Decimal] = None

    unit_price: Optional[Decimal] = None

    amount: Optional[Decimal] = None

    evidence: list[FieldEvidence] = Field(default_factory=list)

    @field_validator(
        "quantity",
        "unit_price",
        "amount",
        mode="before",
    )
    @classmethod
    def normalize_numeric_fields(cls, value):
        return normalize_decimal_value(value)


SupplierBasis = Literal[
    "explicit_label",
    "letterhead",
    "registration_or_footer",
    "payment_details",
]


class InvoiceExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: Literal["invoice"] = "invoice"

    invoice_number: Optional[str] = None

    invoice_date: Optional[str] = None

    supplier_name: Optional[str] = None

    supplier_basis: Optional[SupplierBasis] = None

    customer_name: Optional[str] = None

    subtotal: Optional[Decimal] = None

    tax: Optional[Decimal] = None

    tax_rate: Optional[Decimal] = None

    total: Optional[Decimal] = None

    currency: Optional[str] = None

    line_items: list[LineItem] = Field(default_factory=list)

    evidence: dict[str, list[FieldEvidence]] = Field(
        default_factory=dict
    )

    uncertain_fields: list[str] = Field(default_factory=list)

    missing_fields: list[str] = Field(default_factory=list)

    requires_review: bool = False

    review_reasons: list[str] = Field(default_factory=list)

    @field_validator(
        "subtotal",
        "tax",
        "tax_rate",
        "total",
        mode="before",
    )
    @classmethod
    def normalize_numeric_fields(cls, value):
        return normalize_decimal_value(value)
