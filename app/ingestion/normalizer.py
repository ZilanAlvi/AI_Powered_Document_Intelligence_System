from typing import Any
from uuid import uuid4
from datetime import date, datetime
from decimal import Decimal
from statistics import median
import re


def make_json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    if isinstance(value, Decimal):
        return str(value)

    if isinstance(value, dict):
        return {
            str(key): make_json_safe(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple, set)):
        return [make_json_safe(item) for item in value]

    if hasattr(value, "item"):
        try:
            return make_json_safe(value.item())
        except (ValueError, TypeError):
            pass

    return str(value)


def extract_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()

    if isinstance(value, list):
        parts = [extract_text(item) for item in value]
        return "\n".join(part for part in parts if part)

    if isinstance(value, dict):
        preferred_keys = (
            "full_text",
            "text",
            "content",
            "page_text",
            "recognized_text",
        )

        structural_keys = (
            "pages",
            "sheets",
            "blocks",
            "elements",
            "sections",
            "tables",
            "items",
        )

        parts = []

        for key in preferred_keys:
            item = value.get(key)

            if item is not None:
                text = extract_text(item)

                if text:
                    parts.append(text)

        for key in structural_keys:
            item = value.get(key)

            if item is not None:
                text = extract_text(item)

                if text:
                    parts.append(text)

        if not parts:
            excluded_keys = {
                "metadata",
                "preprocessing",
                "bbox",
                "box",
                "bounding_box",
                "confidence",
                "score",
                "page_number",
                "document_id",
                "filename",
                "preprocessed_filename",
                "source",
            }

            for key, item in value.items():
                if key in excluded_keys:
                    continue

                if isinstance(item, (str, list, dict)):
                    text = extract_text(item)

                    if text:
                        parts.append(text)

        return "\n".join(dict.fromkeys(parts))

    return ""


def normalize_ocr_elements(value: Any) -> list[dict]:
    elements = []

    if isinstance(value, list):
        for item in value:
            elements.extend(normalize_ocr_elements(item))

    elif isinstance(value, dict):
        bbox = value.get(
            "bbox",
            value.get(
                "box",
                value.get("bounding_box"),
            ),
        )

        text = value.get(
            "text",
            value.get("string"),
        )

        if isinstance(text, str) and bbox is not None:
            confidence = value.get(
                "confidence",
                value.get("score"),
            )

            elements.append({
                "text": text.strip(),
                "confidence": confidence,
                "bbox": make_json_safe(bbox),
            })

        for key in (
            "items",
            "elements",
            "blocks",
            "results",
            "lines",
        ):
            nested = value.get(key)

            if isinstance(nested, (list, dict)):
                elements.extend(
                    normalize_ocr_elements(nested)
                )

    return elements


def get_bbox_coordinates(bbox: Any) -> tuple | None:
    try:
        if (
            isinstance(bbox, (list, tuple))
            and len(bbox) == 4
            and all(
                isinstance(point, (list, tuple))
                and len(point) >= 2
                for point in bbox
            )
        ):
            xs = [
                float(point[0])
                for point in bbox
            ]

            ys = [
                float(point[1])
                for point in bbox
            ]

        elif (
            isinstance(bbox, (list, tuple))
            and len(bbox) == 4
            and all(
                isinstance(value, (int, float))
                for value in bbox
            )
        ):
            x1, y1, x2, y2 = map(float, bbox)

            xs = [x1, x2]
            ys = [y1, y2]

        else:
            return None

        return (
            min(xs),
            min(ys),
            max(xs),
            max(ys),
        )

    except (TypeError, ValueError, IndexError):
        return None


def get_ocr_geometry(elements: list[dict]) -> list[dict]:
    result = []

    for element in elements:
        coordinates = get_bbox_coordinates(
            element.get("bbox")
        )

        if coordinates is None:
            continue

        x_min, y_min, x_max, y_max = coordinates

        result.append({
            **element,
            "x_min": x_min,
            "x_max": x_max,
            "x_center": (x_min + x_max) / 2,
            "y_center": (y_min + y_max) / 2,
            "width": x_max - x_min,
            "height": y_max - y_min,
        })

    return result


def group_ocr_rows(elements: list[dict]) -> list[list[dict]]:
    if not elements:
        return []

    heights = [
        element["height"]
        for element in elements
        if element["height"] > 0
    ]

    if not heights:
        return []

    row_tolerance = median(heights) * 0.6

    sorted_elements = sorted(
        elements,
        key=lambda element: element["y_center"],
    )

    rows = []

    for element in sorted_elements:
        if not rows:
            rows.append([element])
            continue

        previous_center = median(
            item["y_center"]
            for item in rows[-1]
        )

        if (
            abs(element["y_center"] - previous_center)
            <= row_tolerance
        ):
            rows[-1].append(element)

        else:
            rows.append([element])

    for row in rows:
        row.sort(
            key=lambda element: element["x_center"]
        )

    return rows


def build_layout_text(elements: list[dict]) -> str:
    geometry = get_ocr_geometry(
        [element for element in elements if element.get("text")]
    )

    if not geometry:
        return "\n".join(
            element["text"] for element in elements if element.get("text")
        )

    rows = group_ocr_rows(geometry)

    if not rows:
        return "\n".join(element["text"] for element in geometry)

    heights = [element["height"] for element in geometry if element["height"] > 0]
    column_gap = median(heights) if heights else 0

    lines = []

    for row in rows:
        line = row[0]["text"]

        for previous, current in zip(row, row[1:]):
            gap = current["x_min"] - previous["x_max"]
            separator = " | " if gap > column_gap else " "
            line += separator + current["text"]

        lines.append(line)

    return "\n".join(lines)


def normalize_header(text: str) -> str:
    return re.sub(
        r"[^a-z]",
        "",
        text.lower(),
    )


def identify_table_headers(
    rows: list[list[dict]],
) -> tuple[int, dict] | None:
    aliases = {
        "description": {
            "description",
            "item",
            "items",
            "itemdescription",
            "details",
            "product",
            "service",
            "services",
            "particulars",
        },
        "unit_price": {
            "unitprice",
            "unitcost",
            "priceperunit",
            "price",
            "rate",
        },
        "quantity": {
            "qty",
            "quantity",
            "units",
        },
        "amount": {
            "total",
            "amount",
            "lineamount",
            "linetotal",
            "extendedprice",
        },
    }

    for row_index, row in enumerate(rows):
        centers = {}

        candidates = [
            (
                left["text"] + right["text"],
                (left["x_center"] + right["x_center"]) / 2,
            )
            for left, right in zip(row, row[1:])
        ] + [
            (element["text"], element["x_center"])
            for element in row
        ]

        for text, x_center in candidates:
            normalized = normalize_header(text)

            for column, names in aliases.items():
                if normalized in names and column not in centers:
                    centers[column] = x_center

        if (
            "description" in centers
            and (
                "amount" in centers
                or "unit_price" in centers
            )
        ):
            return row_index, centers

    return None


SUMMARY_LABELS = {
    "subtotal",
    "total",
    "grandtotal",
    "totaldue",
    "amountdue",
    "balancedue",
    "tax",
    "salestax",
    "vat",
    "gst",
    "discount",
    "shipping",
    "freight",
}

def reconstruct_ocr_table(
    elements: list[dict],
) -> dict | None:
    geometry = get_ocr_geometry(elements)

    if not geometry:
        return None

    rows = group_ocr_rows(geometry)

    header_result = identify_table_headers(rows)

    if header_result is None:
        return None

    header_index, header_centers = header_result

    column_names = [
        name
        for name in (
            "description",
            "unit_price",
            "quantity",
            "amount",
        )
        if name in header_centers
    ]

    if len(column_names) < 2:
        return None

    centers = sorted(
        (
            header_centers[name],
            name,
        )
        for name in column_names
    )

    boundaries = []

    for index in range(len(centers) - 1):
        midpoint = (
            centers[index][0]
            + centers[index + 1][0]
        ) / 2

        boundaries.append(midpoint)

    reconstructed_rows = []

    for row in rows[header_index + 1:]:
        cell_parts = {
            column: []
            for column in column_names
        }

        row_y = median(
            element["y_center"]
            for element in row
        )

        for element in row:
            x = element["x_center"]

            column_index = 0

            while (
                column_index < len(boundaries)
                and x > boundaries[column_index]
            ):
                column_index += 1

            column = centers[column_index][1]

            cell_parts[column].append(
                element["text"]
            )

        cells = {
            column: " ".join(parts).strip() or None
            for column, parts in cell_parts.items()
        }

        if not any(cells.values()):
            continue

        if any(
            normalize_header(element["text"]) in SUMMARY_LABELS
            for element in row
        ):
            break

        reconstructed_rows.append({
            "cells": cells,
            "y_center": row_y,
        })

    if not reconstructed_rows:
        return None

    return {
        "table_type": "ocr_reconstructed",
        "columns": column_names,
        "header_positions": header_centers,
        "rows": reconstructed_rows,
    }


def normalize_document(
    raw_data: Any,
    filename: str,
    file_type: str,
    document_id: str | None = None,
) -> dict:
    if raw_data is None:
        raw_data = {}

    safe_data = make_json_safe(raw_data)

    pages = []


    if isinstance(safe_data, dict):
        raw_pages = safe_data.get("pages", [])

        if isinstance(raw_pages, list):
            for index, page in enumerate(
                raw_pages,
                start=1,
            ):
                if isinstance(page, dict):
                    elements = normalize_ocr_elements(
                        page
                    )

                    reconstructed_table = (
                        reconstruct_ocr_table(elements)
                    )

                    page_tables = make_json_safe(
                        page.get("tables", [])
                    )

                    if not isinstance(page_tables, list):
                        page_tables = [page_tables]

                    if (
                        reconstructed_table
                        and not page_tables
                    ):
                        page_tables.append(
                            reconstructed_table
                        )

                    pages.append({
                        "page_number": page.get(
                            "page_number",
                            index,
                        ),
                        "text": (
                            build_layout_text(elements)
                            if elements
                            else extract_text(page)
                        ),
                        "elements": elements,
                        "tables": page_tables,
                        "metadata": make_json_safe(
                            page.get("metadata", {})
                        ),
                    })

                else:
                    pages.append({
                        "page_number": index,
                        "text": extract_text(page),
                        "elements": [],
                        "tables": [],
                        "metadata": {},
                    })

        if not pages:
            elements = normalize_ocr_elements(
                safe_data
            )

            if elements:
                reconstructed_table = (
                    reconstruct_ocr_table(elements)
                )

                page_tables = []

                if reconstructed_table:
                    page_tables.append(
                        reconstructed_table
                    )

                pages.append({
                    "page_number": 1,
                    "text": build_layout_text(elements),
                    "elements": elements,
                    "tables": page_tables,
                    "metadata": {},
                })


    page_texts = [page["text"] for page in pages if page["text"].strip()]

    if page_texts:
        full_text = "\n\n".join(page_texts)

    elif (
        isinstance(safe_data, dict)
        and isinstance(safe_data.get("text"), str)
        and safe_data["text"].strip()
    ):
        full_text = safe_data["text"].strip()

    else:
        full_text = extract_text(safe_data)


    sheets = []

    if isinstance(safe_data, dict):
        raw_sheets = safe_data.get("sheets", [])

        if isinstance(raw_sheets, dict):
            for sheet_name, sheet_data in raw_sheets.items():
                sheets.append({
                    "sheet_name": str(sheet_name),
                    "content": make_json_safe(
                        sheet_data
                    ),
                    "text": extract_text(sheet_data),
                })

        elif isinstance(raw_sheets, list):
            for index, sheet in enumerate(
                raw_sheets,
                start=1,
            ):
                if isinstance(sheet, dict):
                    sheets.append({
                        "sheet_name": sheet.get(
                            "sheet_name",
                            sheet.get(
                                "name",
                                f"Sheet{index}",
                            ),
                        ),
                        "content": make_json_safe(sheet),
                        "text": extract_text(sheet),
                    })

                else:
                    sheets.append({
                        "sheet_name": f"Sheet{index}",
                        "content": make_json_safe(sheet),
                        "text": extract_text(sheet),
                    })


    tables = []

    if isinstance(safe_data, dict):
        raw_tables = safe_data.get("tables", [])

        if isinstance(raw_tables, list):
            tables = make_json_safe(raw_tables)

        elif raw_tables:
            tables = [
                make_json_safe(raw_tables)
            ]


    metadata = {}

    if isinstance(safe_data, dict):
        metadata = make_json_safe(
            safe_data.get("metadata", {})
        )

        if not isinstance(metadata, dict):
            metadata = {
                "loader_metadata": metadata
            }

        preprocessing = safe_data.get(
            "preprocessing"
        )

        if preprocessing is not None:
            metadata["preprocessing"] = (
                make_json_safe(preprocessing)
            )

        preprocessed_filename = safe_data.get(
            "preprocessed_filename"
        )

        if preprocessed_filename:
            metadata["preprocessed_filename"] = (
                preprocessed_filename
            )

    metadata.update({
        "filename": filename,
        "file_type": file_type,
    })


    return {
        "document_id": document_id or str(uuid4()),
        "schema_version": "1.3",
        "filename": filename,
        "file_type": file_type,
        "status": "normalized",
        "text": full_text,
        "pages": pages,
        "sheets": sheets,
        "tables": tables,
        "metadata": metadata,
        "loader_data": safe_data,
    }
