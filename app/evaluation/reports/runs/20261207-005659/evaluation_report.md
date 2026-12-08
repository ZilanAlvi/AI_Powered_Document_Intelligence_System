# Evaluation report

Run: 2026-12-07 00:56 · extraction model: `gemini-3.5-flash-lite` · dataset: 48 files (0 generated invoices, 0 real invoices, 0 broken / non-invoice files)

## Summary

| Metric | Result |
|---|---|
| Extraction accuracy (all scored fields) | **100.0%** (385/385) |
| Documents with every field correct | 100.0% (43/43) |
| Line items fully correct | 97.9% (183/187) |
| Validation status correct | 100.0% |
| Document success rate (accepted files) | **97.8%** (44/45) |
| Failure rate (accepted files) | **2.2%** (1/45) |
| Success rate on valid invoices | 97.8% |
| Outcome as expected (incl. broken files) | 100.0% |
| Processing time per document (median / p95) | 17.37s / 28.39s |
| Throughput with 4 worker(s) | 11.75 documents/min |
| Extraction precision / recall / F1 | 100.0% / 100.0% / 100.0% |
| Extraction hallucination rate | 0.0% |
| Chat: context precision / context recall | 100.0% / 100.0% |
| Chat: faithfulness (judge `gemini-3-flash-preview`) | 100.0% |
| Chat: answer correctness | 100.0% (40 questions) |

## Extraction accuracy per field

| Field | All documents | Generated invoices only |
|---|---|---|
| invoice_number | 100.0% (43/43) | – |
| invoice_date | 100.0% (43/43) | – |
| supplier_name | 100.0% (42/42) | – |
| customer_name | 100.0% (43/43) | – |
| currency | 100.0% (43/43) | – |
| subtotal | 100.0% (43/43) | – |
| tax | 100.0% (43/43) | – |
| tax_rate | 100.0% (42/42) | – |
| total | 100.0% (43/43) | – |

## Extraction precision, recall and hallucinations

Over the 43 documents that produced a result. Precision: extracted values that are correct. Recall: printed values that were extracted correctly. Hallucination: values returned for fields the document does not have.

| Field | Precision | Recall | F1 | Hallucination rate |
|---|---|---|---|---|
| invoice_number | 100.0% | 100.0% | 100.0% | 0.0% |
| invoice_date | 100.0% | 100.0% | 100.0% | 0.0% |
| supplier_name | 100.0% | 100.0% | 100.0% | 0.0% |
| customer_name | 100.0% | 100.0% | 100.0% | 0.0% |
| currency | 100.0% | 100.0% | 100.0% | 0.0% |
| subtotal | 100.0% | 100.0% | 100.0% | 0.0% |
| tax | 100.0% | 100.0% | 100.0% | 0.0% |
| tax_rate | 100.0% | 100.0% | 100.0% | 0.0% |
| total | 100.0% | 100.0% | 100.0% | 0.0% |
| **all fields** | **100.0%** | **100.0%** | **100.0%** | **0.0%** |
| line items | 97.9% | 97.9% | 97.9% | 0.0% invented |

## Chat (RAG) evaluation

40 labeled questions asked through `POST /ask` (answer model `gemini-3.5-flash-lite`, judge `gemini-3-flash-preview`), 0 request errors, 11 answered by the fallback model, 1 retried after a rate limit. Answer time median 4.24s, p95 8.90s.

| Metric | Score | How |
|---|---|---|
| Context precision | 100.0% | retrieved passages from the right document, rank-weighted (code) |
| Context recall | 100.0% | needed facts present in the retrieved passages (38/38) (code) |
| Faithfulness | 100.0% | answer claims supported by the passages (0 unsupported of 68) (LLM judge) |
| Answer correctness | 100.0% | expected value in the answer (code) |
| Refusal accuracy | 100.0% | says "not found" instead of inventing (code) |

| Question type | Questions | Context precision | Context recall | Faithfulness | Correct |
|---|---|---|---|---|---|
| total | 10 | 100.0% | 100.0% | 100.0% | 100.0% |
| supplier | 6 | 100.0% | 100.0% | 100.0% | 100.0% |
| customer | 5 | 100.0% | 100.0% | 100.0% | 100.0% |
| line_item | 5 | 100.0% | 100.0% | 100.0% | 100.0% |
| tax | 4 | 100.0% | 100.0% | 100.0% | 100.0% |
| why_failed | 4 | 100.0% | 100.0% | 100.0% | 100.0% |
| missing_tax | 3 | 100.0% | – | 100.0% | 100.0% |
| unknown | 3 | – | – | 100.0% | 100.0% |

### By file format

| Format | Field accuracy | Processing time (median) |
|---|---|---|
| csv | 100.0% (27/27) | 16.94s |
| jpg | 100.0% (90/90) | 17.53s |
| pdf | 100.0% (99/99) | 15.82s |
| png | 100.0% (98/98) | 17.88s |
| tiff | 100.0% (18/18) | 17.13s |
| txt | 100.0% (8/8) | 14.91s |
| xlsx | 100.0% (45/45) | 18.22s |

### Line items

- Documents with the right number of line items: 100.0%
- Items expected / extracted / fully correct: 187 / 187 / 183
- Per column: description 100.0%, quantity 97.9%, unit_price 100.0%, amount 100.0%

### Validation status (expected -> actual)

- FAILED -> FAILED: 6
- NEEDS REVIEW -> NEEDS REVIEW: 7
- PASSED -> PASSED: 29

## Processing time (successful documents, first round)

| Stage | Median | p95 | Max |
|---|---|---|---|
| ingestion | 3.58s | 14.00s | 14.71s |
| extraction | 2.05s | 2.83s | 2.98s |
| validation | 0.51s | 0.77s | 0.80s |
| storage | 1.58s | 2.09s | 2.15s |
| indexing | 3.42s | 5.67s | 6.23s |
| **whole pipeline (one document)** | 17.37s | 28.39s | 29.13s |
| upload -> done (includes queue wait) | 88.44s | 148.19s | 158.58s |

## Success and failure

- Uploaded 48 files: 3 rejected at upload, 45 accepted.
- Accepted: 44 processed, 1 failed, 0 unfinished; 1 needed a retry.

| File | Expected | Outcome | Failed stage | Attempts | Error |
|---|---|---|---|---|---|
| evaltest_broken_blank_page.png | failed | failed | extraction | 3 | ValueError: Cannot extract invoice information from an empty document. |
| evaltest_broken_corrupt.jpg | rejected | rejected | – | – | 'evaltest_broken_corrupt.jpg': The content is not a .jpg file. |
| evaltest_broken_empty.png | rejected | rejected | – | – | 'evaltest_broken_empty.png' is empty. |
| evaltest_broken_garbage.pdf | rejected | rejected | – | – | 'evaltest_broken_garbage.pdf': The PDF cannot be opened. |

## Bulk upload / throughput

| Worker processes | Documents | Upload request | Processing span | Documents/min | Median latency | p95 latency | Failed | Field accuracy | Agreement with round 1 |
|---|---|---|---|---|---|---|---|---|---|
| 4 | 45 | 73.1s | 229.8s | 11.75 | 88.44s | 148.19s | 1 | 100.0% | – |

## Documents with extraction errors (first round)

| File | Format | Fields correct | Wrong fields | Line items correct |
|---|---|---|---|---|

## Method

- The dataset is generated by `app/evaluation/dataset/generate.py` (fixed seed) with the printed values as labels; the two real invoices are labeled by hand. Fields the document itself leaves ambiguous are not scored.
- Each round uploads all files in ONE request to the real API and runs N worker processes on the PostgreSQL job queue; nothing is mocked. Accuracy, status and timing come from the first round; later rounds measure throughput and how consistent the results are.
- Field rules: see `app/evaluation/metrics.py` (text case/punctuation-insensitive, numbers within 0.01, any valid reading of a date, missing values must stay empty).
- Retries were set to 5 s (instead of 30 s) for this run so that failing files do not dominate the wall time.
- Per-document details: `results.json` and `documents.csv` next to this report.
