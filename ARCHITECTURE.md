# Architecture

How the AI-Powered Document Intelligence System is built: its components, how a document is processed, how the chat answers questions, how the system is evaluated, and the database design. For setup, see [README.md](README.md).

The diagrams are in [diagram/](diagram/). Each one is available as **Mermaid source** (`.mmd`, which renders on GitHub and in VS Code with a Mermaid extension) and as a **PNG** image. To re-render after editing a `.mmd` file, paste it into <https://mermaid.live> or use the Mermaid CLI.

## Contents

1. [System architecture](#1-system-architecture)
2. [Document processing pipeline](#2-document-processing-pipeline)
3. [Chat (RAG) flow](#3-chat-rag-flow)
4. [Evaluation system](#4-evaluation-system)
5. [Database schema](#5-database-schema)

| Diagram | Files | Shows |
|---|---|---|
| System architecture | `diagram/architecture.*` | Every component and how they connect |
| Document processing pipeline | `diagram/processing_pipeline.*` | One document from upload to searchable data, with failure and retry paths |
| Chat (RAG) flow | `diagram/chat_rag_flow.*` | What happens when a question is asked |
| Evaluation system | `diagram/evaluation_system.*` | How the system is measured (Task 7) |
| Database schema | `diagram/database_schema.*` | All 13 tables, their columns and relationships |

---

## 1. System architecture

![System architecture](diagram/architecture.png)

Seven layers:

1. **Clients:** the main web UI (React, port 3000), the CLI `query.py`, and the evaluation UI (port 3001).
2. **Backend API** (FastAPI, port 8000):
   - middleware for security headers, per-client rate limits and CORS;
   - the REST endpoints;
   - the upload checks;
   - the chat (RAG) service.
3. **Background workers:** N worker processes (`WORKER_PROCESSES`), each with its own OCR engine.
   - A supervisor restarts any worker that crashes.
   - Jobs are claimed from the PostgreSQL queue with `FOR UPDATE SKIP LOCKED`.
   - Each document passes through 5 stages: ingestion → AI extraction → validation → storage → indexing.
4. **OCR engine (per page):**
   - adaptive preprocessing, then a Bangla-script check;
   - **PaddleOCR PP-OCRv5** is the main engine; **Indra** is the fallback when PaddleOCR crashes or finds no text;
   - Bangla pages go to the **Indra + EasyOCR hybrid**.
5. **AI services**, through one gateway (`app/services/llm.py`):
   - Gemini `gemini-3.5-flash-lite` for extraction, answers and question rewriting;
   - automatic fallback to Groq `gpt-oss-20b` when Gemini fails;
   - Gemini embeddings (768 dimensions) for semantic search.
6. **Data:** PostgreSQL (with pgvector and full-text search; local, Docker or hosted, e.g. Render) and the uploaded files in `uploads/`.
7. **Evaluation backend** (port 8100):
   - runs the real system in isolation (a private API on port 8765 and its own workers);
   - computes the metrics, with an LLM judge for faithfulness;
   - saves every run under `app/evaluation/reports/runs/`.

### Where each part lives in the code

| Layer | What | Where |
|---|---|---|
| **Clients** | Main web UI (React + Vite, port 3000), command-line chat `query.py`, evaluation UI (port 3001) | `app/UI/`, `query.py`, `app/evaluation/UI/` |
| **Backend API** | FastAPI on port 8000: uploads, status, results, invoices, corrections, reprocessing, search, chat. Security headers, rate limits and CORS. | `app/apis/` |
| **Background workers** | `WORKER_PROCESSES` processes, each with its own OCR engine. They claim jobs from a PostgreSQL queue (`FOR UPDATE SKIP LOCKED`). A supervisor restarts crashed workers. | `app/apis/worker.py`, `app/apis/services/jobs.py` |
| **Ingestion** | PDF text layer (PyMuPDF), OCR for scans and images, Excel and CSV (pandas), Office and HTML files | `app/ingestion/` |
| **OCR** | Adaptive preprocessing, then PaddleOCR as the main engine. Indra is the fallback. Bangla pages go to an Indra + EasyOCR hybrid. | `app/ingestion/loaders/ocr/` |
| **AI extraction** | LLM in JSON mode. Code then drops any value not found in the document and never calculates missing values. | `app/extraction/` |
| **Validation** | Plain code: missing fields, sums, line items, duplicates. The result is PASSED, NEEDS REVIEW or FAILED. | `app/validation/` |
| **LLM gateway** | Gemini (`LLM_MODEL`) first, with automatic fallback to Groq (`FALLBACK_LLM_MODEL`) and a cooldown | `app/services/llm.py` |
| **Search and chat** | Hybrid search: full-text plus pgvector (Gemini embeddings, 768 dimensions), merged by reciprocal rank fusion. Chat has conversation memory, follow-up rewriting, an answer cache, and cited answers. | `app/services/retrieval/`, `app/services/conversation/` |
| **Data** | PostgreSQL with `vector` and `pg_trgm`; uploaded files in `uploads/` | `database_migrations/`, `app/db/` |
| **Evaluation** | Runs the real system in isolation on a labeled dataset and computes the metrics, with an LLM judge for faithfulness | `app/evaluation/` |

**Why there's no Redis:** the job queue lives in PostgreSQL. A document spends its time in OCR, the AI call and indexing (17.37 s median for the whole pipeline in the evaluation run of 2026-12-07 00:56, `app/evaluation/reports/runs/20261207-005659/`), so the queue isn't the bottleneck: 4 workers processed 45 documents at 11.75 documents/min. A run on 2026-12-06 measured the scaling directly: 3.35 → 6.54 → 11.97 documents/min with 1 → 2 → 4 workers, almost proportional. That run's report file was later overwritten; its numbers are recorded in the README's Performance section. Keeping a job and its results in one database also means they can never get out of sync.

---

## 2. Document processing pipeline

![Processing pipeline](diagram/processing_pipeline.png)

**Upload checks:**
- the file type is supported;
- the content really matches that type (magic bytes);
- size, page and pixel limits;
- an exact re-upload (same SHA-256) is recorded as a duplicate instead of being processed again.

**Ingestion:**
- **PDF pages with a text layer** are read directly (PyMuPDF); scanned pages are rendered and OCR'd.
- **Images** go through adaptive preprocessing, then the OCR routing.
- **Spreadsheets** are parsed with pandas, keeping every sheet.

**Extraction:** an LLM in JSON mode, followed by code that discards any value not found in the document and never calculates missing values.

**Validation:** plain code. Any review reason makes the status NEEDS REVIEW or FAILED.

**Failures:**
- AI errors are retried with a growing delay.
- Unreadable files are not retried, because they would fail the same way again.
- If a worker dies (its heartbeat stops), its job goes back into the queue.
- Failed documents can be reprocessed.

**Review loop:** a correction or confirmation triggers re-validation, is recorded in the correction history, and rebuilds the search entries.

---

## 3. Chat (RAG) flow

![Chat flow](diagram/chat_rag_flow.png)

1. **Conversation memory:** a running summary plus the most recent messages.
2. **Follow-ups are rewritten** into standalone questions ("and the tax?" → "What is the tax of invoice 01234?").
3. **Named invoices narrow the search:** if the question names an invoice or file, only that document is searched.
4. **Answer cache:**
   - an exact match is used directly;
   - for similar questions, it requires the same invoice numbers and an LLM check that the meaning is the same;
   - it's cleared whenever a document changes.
5. **Hybrid search:** keyword search (full-text) and semantic search (pgvector), merged with reciprocal rank fusion.
6. **Live validation status, corrections and confirmations** are added to the retrieved passages.
7. **The answer** is cited, uses corrected values, and says "not found" instead of inventing.

---

## 4. Evaluation system

![Evaluation system](diagram/evaluation_system.png)

**Inputs:** the files to evaluate, plus an optional golden dataset (`labels.json`) and optional questions (`questions.json`). Each input unlocks metrics:

| Input | Metrics |
|---|---|
| Files only | success / failure rate, expected outcome, time per stage (median, p95), throughput |
| + golden dataset | field accuracy, precision, recall, F1, hallucination rate, line-item accuracy, validation-status accuracy |
| + questions | faithfulness (LLM judge), context precision, context recall, answer correctness, refusal accuracy |

**Isolation:**
- The run checks first that no other worker could interfere.
- Test documents are named `evaltest_*`.
- Documents, files and processes are all removed afterwards.

**The LLM judge:**
- It's a different model than the one answering, and it never sees the expected answer.
- Its quotes are verified by code.
- A fallback chain covers rate limits: `gemini-3-flash-preview` → `gemini-3.5-flash` → Groq `gpt-oss-120b`.

---

## 5. Database schema

![Database schema](diagram/database_schema.png)

PostgreSQL, with the `vector` (pgvector) and `pg_trgm` extensions. The schema is created by `database_migrations/001`–`004`.

### Tables

| Table | Purpose | Key points |
|---|---|---|
| **documents** | One row per uploaded file | `file_hash` (SHA-256) detects exact re-uploads; `status` is queued / processing / completed / failed; `duplicate_of_document_id` points to the original |
| **document_pages** | Extracted text per page | `source` (text layer or OCR), `ocr_engine` (which engine read the page), `mean_confidence`; full-text `search_vector` |
| **invoices** | Extracted invoice fields | The 9 required fields; `field_details` (JSON per field: status, evidence, original value, who corrected or confirmed it); `uncertain_fields` / `missing_fields`; validation `status` and `review_reasons`; `duplicate_key` (supplier + number) for duplicate-invoice detection; `extraction_model` (which model answered, including the fallback) |
| **line_items** | Invoice lines | quantity, unit price, amount, evidence, uncertain fields per line |
| **validation_issues** | Each rule violation | `code` (e.g. `LINE_ITEMS_SUBTOTAL_MISMATCH`), `field`, `severity` (error / warning), readable `message` |
| **corrections** | Audit trail of manual changes | old and new value, who, why, when; a row with old = new records a **confirmation** ("correct as is") |
| **processing_jobs** | The job queue | `status`, `current_stage`, `attempt` / `max_attempts`; `queued_at` in the future = retry delay; `updated_at` = heartbeat |
| **processing_events** | Processing history | One row per stage per attempt, with duration and details; powers the History tab and the timing metrics |
| **document_chunks** | Search index | `chunk_type` is invoice_summary or page_text; `embedding` vector(768) with an HNSW cosine index; full-text `search_vector` for hybrid search |
| **conversations** | Chat sessions | Running `summary` of older turns, `focus_document_ids` (documents being discussed, at most 3) |
| **conversation_messages** | Chat turns | `standalone_question` (rewritten follow-up), cited `sources`, `answer_source` (generated / cache / memory) |
| **answer_cache** | Reusable answers | Normalized question for exact matches, embedding for similar questions, `scope_key` (search mode and filters); only used while newer than the latest data change |
| **schema_migrations** | Applied migrations | version and date |

### Relationships

- A **document** has many pages, invoices, jobs, processing events and search chunks. Deleting a document cascades to all of them.
- An **invoice** has many line items, validation issues and corrections.
- **corrections → line_items** is optional: invoice-level fields have no line item.
- **processing_events → processing_jobs** is optional: the job ID is kept for events that came from a job.
- **Self-references:** `documents.duplicate_of_document_id` (exact re-upload) and `invoices.duplicate_of_invoice_id` (same supplier and invoice number in another file).
- A **conversation** has many messages. `focus_document_ids` stores document IDs without a foreign key, so deleting a document never breaks a chat.

### Indexes (why queries are fast)

| Index | Used for |
|---|---|
| `processing_jobs (status, queued_at)` | Workers claiming the next job |
| `document_chunks.embedding` **HNSW** (cosine) | Semantic search |
| `document_chunks.search_vector`, `document_pages.search_vector` **GIN** | Keyword (full-text) search |
| `invoices.supplier_name / customer_name / invoice_number`, `line_items.description` **GIN trigram** | Fast partial and fuzzy text filters |
| `invoices (duplicate_key)`, `documents (file_hash)` | Duplicate detection |
| `invoices (requires_review) WHERE requires_review` | The review queue |
| `invoices (invoice_date_parsed)`, `invoices (total)`, `invoices (status)` | Filters on the Invoices page |
| `answer_cache (scope_key, question_normalized)` + **HNSW** on its embedding | Exact and similar cached questions |
| `processing_events (document_id, created_at)` | Processing history per document |

Triggers keep `updated_at` current on documents, invoices, processing_jobs and conversations. `processing_jobs.updated_at` doubles as the worker heartbeat used to detect stuck jobs.
