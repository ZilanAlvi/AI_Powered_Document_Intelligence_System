# Testing and evaluation (Task 7)

Everything runs from the project root with the virtual environment active.

## 1. Automated tests

```bash
pytest                          # all tests except the paid Gemini test
pytest -m "not db"              # no database needed (about 1 s)
pytest -m "not db and not ocr"  # fastest: no database, no OCR engine
RUN_LLM_TESTS=1 pytest -m llm   # one real Gemini extraction
```

| File | Covers |
|---|---|
| `tests/test_ingestion.py` | file type detection, PDF/text loaders, broken and unsupported files, directory processing |
| `tests/test_ocr.py` | real OCR on clean images, phone/office scans, scanned PDFs, TIFF, blank pages |
| `tests/test_spreadsheets.py` | CSV (delimiters, encodings, BOM, gaps) and Excel (several sheets, corrupt files) |
| `tests/test_extraction.py` | number parsing, normalization of the AI answer (invented values discarded, unreadable numbers, weak supplier, `$`-only currency, tax never calculated), retries on invalid JSON, empty documents |
| `tests/test_validation.py` | every validation rule and the PASSED / NEEDS REVIEW / FAILED decision |
| `tests/test_api.py` | upload (bulk, duplicates, rejected and oversized files), status, results, text, file, listings, corrections, confirmation of uncertain fields, reprocessing, deletion, search, chat |
| `tests/test_failures.py` | corrupt files, AI outage → retry → failed, recovery on retry, missing stored file, worker crash, stuck jobs, reprocessing failed documents |
| `tests/test_metrics.py` | the evaluation's own scoring rules |

**Database tests are isolated.** Every document they create is named `evaltest_*` and is deleted at the end of the session. Their jobs are queued with a start time one day ahead, so a running backend never picks them up. The AI extraction is replaced by a canned answer, so they cost nothing.

## 2. Labeled dataset

```bash
python -m app.evaluation.dataset.generate
```

This writes `dataset/files/` (49 files) and `dataset/labels.json`:

- **40 generated invoices with known values:**
  - formats: PNG, JPG/TIFF scans (light and heavy), PDF with a text layer, scanned PDF, XLSX, CSV;
  - three layouts and five currencies;
  - European number format and several date formats;
  - 11 with deliberate errors that validation must catch: wrong subtotal, wrong total, no tax.
- **7 broken files:** empty, corrupt, truncated PDF, unrepairable PDF, blank page, unsupported type, and a letter that is not an invoice.
- **The 2 real invoices**, labeled by hand.

The generator uses a fixed seed, so it always produces the same dataset.

## 3. Evaluation

```bash
python -m app.evaluation.evaluate                  # rounds with 1, 2 and 4 workers
python -m app.evaluation.evaluate --workers 1      # accuracy only, one round
python -m app.evaluation.evaluate --limit 8        # quick check
```

The evaluation runs the real system:
- the API in its own process;
- worker processes on the PostgreSQL queue;
- OCR, Gemini extraction, validation, storage and indexing.

Each round uploads the whole dataset in one request. It refuses to start while another worker would compete for the jobs, so stop the backend on :8000 first (or start it with `RUN_WORKER=false`).

Output goes to `reports/`:
- `evaluation_report.md`:
  - extraction accuracy per field and per format;
  - line-item accuracy;
  - validation status accuracy;
  - time per stage (median and p95);
  - success and failure rates;
  - throughput per worker count;
  - run-to-run agreement.
- `documents.csv`: one row per file.
- `results.json`: everything, including every compared value.
