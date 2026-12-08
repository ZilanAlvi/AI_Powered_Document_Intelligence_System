"""
OCR benchmark: the current engine (PaddleOCR, via the production loaders)
against Indra OCR (https://github.com/datalab-to/indra), on the labeled
image / scanned files of the evaluation dataset.

    python -m app.evaluation.ocr_benchmark              # text accuracy + speed (no AI calls)
    python -m app.evaluation.ocr_benchmark --extract    # + Gemini extraction on Indra's text

Measured per file and per scan quality:
  * speed            seconds per file (models loaded and warmed up first)
  * text accuracy    share of the labeled printed values (invoice number,
                     date, parties, amounts, line-item descriptions and
                     amounts) found in the engine's text; numbers in any
                     printed format (app/evaluation/metrics/recall/context.py)
  * confidence       the engine's own mean line confidence
  * end to end       (--extract) the same Gemini extraction on each engine's
                     text, scored with the precision / recall metrics.
                     PaddleOCR's extraction comes from the latest saved
                     evaluation run (reports/results.json), so only Indra's
                     text costs new calls.

Both engines' output goes through the same normalizer and prompt, so only
the OCR differs. Nothing in the pipeline changes: PaddleOCR stays the engine.
Report: app/evaluation/reports/ocr_benchmark.md (+ .json).
"""

from __future__ import annotations

import argparse
import json
import logging
import time
import warnings
from datetime import datetime
from pathlib import Path
from statistics import mean, median

from app.evaluation.common import REPORTS_DIR
from app.evaluation.dataset.generate import FILES_DIR, LABELS_PATH
from app.evaluation.metrics import comparison
from app.evaluation.metrics.precision.extraction import extraction_precision
from app.evaluation.metrics.recall.context import fact_in_text
from app.evaluation.metrics.recall.extraction import extraction_recall, f1

warnings.filterwarnings("ignore")
VISUAL = ("png", "jpg", "jpeg", "tif", "tiff")


def log(message: str):
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def visual_files(labels: dict) -> list[str]:
    return [name for name, label in sorted(labels.items())
            if label["kind"] in ("generated", "real") and label.get("expected")
            and (label["format"] in VISUAL or label["variant"] == "scanned")]


def first_option(value):
    if isinstance(value, list):
        value = next((option for option in value if option is not None), None)
    return None if value == "skip" else value


def facts_for(expected: dict) -> list[dict]:
    facts = []
    for field in ("invoice_number", "invoice_date", "supplier_name", "customer_name"):
        value = first_option(expected.get(field))
        if value:
            facts.append({"field": field, "type": "text", "value": value})
    for field in ("subtotal", "tax", "total"):
        value = first_option(expected.get(field))
        if value is not None:
            facts.append({"field": field, "type": "number", "value": value})
    for item in expected.get("line_items") or []:
        description = first_option(item.get("description"))
        if description:
            facts.append({"field": "line_description", "type": "text", "value": description})
        if item.get("amount") is not None:
            facts.append({"field": "line_amount", "type": "number", "value": item["amount"]})
    return facts


def run_paddle(path: Path) -> dict:
    from app.ingestion.processor import process_file

    started = time.perf_counter()
    document = process_file(str(path))
    seconds = time.perf_counter() - started
    confidences = [item.get("confidence") for page in document.get("pages") or []
                   for item in (page.get("elements") or page.get("items") or []) if item.get("confidence") is not None]
    return {"seconds": seconds, "text": document.get("text") or "", "document": document,
            "confidence": mean(confidences) if confidences else None}


class Indra:
    def __init__(self, threads: int):
        import indra_ocr

        self.converter = indra_ocr.load(threads=threads)

    def run(self, path: Path) -> dict:
        from app.ingestion.normalizer import normalize_document

        started = time.perf_counter()
        pages = []
        for number, page in self.converter.convert(str(path)):
            items = [{"text": line.text, "confidence": line.conf, "bbox": list(line.box)} for line in page.lines]
            width = max((item["bbox"][2] for item in items), default=0)
            height = max((item["bbox"][3] for item in items), default=0)
            pages.append({"page_number": int(number) + 1 if isinstance(number, int) else len(pages) + 1,
                          "source": "ocr", "width": width, "height": height, "items": items,
                          "metadata": {"ocr_engine": "indra-ocr"}})
        seconds = time.perf_counter() - started
        document = normalize_document({"pages": pages}, filename=path.name,
                                      file_type=path.suffix.lstrip(".").lower())
        confidences = [item["confidence"] for page in pages for item in page["items"]]
        return {"seconds": seconds, "text": document.get("text") or "", "document": document,
                "confidence": mean(confidences) if confidences else None}


def text_score(text: str, facts: list[dict]) -> dict:
    found = [fact for fact in facts if fact_in_text(fact, text)]
    missing = [f"{fact['field']}={fact['value']}" for fact in facts if fact not in found]
    return {"found": len(found), "facts": len(facts), "recall": len(found) / len(facts) if facts else None,
            "missing": missing}


def group_of(label: dict) -> str:
    if label["kind"] == "real":
        return "real invoices"
    return {"clean": "clean image", "scan": "light scan", "heavy_scan": "heavy scan",
            "scanned": "scanned PDF"}.get(label["variant"], label["variant"])


def paddle_extraction_baseline() -> dict:
    path = REPORTS_DIR / "results.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text("utf-8"))
    return {score["file"]: score for score in data["rounds"][0]["scores"]}


def predicted_from_score(score: dict) -> dict:
    return {name: field["predicted"] for name, field in score["fields"].items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--extract", action="store_true", help="also run Gemini extraction on Indra's text")
    parser.add_argument("--threads", type=int, default=4, help="Indra CPU threads (default 4)")
    args = parser.parse_args()

    logging.disable(logging.WARNING)
    labels = {entry["file"]: entry for entry in json.loads(LABELS_PATH.read_text("utf-8"))["documents"]}
    files = visual_files(labels)
    log(f"{len(files)} image / scanned files")

    log("Loading PaddleOCR (production loader) and Indra; warming both up")
    warm = FILES_DIR / files[0]
    run_paddle(warm)
    indra = Indra(args.threads)
    indra.run(warm)

    rows = []
    for name in files:
        label = labels[name]
        facts = facts_for(label["expected"])
        paddle = run_paddle(FILES_DIR / name)
        other = indra.run(FILES_DIR / name)
        row = {"file": name, "group": group_of(label), "facts": len(facts),
               "paddle": {"seconds": paddle["seconds"], "confidence": paddle["confidence"],
                          **text_score(paddle["text"], facts)},
               "indra": {"seconds": other["seconds"], "confidence": other["confidence"],
                         **text_score(other["text"], facts)},
               "_indra_document": other["document"]}
        rows.append(row)
        log(f"  {name.replace('evaltest_', ''):32} paddle {row['paddle']['found']}/{len(facts)} "
            f"{paddle['seconds']:.1f}s | indra {row['indra']['found']}/{len(facts)} {other['seconds']:.1f}s")

    extraction = None
    if args.extract:
        extraction = run_extraction(rows, labels)

    write_report(rows, extraction, args.threads)


def run_extraction(rows: list[dict], labels: dict) -> dict:
    from app.extraction.extractor import extract_invoice

    baseline = paddle_extraction_baseline()
    log(f"Gemini extraction on Indra's text ({len(rows)} calls); PaddleOCR from the saved run "
        f"({sum(row['file'] in baseline for row in rows)} files)")
    indra_docs, paddle_docs, per_file = [], [], {}
    for row in rows:
        expected = labels[row["file"]]["expected"]
        try:
            invoice = extract_invoice(row["_indra_document"]).model_dump(mode="python")
            predicted = {name: invoice.get(name) for name in comparison.FIELDS}
            predicted["line_items"] = [{key: item.get(key) for key in comparison.LINE_FIELDS}
                                       for item in invoice.get("line_items") or []]
        except Exception as exc:
            predicted = {"line_items": []}
            row["indra"]["extraction_error"] = f"{type(exc).__name__}: {exc}"[:200]
        indra_docs.append({"predicted": predicted, "expected": expected})
        score = comparison.score_document(predicted, expected)
        per_file[row["file"]] = {"indra": f"{score['fields_correct']}/{score['fields_scored']}"}
        if row["file"] in baseline:
            base = baseline[row["file"]]
            paddle_docs.append({"predicted": predicted_from_score(base) | {"line_items": None}, "expected":
                                {key: value for key, value in expected.items() if key != "line_items"}})
            per_file[row["file"]]["paddle"] = f"{base['fields_correct']}/{base['fields_scored']}"

    def summary(documents, with_lines=True):
        counts = comparison.count_outcomes(documents)
        p, r = extraction_precision(counts=counts), extraction_recall(counts=counts)
        out = {"precision": p["overall"]["precision"], "recall": r["overall"]["recall"],
               "f1": f1(p["overall"]["precision"], r["overall"]["recall"]), "documents": len(documents)}
        if with_lines:
            out |= {"line_items_precision": p["line_items"]["precision"],
                    "line_items_recall": r["line_items"]["recall"]}
        return out

    return {"indra": summary(indra_docs), "paddle": summary(paddle_docs, with_lines=False),
            "per_file": per_file}


def pct(value) -> str:
    return "–" if value is None else f"{value * 100:.1f}%"


def write_report(rows: list[dict], extraction: dict | None, threads: int):
    def totals(engine, subset):
        found = sum(row[engine]["found"] for row in subset)
        facts = sum(row[engine]["facts"] for row in subset)
        times = [row[engine]["seconds"] for row in subset]
        confs = [row[engine]["confidence"] for row in subset if row[engine]["confidence"] is not None]
        return {"recall": found / facts if facts else None, "found": found, "facts": facts,
                "median_seconds": median(times), "mean_seconds": mean(times),
                "confidence": mean(confs) if confs else None}

    groups = list(dict.fromkeys(row["group"] for row in rows))
    overall = {engine: totals(engine, rows) for engine in ("paddle", "indra")}
    by_group = {group: {engine: totals(engine, [row for row in rows if row["group"] == group])
                        for engine in ("paddle", "indra")} for group in groups}

    md = [
        "# OCR benchmark: PaddleOCR (current) vs Indra OCR",
        "",
        f"Run {datetime.now():%Y-%m-%d %H:%M} · {len(rows)} image / scanned files from the labeled dataset · "
        f"Indra with {threads} CPU threads · both engines warmed up first.",
        "",
        "Text accuracy = share of the labeled printed values (invoice number, date, parties, amounts, "
        "line-item descriptions and amounts) present in the OCR text. Numbers count in any printed format.",
        "",
        "## Overall",
        "",
        "| | PaddleOCR (current) | Indra OCR |",
        "|---|---|---|",
        f"| Text accuracy | **{pct(overall['paddle']['recall'])}** ({overall['paddle']['found']}/{overall['paddle']['facts']}) "
        f"| **{pct(overall['indra']['recall'])}** ({overall['indra']['found']}/{overall['indra']['facts']}) |",
        f"| Time per file (median) | {overall['paddle']['median_seconds']:.2f}s | {overall['indra']['median_seconds']:.2f}s |",
        f"| Time per file (mean) | {overall['paddle']['mean_seconds']:.2f}s | {overall['indra']['mean_seconds']:.2f}s |",
        f"| Mean line confidence (engine's own) | {pct(overall['paddle']['confidence'])} | {pct(overall['indra']['confidence'])} |",
    ]
    if extraction:
        e_i, e_p = extraction["indra"], extraction["paddle"]
        md += [
            f"| Extraction precision / recall / F1 (Gemini on the text) | {pct(e_p['precision'])} / {pct(e_p['recall'])} / "
            f"{pct(e_p['f1'])} | {pct(e_i['precision'])} / {pct(e_i['recall'])} / {pct(e_i['f1'])} |",
            f"| Line items precision / recall | (see evaluation report) | {pct(e_i['line_items_precision'])} / "
            f"{pct(e_i['line_items_recall'])} |",
        ]
    md += ["", "PaddleOCR time is the production loader (image preprocessing + OCR + normalizing); "
               "Indra time is its own conversion (it does its own rotation / skew handling) + the same normalizer.",
           "", "## By scan quality", "",
           "| Files | Count | PaddleOCR accuracy | Indra accuracy | PaddleOCR time | Indra time |",
           "|---|---|---|---|---|---|"]
    for group, item in by_group.items():
        count = sum(row["group"] == group for row in rows)
        md.append(f"| {group} | {count} | {pct(item['paddle']['recall'])} | {pct(item['indra']['recall'])} | "
                  f"{item['paddle']['median_seconds']:.2f}s | {item['indra']['median_seconds']:.2f}s |")

    md += ["", "## Per file", "",
           "| File | PaddleOCR found | Indra found | PaddleOCR time | Indra time | Missed by PaddleOCR | Missed by Indra |"
           + (" Extraction fields P / I |" if extraction else ""),
           "|---|---|---|---|---|---|---|" + ("---|" if extraction else "")]
    for row in rows:
        extra = ""
        if extraction:
            item = extraction["per_file"].get(row["file"], {})
            extra = f" {item.get('paddle', '–')} / {item.get('indra', '–')} |"
        md.append(f"| {row['file'].replace('evaltest_', '')} | {row['paddle']['found']}/{row['facts']} | "
                  f"{row['indra']['found']}/{row['facts']} | {row['paddle']['seconds']:.2f}s | {row['indra']['seconds']:.2f}s | "
                  f"{', '.join(row['paddle']['missing'][:4]) or '–'} | {', '.join(row['indra']['missing'][:4]) or '–'} |" + extra)

    md += ["", "## Notes", "",
           "- Indra OCR: code Apache-2.0; model weights under a modified OpenRAIL-M license (free for research, "
           "personal use and startups under $5M; other commercial use needs a Datalab license).",
           "- Indra is not officially tested on Windows; it ran here without problems.",
           "- The pipeline still uses PaddleOCR; this benchmark changes nothing."]

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "ocr_benchmark.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    clean = [{key: value for key, value in row.items() if not key.startswith("_")} for row in rows]
    (REPORTS_DIR / "ocr_benchmark.json").write_text(
        json.dumps({"rows": clean, "overall": overall, "by_group": by_group, "extraction": extraction},
                   indent=2, default=str), encoding="utf-8")
    log(f"Report: {REPORTS_DIR / 'ocr_benchmark.md'}")
    print("\n".join(md[9:9 + 9]))


if __name__ == "__main__":
    main()
