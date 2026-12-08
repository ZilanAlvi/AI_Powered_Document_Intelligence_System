import pytest

from app.ingestion.loaders.csv import parse_csv
from app.ingestion.loaders.excel import parse_excel
from app.ingestion.processor import process_file


def test_generated_csv_invoice(first_of):
    path, label = first_of("csv")
    parsed = parse_csv(str(path))
    expected = label["expected"]

    assert parsed["row_count"] > len(expected["line_items"])
    assert expected["invoice_number"] in parsed["text"]
    assert expected["line_items"][0]["description"] in parsed["text"]
    assert parsed["rows"][0]["row_number"] == 2


def test_generated_xlsx_invoice(first_of):
    path, label = first_of("xlsx")
    parsed = parse_excel(str(path))
    expected = label["expected"]

    assert parsed["sheet_count"] == 1
    sheet = parsed["sheets"]["Invoice"]
    cells = [value for row in sheet["rows"] for value in row["data"].values()]
    assert expected["invoice_number"] in cells
    assert expected["customer_name"] in cells
    assert any(expected["line_items"][0]["description"] == value for value in cells)
    assert "Sheet: Invoice" in parsed["text"]


def test_xlsx_through_the_pipeline_keeps_sheets(first_of):
    path, _ = first_of("xlsx")
    document = process_file(str(path))
    assert document["sheets"], "sheets were lost in normalization"
    assert document.get("status") != "empty"


def test_csv_semicolon_delimiter(tmp_path):
    path = tmp_path / "semicolon.csv"
    path.write_text("Description;Qty;Amount\nLogo design;1;200\nHosting;2;80\n", encoding="utf-8")
    parsed = parse_csv(str(path))
    assert parsed["columns"] == ["Description", "Qty", "Amount"]
    assert parsed["rows"][1]["data"] == {"Description": "Hosting", "Qty": "2", "Amount": "80"}


def test_csv_windows_1252_encoding(tmp_path):
    path = tmp_path / "cp1252.csv"
    path.write_bytes("Item,Price\nCafé crème,€ 4\n".encode("cp1252"))
    parsed = parse_csv(str(path))
    assert parsed["rows"][0]["data"]["Item"] == "Café crème"
    assert "€" in parsed["rows"][0]["data"]["Price"]


def test_csv_utf8_bom(tmp_path):
    path = tmp_path / "bom.csv"
    path.write_bytes("﻿Invoice Number,Total\nINV-9,100\n".encode("utf-8"))
    assert parse_csv(str(path))["columns"] == ["Invoice Number", "Total"]


def test_csv_empty_cells_become_empty_strings(tmp_path):
    path = tmp_path / "gaps.csv"
    path.write_text("A,B,C\n1,,3\n", encoding="utf-8")
    assert parse_csv(str(path))["rows"][0]["data"] == {"A": "1", "B": "", "C": "3"}


def test_empty_csv_fails(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("", encoding="utf-8")
    with pytest.raises(Exception):
        parse_csv(str(path))


def test_excel_with_several_sheets(tmp_path):
    from openpyxl import Workbook
    book = Workbook()
    book.active.title = "Summary"
    book.active.append(["Invoice Number", "INV-77"])
    items = book.create_sheet("Items")
    items.append(["Description", "Amount"])
    items.append(["Consulting", 500])
    path = tmp_path / "multi.xlsx"
    book.save(path)

    parsed = parse_excel(str(path))

    assert parsed["sheet_count"] == 2
    assert parsed["sheets"]["Items"]["rows"][0]["data"] == {"Description": "Consulting", "Amount": "500"}


def test_excel_rejects_wrong_extension(tmp_path):
    path = tmp_path / "table.ods"
    path.write_bytes(b"x")
    with pytest.raises(ValueError, match="Unsupported Excel format"):
        parse_excel(str(path))


def test_corrupt_xlsx_fails(tmp_path):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"PK\x03\x04 this is not a workbook")
    with pytest.raises(Exception):
        parse_excel(str(path))
