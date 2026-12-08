from __future__ import annotations

import io
import json
import random
import shutil
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:
    import pymupdf as fitz
except ImportError:
    import fitz


HERE = Path(__file__).resolve().parent
FILES_DIR = HERE / "files"
LABELS_PATH = HERE / "labels.json"
PROJECT_ROOT = HERE.parents[2]

PREFIX = "evaltest_"

SEED = 20261205
WIDTH, HEIGHT = 1240, 1754
PDF_SCALE = 72 / 150

FONT_DIR = Path("C:/Windows/Fonts")
FONTS = {
    "arial": ("arial.ttf", "arialbd.ttf"),
    "times": ("times.ttf", "timesbd.ttf"),
    "verdana": ("verdana.ttf", "verdanab.ttf"),
    "georgia": ("georgia.ttf", "georgiab.ttf"),
    "tahoma": ("tahoma.ttf", "tahomabd.ttf"),
}

SUPPLIERS = [
    "Northwind Traders Ltd", "Bluepeak Software Inc", "Greenfield Office Supplies",
    "Atlas Logistics GmbH", "Crescent Design Studio", "Harbor Point Consulting",
    "Silverline Electronics", "Maple & Co Printing", "Dhaka Tech Solutions Ltd",
    "Lumen Marketing Group", "Orion Facility Services", "Pioneer Cloud Hosting",
]
CUSTOMERS = [
    "Acme Corporation", "Riverside Medical Center", "Globex Retail Ltd",
    "Sunrise Hotels Group", "Kestrel Engineering", "Brightway School",
    "Nova Fintech Ltd", "Evergreen Foods Co", "Summit Legal Partners",
    "Vertex Manufacturing", "Coastal Realty", "Bengal Garments Ltd",
]
ITEMS = [
    ("Website maintenance (monthly)", 150, 900), ("Logo design", 200, 800),
    ("Cloud hosting - standard plan", 40, 300), ("A4 copy paper (box)", 20, 45),
    ("Laser printer toner", 60, 140), ("Consulting hours", 80, 200),
    ("Network switch 24-port", 180, 420), ("Office chair", 90, 260),
    ("Social media campaign", 300, 1500), ("Delivery charge", 10, 60),
    ("Annual software license", 250, 1200), ("Business cards (500 pcs)", 25, 90),
    ("Data backup service", 30, 150), ("Training workshop", 400, 1800),
    ("USB-C docking station", 70, 190), ("Translation services", 50, 400),
]
CURRENCIES = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "Rs", "BDT": "Tk"}
DATE_FORMATS = [
    ("iso", lambda d: d.isoformat()),
    ("long", lambda d: f"{d:%B} {d.day}, {d.year}"),
    ("day_month", lambda d: f"{d.day} {d:%b} {d.year}"),
    ("dotted", lambda d: f"{d:%d.%m.%Y}"),
    ("upper", lambda d: f"{d:%d} {d:%B}".upper() + f" {d.year}"),
]

CENT = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Invoice:
    number: str
    issued: date
    date_text: str
    supplier: str
    supplier_address: str
    customer: str
    customer_address: str
    currency: str
    lines: list[dict]
    subtotal: Decimal
    tax: Decimal | None
    tax_rate: Decimal | None
    total: Decimal
    european: bool
    show_tax_amount: bool

    def fmt(self, value: Decimal) -> str:
        text = f"{value:,.2f}"
        if self.european:
            text = text.replace(",", "X").replace(".", ",").replace("X", ".")
        return text


def make_invoice(rng: random.Random, index: int, scenario: str) -> Invoice:
    currency = rng.choice(list(CURRENCIES))
    issued = date(2026, 1, 1) + timedelta(days=rng.randrange(0, 330))
    _, date_format = rng.choice(DATE_FORMATS)

    lines = []
    for description, low, high in rng.sample(ITEMS, rng.randint(1, 8)):
        quantity = rng.choice([1, 1, 1, 2, 3, 4, 5, 10, 12])
        unit_price = money(rng.randrange(low * 100, high * 100, 50) / 100)
        lines.append({
            "description": description,
            "quantity": quantity,
            "unit_price": unit_price,
            "amount": money(unit_price * quantity),
        })

    subtotal = money(sum(line["amount"] for line in lines))
    tax_rate = None if scenario == "no_tax" else Decimal(rng.choice([5, 7, 10, 15, 20]))
    tax = None if tax_rate is None else money(subtotal * tax_rate / 100)
    total = subtotal + (tax or 0)

    if scenario == "subtotal_mismatch":
        subtotal = subtotal + money(rng.choice([50, 100, 120, 250]))
        total = subtotal + (tax or 0)
    elif scenario == "total_mismatch":
        total = total + money(rng.choice([25, 40, 99, 150]))

    suffix = rng.choice(["", "-A", "/26"])
    return Invoice(
        number=f"EV-{2026}{index:03d}{suffix}",
        issued=issued,
        date_text=date_format(issued),
        supplier=rng.choice(SUPPLIERS),
        supplier_address=f"{rng.randint(10, 999)} {rng.choice(['King', 'Market', 'Lake', 'Station', 'Hill'])} "
                         f"Street, {rng.choice(['London', 'Berlin', 'Dhaka', 'Austin', 'Mumbai', 'Lyon'])}",
        customer=rng.choice(CUSTOMERS),
        customer_address=f"{rng.randint(1, 300)} {rng.choice(['Oak', 'Pine', 'River', 'Park'])} Avenue",
        currency=currency,
        lines=lines,
        subtotal=subtotal,
        tax=tax,
        tax_rate=tax_rate,
        total=total,
        european=currency == "EUR" and rng.random() < 0.6,
        show_tax_amount=tax is not None,
    )


def expected_values(invoice: Invoice) -> dict:
    return {
        "invoice_number": invoice.number,
        "invoice_date": invoice.date_text,
        "invoice_date_iso": invoice.issued.isoformat(),
        "supplier_name": invoice.supplier,
        "customer_name": invoice.customer,
        "currency": invoice.currency,
        "subtotal": float(invoice.subtotal),
        "tax": float(invoice.tax) if invoice.tax is not None else None,
        "tax_rate": float(invoice.tax_rate) if invoice.tax_rate is not None else None,
        "total": float(invoice.total),
        "line_items": [
            {
                "description": line["description"],
                "quantity": float(line["quantity"]),
                "unit_price": float(line["unit_price"]),
                "amount": float(line["amount"]),
            }
            for line in invoice.lines
        ],
    }


EXPECTED_STATUS = {
    "normal": "PASSED",
    "subtotal_mismatch": "FAILED",
    "total_mismatch": "NEEDS REVIEW",
    "no_tax": "NEEDS REVIEW",
}


class Canvas:
    def __init__(self, family: str):
        self.regular, self.bold = (FONT_DIR / name for name in FONTS[family])

    def text(self, x, y, text, size=24, bold=False, align="left", color=(0, 0, 0)):
        raise NotImplementedError

    def line(self, x1, y1, x2, y2, width=2, color=(0, 0, 0)):
        raise NotImplementedError

    def box(self, x1, y1, x2, y2, fill):
        raise NotImplementedError


class ImageCanvas(Canvas):
    def __init__(self, family: str):
        super().__init__(family)
        self.image = Image.new("RGB", (WIDTH, HEIGHT), "white")
        self.draw = ImageDraw.Draw(self.image)
        self._fonts = {}

    def _font(self, size, bold):
        key = (size, bold)
        if key not in self._fonts:
            path = self.bold if bold else self.regular
            try:
                self._fonts[key] = ImageFont.truetype(str(path), size)
            except OSError:
                self._fonts[key] = ImageFont.load_default(size)
        return self._fonts[key]

    def text(self, x, y, text, size=24, bold=False, align="left", color=(0, 0, 0)):
        font = self._font(size, bold)
        width = self.draw.textlength(text, font=font)
        if align == "right":
            x -= width
        elif align == "center":
            x -= width / 2
        self.draw.text((x, y), text, font=font, fill=color)

    def line(self, x1, y1, x2, y2, width=2, color=(0, 0, 0)):
        self.draw.line((x1, y1, x2, y2), fill=color, width=width)

    def box(self, x1, y1, x2, y2, fill):
        self.draw.rectangle((x1, y1, x2, y2), fill=fill)


class PdfCanvas(Canvas):
    def __init__(self, family: str):
        super().__init__(family)
        self.doc = fitz.open()
        self.page = self.doc.new_page(width=WIDTH * PDF_SCALE, height=HEIGHT * PDF_SCALE)
        self._fonts = {}

    def _font(self, bold):
        serif = self.regular.name.startswith(("times", "georgia"))
        name = ("tibo" if bold else "tiro") if serif else ("hebo" if bold else "helv")
        if name not in self._fonts:
            self._fonts[name] = (name, fitz.Font(name))
        return self._fonts[name]

    def text(self, x, y, text, size=24, bold=False, align="left", color=(0, 0, 0)):
        name, font = self._font(bold)
        points = size * PDF_SCALE
        width = font.text_length(text, fontsize=points)
        px, py = x * PDF_SCALE, (y + size * 0.85) * PDF_SCALE
        if align == "right":
            px -= width
        elif align == "center":
            px -= width / 2
        self.page.insert_text((px, py), text, fontsize=points, fontname=name,
                              color=tuple(c / 255 for c in color))

    def line(self, x1, y1, x2, y2, width=2, color=(0, 0, 0)):
        self.page.draw_line((x1 * PDF_SCALE, y1 * PDF_SCALE), (x2 * PDF_SCALE, y2 * PDF_SCALE),
                            color=tuple(c / 255 for c in color), width=width * PDF_SCALE)

    def box(self, x1, y1, x2, y2, fill):
        rect = fitz.Rect(x1 * PDF_SCALE, y1 * PDF_SCALE, x2 * PDF_SCALE, y2 * PDF_SCALE)
        self.page.draw_rect(rect, color=None, fill=tuple(c / 255 for c in fill))

    def to_bytes(self) -> bytes:
        return self.doc.tobytes()


def _amount(invoice: Invoice, value: Decimal, symbol: bool) -> str:
    text = invoice.fmt(value)
    return f"{CURRENCIES[invoice.currency]} {text}" if symbol else text


def draw_classic(c: Canvas, inv: Invoice):
    c.text(80, 80, inv.supplier, 40, bold=True)
    c.text(80, 135, inv.supplier_address, 22)
    c.text(1160, 80, "INVOICE", 56, bold=True, align="right")
    c.text(820, 170, "Invoice No:", 24, bold=True)
    c.text(1160, 170, inv.number, 24, align="right")
    c.text(820, 205, "Date:", 24, bold=True)
    c.text(1160, 205, inv.date_text, 24, align="right")
    c.text(80, 260, "Bill To:", 26, bold=True)
    c.text(80, 298, inv.customer, 26)
    c.text(80, 333, inv.customer_address, 22)

    y = 430
    c.line(80, y, 1160, y)
    for x, label, align in ((90, "Description", "left"), (760, "Qty", "right"),
                            (950, "Unit Price", "right"), (1150, "Amount", "right")):
        c.text(x, y + 12, label, 24, bold=True, align=align)
    c.line(80, y + 52, 1160, y + 52)
    y += 70
    for line in inv.lines:
        c.text(90, y, line["description"], 24)
        c.text(760, y, str(line["quantity"]), 24, align="right")
        c.text(950, y, inv.fmt(line["unit_price"]), 24, align="right")
        c.text(1150, y, inv.fmt(line["amount"]), 24, align="right")
        y += 46
    c.line(80, y + 6, 1160, y + 6)

    y += 30
    rows = [("Subtotal", inv.fmt(inv.subtotal))]
    if inv.tax is not None:
        rows.append((f"Tax ({inv.tax_rate}%)", inv.fmt(inv.tax)))
    rows.append((f"Total ({inv.currency})", inv.fmt(inv.total)))
    for label, value in rows:
        bold = label.startswith("Total")
        c.text(870, y, label, 26, bold=bold, align="right")
        c.text(1150, y, value, 26, bold=bold, align="right")
        y += 44
    c.text(80, y + 60, f"All amounts in {inv.currency}. Payment due within 30 days.", 22)


def draw_modern(c: Canvas, inv: Invoice):
    accent = (30, 64, 120)
    c.box(0, 0, WIDTH, 190, fill=accent)
    c.text(80, 55, "INVOICE", 64, bold=True, color=(255, 255, 255))
    c.text(1160, 60, inv.supplier, 32, bold=True, align="right", color=(255, 255, 255))
    c.text(1160, 110, inv.supplier_address, 22, align="right", color=(220, 230, 245))

    c.text(80, 240, "BILLED TO", 22, bold=True, color=accent)
    c.text(80, 275, inv.customer, 28, bold=True)
    c.text(80, 315, inv.customer_address, 22)
    c.text(700, 240, "INVOICE NUMBER", 22, bold=True, color=accent)
    c.text(700, 275, inv.number, 26)
    c.text(960, 240, "DATE OF ISSUE", 22, bold=True, color=accent)
    c.text(960, 275, inv.date_text, 26)

    y = 420
    c.box(80, y, 1160, y + 54, fill=(230, 236, 245))
    for x, label, align in ((95, "ITEM", "left"), (700, "QTY", "right"),
                            (920, "RATE", "right"), (1145, "LINE TOTAL", "right")):
        c.text(x, y + 14, label, 22, bold=True, align=align)
    y += 72
    for line in inv.lines:
        c.text(95, y, line["description"], 24)
        c.text(700, y, str(line["quantity"]), 24, align="right")
        c.text(920, y, _amount(inv, line["unit_price"], True), 24, align="right")
        c.text(1145, y, _amount(inv, line["amount"], True), 24, align="right")
        y += 48
    c.line(640, y + 8, 1160, y + 8, color=accent)

    y += 30
    c.text(880, y, "SUBTOTAL", 24, bold=True, align="right")
    c.text(1145, y, _amount(inv, inv.subtotal, True), 24, align="right")
    y += 44
    if inv.tax is not None:
        c.text(880, y, f"TAX {inv.tax_rate}%", 24, bold=True, align="right")
        c.text(1145, y, _amount(inv, inv.tax, True), 24, align="right")
        y += 44
    c.box(640, y, 1160, y + 60, fill=accent)
    c.text(880, y + 15, f"TOTAL DUE ({inv.currency})", 26, bold=True, align="right", color=(255, 255, 255))
    c.text(1145, y + 15, _amount(inv, inv.total, True), 26, bold=True, align="right", color=(255, 255, 255))
    c.text(80, y + 150, "Thank you for your business.", 22, color=accent)


def draw_compact(c: Canvas, inv: Invoice):
    c.text(80, 70, f"Tax Invoice  #{inv.number}", 38, bold=True)
    c.text(80, 125, f"Issue date: {inv.date_text}", 24)
    c.text(80, 160, f"Currency: {inv.currency}", 24)
    c.line(80, 210, 1160, 210, width=3)
    c.text(80, 235, "Seller", 22, bold=True)
    c.text(80, 268, inv.supplier, 26)
    c.text(80, 302, inv.supplier_address, 20)
    c.text(660, 235, "Buyer", 22, bold=True)
    c.text(660, 268, inv.customer, 26)
    c.text(660, 302, inv.customer_address, 20)

    y = 400
    for x, label, align in ((80, "#", "left"), (120, "Item", "left"), (800, "Price", "right"),
                            (900, "Qty", "right"), (1160, "Line total", "right")):
        c.text(x, y, label, 22, bold=True, align=align)
    c.line(80, y + 38, 1160, y + 38)
    y += 54
    for number, line in enumerate(inv.lines, start=1):
        c.text(80, y, str(number), 22)
        c.text(120, y, line["description"], 22)
        c.text(800, y, inv.fmt(line["unit_price"]), 22, align="right")
        c.text(900, y, str(line["quantity"]), 22, align="right")
        c.text(1160, y, inv.fmt(line["amount"]), 22, align="right")
        y += 42
    c.line(80, y + 4, 1160, y + 4)

    y += 24
    rows = [("Net amount", inv.subtotal)]
    if inv.tax is not None:
        rows.append((f"VAT {inv.tax_rate}%", inv.tax))
    rows.append(("Amount payable", inv.total))
    for label, value in rows:
        bold = label == "Amount payable"
        c.text(900, y, label, 24, bold=bold, align="right")
        c.text(1160, y, f"{inv.currency} {inv.fmt(value)}", 24, bold=bold, align="right")
        y += 42


LAYOUTS = {"classic": draw_classic, "modern": draw_modern, "compact": draw_compact}


def render_image(inv: Invoice, layout: str, family: str) -> Image.Image:
    canvas = ImageCanvas(family)
    LAYOUTS[layout](canvas, inv)
    return canvas.image


def render_pdf(inv: Invoice, layout: str, family: str) -> bytes:
    canvas = PdfCanvas(family)
    LAYOUTS[layout](canvas, inv)
    return canvas.to_bytes()


def scan(image: Image.Image, rng: random.Random, strength: str) -> Image.Image:
    angle = rng.uniform(0.6, 1.6) * rng.choice([-1, 1]) if strength == "heavy" else rng.uniform(-0.6, 0.6)
    image = image.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=(250, 250, 248))

    factor = 0.55 if strength == "heavy" else 0.75
    small = image.resize((int(WIDTH * factor), int(HEIGHT * factor)), Image.BILINEAR)
    image = small.resize((WIDTH, HEIGHT), Image.BILINEAR)
    image = image.filter(ImageFilter.GaussianBlur(0.9 if strength == "heavy" else 0.5))

    pixels = np.asarray(image).astype(np.int16)
    noise = np.random.default_rng(rng.randrange(1 << 30)).normal(
        0, 14 if strength == "heavy" else 7, pixels.shape)
    tint = np.array([0, -3, -10])
    pixels = np.clip(pixels + noise + tint, 0, 255).astype(np.uint8)
    return Image.fromarray(pixels)


def jpeg(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def scanned_pdf(image: Image.Image) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=WIDTH * PDF_SCALE, height=HEIGHT * PDF_SCALE)
    page.insert_image(page.rect, stream=jpeg(image, 70))
    return doc.tobytes()


def spreadsheet_rows(inv: Invoice) -> list[list]:
    rows = [
        [inv.supplier, "", "", ""],
        [inv.supplier_address, "", "", ""],
        ["", "", "", ""],
        ["INVOICE", "", "", ""],
        ["Invoice Number", inv.number, "", ""],
        ["Invoice Date", inv.date_text, "", ""],
        ["Bill To", inv.customer, "", ""],
        ["Currency", inv.currency, "", ""],
        ["", "", "", ""],
        ["Description", "Quantity", "Unit Price", "Amount"],
    ]
    rows += [[line["description"], line["quantity"], float(line["unit_price"]), float(line["amount"])]
             for line in inv.lines]
    rows += [["", "", "", ""], ["", "", "Subtotal", float(inv.subtotal)]]
    if inv.tax is not None:
        rows.append(["", "", f"Tax ({inv.tax_rate}%)", float(inv.tax)])
    rows.append(["", "", "Total", float(inv.total)])
    return rows


def xlsx(inv: Invoice) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Invoice"
    for row in spreadsheet_rows(inv):
        sheet.append([value if value != "" else None for value in row])
    sheet.column_dimensions["A"].width = 38
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def csv_bytes(inv: Invoice) -> bytes:
    def cell(value) -> str:
        text = str(value)
        return f'"{text}"' if any(ch in text for ch in ',"\n') else text
    lines = [",".join(cell(value) for value in row) for row in spreadsheet_rows(inv)]
    return ("\n".join(lines) + "\n").encode("utf-8")


PLAN = [
    ("png", "clean", 10),
    ("jpg", "scan", 6),
    ("jpg", "heavy_scan", 3),
    ("tiff", "scan", 2),
    ("pdf", "text_layer", 7),
    ("pdf", "scanned", 4),
    ("xlsx", "spreadsheet", 5),
    ("csv", "spreadsheet", 3),
]

SCENARIOS = ["subtotal_mismatch"] * 4 + ["total_mismatch"] * 3 + ["no_tax"] * 4


def build_invoices(rng: random.Random) -> list[dict]:
    slots = [(fmt, variant) for fmt, variant, count in PLAN for _ in range(count)]
    scenarios = SCENARIOS + ["normal"] * (len(slots) - len(SCENARIOS))
    rng.shuffle(scenarios)

    entries = []
    for index, ((fmt, variant), scenario) in enumerate(zip(slots, scenarios), start=1):
        inv = make_invoice(rng, index, scenario)
        layout = rng.choice(list(LAYOUTS))
        family = rng.choice(list(FONTS))
        name = f"{PREFIX}inv{index:03d}_{variant}.{fmt}"

        if fmt == "png":
            render_image(inv, layout, family).save(FILES_DIR / name, optimize=True)
        elif fmt == "jpg":
            strength = "heavy" if variant == "heavy_scan" else "light"
            image = scan(render_image(inv, layout, family), rng, strength)
            (FILES_DIR / name).write_bytes(jpeg(image, 35 if strength == "heavy" else 70))
        elif fmt == "tiff":
            scan(render_image(inv, layout, family), rng, "light").convert("L").save(
                FILES_DIR / name, compression="tiff_lzw")
        elif fmt == "pdf" and variant == "text_layer":
            (FILES_DIR / name).write_bytes(render_pdf(inv, layout, family))
        elif fmt == "pdf":
            (FILES_DIR / name).write_bytes(scanned_pdf(scan(render_image(inv, layout, family), rng, "light")))
        elif fmt == "xlsx":
            (FILES_DIR / name).write_bytes(xlsx(inv))
            layout = "spreadsheet"
        elif fmt == "csv":
            (FILES_DIR / name).write_bytes(csv_bytes(inv))
            layout = "spreadsheet"

        entries.append({
            "file": name,
            "kind": "generated",
            "format": fmt,
            "variant": variant,
            "layout": layout,
            "scenario": scenario,
            "expected_outcome": "processed",
            "expected_status": EXPECTED_STATUS[scenario],
            "expected": expected_values(inv),
        })
    return entries


def build_broken(rng: random.Random) -> list[dict]:
    entries = []

    def add(name, data: bytes, outcome: str, stage: str | None, why: str, status=None):
        (FILES_DIR / name).write_bytes(data)
        entries.append({
            "file": name, "kind": "broken", "format": name.rsplit(".", 1)[-1],
            "variant": "broken", "layout": None, "scenario": "broken",
            "expected_outcome": outcome, "expected_failed_stage": stage,
            "expected_status": status, "why": why, "expected": None,
        })

    add(f"{PREFIX}broken_empty.png", b"", "rejected", None, "0-byte file: refused at upload")
    add(f"{PREFIX}broken_corrupt.jpg", bytes(rng.randrange(256) for _ in range(4096)),
        "rejected", None, "random bytes with an image extension: refused at upload (content check)")

    sample = make_invoice(rng, 900, "normal")
    pdf = render_pdf(sample, "classic", "arial")
    add(f"{PREFIX}broken_truncated.pdf", pdf[: len(pdf) // 3], "processed", None,
        "PDF cut off after a third of its bytes: partly recoverable", status="FAILED")
    add(f"{PREFIX}broken_garbage.pdf", b"%PDF-1.7\n" + bytes(rng.randrange(256) for _ in range(5000)),
        "rejected", None, "PDF header followed by random bytes: refused at upload (cannot be opened)")

    blank = io.BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), "white").save(blank, format="PNG")
    add(f"{PREFIX}broken_blank_page.png", blank.getvalue(), "failed", "extraction",
        "a white page: no text to extract")

    add(f"{PREFIX}broken_unsupported.xyz", b"not a document", "rejected", None,
        "unsupported file type: refused at upload")

    letter = (
        "Dear Ms. Carter,\n\nThank you for meeting with our team last week. As discussed, "
        "we will share the revised project timeline by the end of the month and schedule "
        "a follow-up call afterwards.\n\nKind regards,\nJames Whitfield\n"
    )
    add(f"{PREFIX}not_an_invoice_letter.txt", letter.encode(), "processed", None,
        "a business letter: no invoice fields, must not be invented", status="FAILED")
    entries[-1]["expected"] = {
        field: None for field in ("invoice_number", "invoice_date", "supplier_name",
                                  "customer_name", "currency", "subtotal", "tax", "total")
    }
    return entries


def build_real() -> list[dict]:
    sources = [
        (PROJECT_ROOT / "DATA" / "invoice.png", f"{PREFIX}real_invoice.png"),
        (next(PROJECT_ROOT.glob("uploads/*/slogan_invoice.jpg"), None), f"{PREFIX}real_slogan_invoice.jpg"),
    ]
    labels = {
        f"{PREFIX}real_invoice.png": {
            "invoice_number": "01234",
            "invoice_date": "11.02.2030",
            "invoice_date_iso": "2030-02-11",
            "supplier_name": "skip",
            "customer_name": ["Richard Sanchez", "Thynk Unlimited"],
            "currency": ["USD", None],
            "subtotal": 400.0,
            "tax": None,
            "tax_rate": 10.0,
            "total": 440.0,
            "line_items": [
                {"description": name, "quantity": 1.0, "unit_price": 100.0, "amount": 100.0}
                for name in ("Brand consultation", "logo design", "Website design",
                             "Social media templates", "Brand photography", "Brand guide")
            ],
        },
        f"{PREFIX}real_slogan_invoice.jpg": {
            "invoice_number": "1234567890",
            "invoice_date": "05 MARCH 2026",
            "invoice_date_iso": "2026-03-05",
            "supplier_name": ["COMPANY NAME", "Company Name"],
            "customer_name": ["Company Name", "COMPANY NAME"],
            "currency": ["USD", None],
            "subtotal": 4000.0,
            "tax": 400.0,
            "tax_rate": 10.0,
            "total": 3800.0,
            "line_items": [
                {"description": ["Item Description Here Lorem ipsum dolor sit amet, consectetuer "
                                 "adipiscing elit, sed diam nonummy nibh euismod tin",
                                 "Item Description Here"],
                 "quantity": 2.0, "unit_price": 500.0, "amount": 1000.0}
            ] * 4,
        },
    }

    entries = []
    for source, name in sources:
        if source is None or not Path(source).is_file():
            print(f"  (skipped {name}: source file not found)")
            continue
        shutil.copyfile(source, FILES_DIR / name)
        entries.append({
            "file": name, "kind": "real", "format": name.rsplit(".", 1)[-1],
            "variant": "real", "layout": "real", "scenario": "real",
            "expected_outcome": "processed",
            "expected_status": None,
            "expected": labels[name],
        })
    return entries


def main():
    rng = random.Random(SEED)
    if FILES_DIR.exists():
        shutil.rmtree(FILES_DIR)
    FILES_DIR.mkdir(parents=True)

    entries = build_invoices(rng) + build_broken(rng) + build_real()
    LABELS_PATH.write_text(json.dumps({"seed": SEED, "documents": entries}, indent=2),
                           encoding="utf-8")

    counts = {}
    for entry in entries:
        counts[entry["kind"]] = counts.get(entry["kind"], 0) + 1
    print(f"Wrote {len(entries)} files to {FILES_DIR} ({counts}) and {LABELS_PATH.name}.")


if __name__ == "__main__":
    main()
