# AI-Powered Document Intelligence System

An AI system that reads business documents such as invoices, receipts, scans and spreadsheets. It extracts and checks their data, flags what a person must review, makes everything searchable and answerable in plain language, and measures its own accuracy.

Upload invoices in almost any format: PDF, phone photo, scan, Excel or CSV. The system then:

1. **reads** the document, using OCR for images and scans, in English and Bangla;
2. **extracts** the invoice data with AI: invoice number, date, supplier, customer, subtotal, tax, total, currency and line items;
3. **validates** it: missing fields, wrong sums, duplicates. Anything doubtful is flagged for a person to review;
4. **stores** everything in PostgreSQL and makes it **searchable** by keyword and by meaning;
5. lets you **chat** with your invoices ("What was billed to Richard Sanchez?"). Every answer shows the source document.

---

## Contents

**About the project**
- [What it can do](#what-it-can-do)
- [Demo videos](#demo-videos)
- [What this project uses](#what-this-project-uses)
- [Performance](#performance)

**Setup, step by step**
1. [What you need](#1-what-you-need)
2. [Get the code and install Python packages](#2-get-the-code-and-install-python-packages)
3. [Set up the database](#3-set-up-the-database)
4. [Create the `.env` settings file](#4-create-the-env-settings-file)
5. [Create the database tables](#5-create-the-database-tables)
6. [Start the backend](#6-start-the-backend)
7. [Start the web interface](#7-start-the-web-interface)
8. [Try it out](#8-try-it-out)
9. [Optional: the command-line chat](#9-optional-the-command-line-chat)
10. [Optional: tests and evaluation](#10-optional-tests-and-evaluation)
11. [Troubleshooting](#11-troubleshooting)

**How it's built**

12. [How it works (the pipeline)](#12-how-it-works-the-pipeline)
13. [Codebase guide](#13-codebase-guide)
14. [Codebase architecture](#14-codebase-architecture)

---

## What it can do

### Reading documents
- **Many formats:** PDF, JPG, PNG, TIFF, BMP, WEBP, XLSX, XLS, CSV, and also Word, PowerPoint, HTML and text files.
- **Multi-page PDFs and TIFFs, and Excel files with several sheets.** Pages with a text layer are read directly; scanned pages go to OCR.
- **Poor-quality images:** phone photos and scans are cleaned up only when needed (resized, denoised, contrast fixed) before OCR.
- **Bangla and English:** Bangla pages are detected automatically and sent to a Bangla OCR engine. Bangla digits are read too.
- **A backup OCR engine:** if the main engine fails or finds no text, a second engine tries.
- **Broken files** (corrupted, empty, truncated, unsupported) are rejected with a clear reason instead of crashing anything.

### Extracting the data with AI
- **The nine invoice fields plus every line item** (description, quantity, unit price, amount), as structured JSON.
- **Never invents values.** A value that isn't on the document stays empty. Missing values (for example the tax) are never calculated.
- **Every field shows its evidence:** the text it came from, and whether it was **found**, **uncertain** or **missing**.
- **A backup AI model:** if Gemini fails or is rate-limited, Groq takes over automatically, and the system records which model answered.

### Validating and reviewing
- **Automatic checks:**
  - missing required fields;
  - unreadable dates and amounts;
  - line items that don't add up to the subtotal;
  - subtotal plus tax that doesn't equal the total;
  - duplicate invoices.
- **Three clear results:** **Passed**, **Needs review** (warnings) or **Failed** (real errors), each with readable reasons. The "Needs review" list works as a review queue.
- **Duplicate detection:** the exact same file uploaded again isn't processed twice, and the same invoice in a different file is flagged.
- **Manual corrections in the web page:** correct a wrong value, or **confirm** an uncertain one as correct. The invoice is validated again at once.
- **A full audit trail:** every correction is saved with its old value, new value, who made it, why and when.

### Processing at scale
- **Background processing:** uploading many files returns immediately. Worker processes handle the documents in parallel, and you can watch each one's progress live.
- **Reliable:**
  - failed AI calls are retried with a growing delay;
  - if a worker crashes, its job is picked up again;
  - failed documents can be reprocessed, one at a time or all at once.
- **A processing history** for every document, with each stage and how long it took.

### Search and chat
- **Three search modes:**
  - **keyword** (exact words);
  - **semantic** (same meaning, different words);
  - **hybrid** (both combined).

  You can filter by status, supplier, customer, amount and date. Every result shows its source file, page and validation status.
- **Chat with your invoices:** answers come **only from your documents**, with citations. When something isn't there, it says "not found" instead of guessing.
- **Remembers the conversation:** ask a follow-up like "and the tax?" without repeating which invoice you mean.
- **Instant repeat answers:** questions asked before, even in different words, are answered from a cache. It's used only while the documents haven't changed since.
- **Corrections show up everywhere at once:** after a correction, search and chat use the new value.
- **`\error <file>`** in the chat explains why a document needs review.

### Interfaces and security
- **Web interface** (React) for uploading, reviewing, correcting, searching and chatting.
- **REST API** with interactive **Swagger** documentation, and a **command-line chat** (`query.py`).
- **Safe uploads:**
  - each file's content is checked against its type;
  - size, page and pixel limits apply;
  - limits per client protect the AI quota;
  - security headers are set on every response.
- **Runs locally or in Docker**, with a hosted PostgreSQL database (Render) or a local one.

### Testing and evaluation
- **Automated tests** for:
  - document processing, OCR and spreadsheets;
  - AI extraction and validation;
  - every API endpoint;
  - failure scenarios: AI outages, worker crashes, stuck jobs, corrupted files.
- **A built-in evaluation** runs the real system on a labeled dataset of 49 files (generated invoices in every format, broken files, and real invoices labeled by hand). It reports:
  - **extraction quality:** precision, recall and F1 per field and per format; the **hallucination rate** (values filled in that aren't on the document); line-item accuracy and validation-status accuracy;
  - **chat quality:**
    - **faithfulness:** is every claim supported by its sources? An independent AI judge checks this, and code verifies the judge's quotes;
    - **answer correctness** and refusal accuracy;
    - **context precision and recall:** did search find the right passages?
  - **speed and reliability:** time per stage, throughput with 1, 2 and 4 workers, success and failure rates, and agreement between repeated runs.
- The evaluation has **its own web interface**. You can upload your own files and labels, and compare runs. The latest results are in [app/evaluation/reports/evaluation_report.md](app/evaluation/reports/evaluation_report.md). How to run it is in [step 10](#10-optional-tests-and-evaluation).

---

## Demo videos

Five videos, about 56 minutes in total, walk through the whole system. They are in the [demo_video/](demo_video/) folder. Watch them in order, or jump to the part you need.

| # | Video | Length | What it shows |
|---|---|---|---|
| 0 | [Introduction: the problem and the solution](demo_video/Introduction%20%28the%20problem%20and%20the%20solution%29.mp4) | 4:05 | The problem and the solution in one animated overview, with narration. It covers:<br>• **the problem:** thousands of documents a day typed in by hand, and its four costs: time, errors, checking the numbers, and finding documents later;<br>• **messy inputs:** digital PDFs, crooked phone photos, poor scans, Excel with several sheets, CSV with broken encoding, corrupted files, Bangla photos;<br>• **the solution in one picture:** upload, the API answers at once, the job queue, background workers, and the five processing stages, through to search and chat. |
| 1 | [Upload and processing](demo_video/1.%20Upload%20and%20processing.mp4) | 13:37 | Uploading a digital PDF, a phone photo, Excel, CSV, a Bangla invoice and a corrupted file at once, processed by 4 parallel workers. It covers:<br>• **live progress** through each stage: OCR (ingestion), AI extraction, validation, storage and indexing;<br>• the **time of every stage** in the History tab, and why OCR is the slowest part on a CPU;<br>• how the **Bangla invoice is detected and routed** to the Bangla OCR engine, and why;<br>• the extracted fields and line items, the validation result and its reasons for every document;<br>• how the corrupted file is rejected. |
| 2 | [Invoices and search](demo_video/2.%20Invoices%20and%20search.mp4) | 4:55 | Finding information in the processed documents. It covers:<br>• the **Invoices page**: every document as one structured invoice, traceable to its file;<br>• **filters** by validation status (Passed, Needs review, Failed, which works as the review queue) and by supplier, including Bangla text;<br>• the three **search modes**: keyword, semantic and hybrid, and how hybrid ranking combines the first two;<br>• search **filters and scope** (invoice summaries or page text);<br>• **searching in Bangla** and for an exact invoice number, with the source, status and match type of every result. |
| 3 | [Chat and corrections](demo_video/3.%20chat%20and%20corrections.mp4) | 13:38 | Asking questions in plain language, and fixing what the system got wrong. It covers:<br>• **asking about an invoice**, and the answer with its sources;<br>• the **answer cache**: the same question in different words is answered from the cache, and why that's safe;<br>• **follow-up questions** understood from conversation memory, without naming the invoice again;<br>• **checking the sources** behind an answer, and the `\error` command, which explains why a document needs review;<br>• **correcting the Bangla invoice** field by field (values, currency, date), why each edit was needed, and why the Bangla date still shows an error;<br>• the **History tab**, and why saving takes a moment (the invoice is validated and re-indexed with new embeddings);<br>• a **question across several invoices**, and correcting the phone-photo invoice;<br>• **answers that use the corrected values** straight away;<br>• how the **Groq backup model** takes over when Gemini fails (and how the answer shows which model replied), and why the embeddings use 768 dimensions. |
| 4 | [Evaluation](demo_video/4.%20Evaluation.mp4) | 19:44 | How the system's accuracy is measured, in two parts.<br>• **Running an evaluation:** why evaluate; the golden dataset (the correct values) and the chat questions; choosing files and settings; the check that rejects a wrong input file; then the live run (upload, processing, chat questions, judging).<br>• **Reading the results:** the overview; extraction **precision, recall and F1** and what they mean; results by format; line items and validation status; the Documents tab; the chat metrics (**context precision and recall, faithfulness, correctness**); looking inside one question with the judge's verdict; performance (time per stage, throughput).<br>• **Why results can differ** on another machine or another run. |

> Click a video to open it. On GitHub, the video opens on its file page; use **View raw** or **Download** if it doesn't play there.

---

## What this project uses

| Part | What is used | Used for | Why this choice |
|---|---|---|---|
| **Database** | **PostgreSQL on [Render](https://render.com)** (managed), with the **pgvector** and **pg_trgm** extensions | Documents, extracted invoices, validation results, corrections, the job queue, chat history, the answer cache, and the search index | One database for everything: the job queue, the data and the vectors can never get out of sync, and no extra service (Redis, a vector DB) is needed. Render runs it for me, so there's nothing to install. |
| **Main LLM** | Google **Gemini `gemini-3.5-flash-lite`**, through Gemini's OpenAI-compatible endpoint | Extracting invoice fields (JSON mode), answering chat questions, rewriting follow-up questions, summarizing long conversations, checking if a cached answer fits a new question | Fast, cheap, has a free tier, and reads English and Bangla well. |
| **Backup LLM** | **Groq `openai/gpt-oss-20b`** | Takes over automatically when Gemini fails or is rate-limited. Gemini is then skipped for 60 seconds before it is tried again. | A different provider, so one outage can't stop the system. Groq is very fast and uses the same OpenAI-style API. |
| **Embeddings** | Google **`gemini-embedding-2`**, **768 dimensions**, stored in pgvector with an HNSW index | Semantic search, and finding similar questions in the answer cache | The model supports smaller vectors with little quality loss. 768 instead of the full size makes storage smaller and search faster. |
| **OCR (main)** | **PaddleOCR** (PP-OCRv5) | Reading scans, photos and scanned PDF pages | Accurate on invoices and fast on a normal CPU. |
| **OCR (fallback)** | **Indra OCR** | Used when PaddleOCR crashes or finds no text on a page | A second engine, so one engine's failure doesn't fail the document. |
| **OCR (Bangla)** | **Indra + EasyOCR** hybrid | Pages detected as Bangla script are sent here automatically | Indra finds the text lines; EasyOCR reads the Bangla letters. |
| **Evaluation judge** | **Gemini `gemini-3-flash-preview`**, then `gemini-3.5-flash`, then Groq `openai/gpt-oss-120b` when rate-limited | Scoring whether chat answers are faithful to their sources (evaluation only) | A different, stronger model than the one that answers, so the system doesn't grade its own work. Its quotes are checked by code. |
| **Backend** | Python 3.11, **FastAPI**, background worker processes | REST API, upload checks, processing jobs | |
| **Frontend** | **React** + Vite + Tailwind | The web interface (and the evaluation interface) | |

All the model names are settings in `.env`, so you can swap any of them without changing code.

---

## Performance

Every number in this section comes from the system's own evaluation reports in [app/evaluation/reports/](app/evaluation/reports/). Nothing is estimated. The source of each table is shown under it.

| Report | What it is |
|---|---|
| [reports/evaluation_report.md](app/evaluation/reports/evaluation_report.md) | **Latest full run**, 2026-12-07 20:48 (also saved as [runs/20261207-204820/](app/evaluation/reports/runs/20261207-204820/evaluation_report.md)) |
| [runs/20261207-005659/evaluation_report.md](app/evaluation/reports/runs/20261207-005659/evaluation_report.md) | **Earlier full run**, 2026-12-07 00:56, with the same dataset and settings |
| [reports/ocr_benchmark.md](app/evaluation/reports/ocr_benchmark.md) | OCR engines compared on 27 image and scanned files |
| [reports/bangla_ocr.md](app/evaluation/reports/bangla_ocr.md) | OCR engines compared on a Bangla invoice photo |
| `results.json` in each run folder | Every compared value, every chat answer, and the model that answered it |

**How a run works:**
- **Files:** 48 labeled files, uploaded in **one request** to the **real system**. That's 43 invoices in 7 formats, plus broken and non-invoice files. Nothing is mocked.
- **Processing:** 4 worker processes do OCR, then Gemini extraction, validation, storage and indexing.
- **Chat:** 40 labeled questions are asked through `POST /ask`.
- **Scoring:** results are compared with the correct values by code. Only answer faithfulness uses an AI judge.

### Results at a glance

| Metric | Latest run (20:48) | Earlier run (00:56) |
|---|---|---|
| **Extraction accuracy** (all scored fields) | **100.0%** (385/385) | **100.0%** (385/385) |
| Documents with every field correct | 100.0% (43/43) | 100.0% (43/43) |
| **Extraction precision / recall / F1** | **100.0% / 100.0% / 100.0%** | 100.0% / 100.0% / 100.0% |
| **Hallucination rate** (invented values) | **0.0%** | 0.0% |
| Line items fully correct | 95.7% (179/187) | 97.9% (183/187) |
| Validation status correct | 92.9% (see [why](#why-the-two-runs-differ)) | 100.0% |
| **Document success rate** (accepted files) | **97.8%** (44/45) | 97.8% (44/45) |
| **Failure rate** (accepted files) | **2.2%** (1/45), the blank page, which is expected to fail | 2.2% (1/45) |
| Outcome as expected (including broken files) | 100.0% | 100.0% |
| Processing time per document (median / p95) | 20.85 s / 35.06 s | 17.37 s / 28.39 s |
| Throughput with 4 workers | 8.92 documents/min | 11.75 documents/min |
| Throughput with 1 → 2 → 4 workers | 3.35 → 6.54 → 11.97 documents/min, from a run on 2026-12-06 ([see note](#scaling-with-more-workers)) | |
| **Chat: context precision / context recall** | 96.5% / 100.0% (38/38) | 100.0% / 100.0% (38/38) |
| **Chat: faithfulness** | **100.0%** (0 unsupported claims of 76) | 100.0% (0 of 68) |
| **Chat: answer correctness** | **100.0%** (40/40) | 100.0% (40/40) |
| Chat: refusal accuracy | 100.0% | 100.0% |
| Chat answer time (median / p95) | 6.04 s / 17.22 s | 4.24 s / 8.90 s |
| Chat answers given by the backup model (Groq) | 0 of 40 | 11 of 40 |

*Source: the "Summary" and "Chat (RAG) evaluation" tables of both evaluation reports.*

### What each metric means

| Metric | What it tells you | How it's calculated | Checked by |
|---|---|---|---|
| **Extraction accuracy** | How many invoice fields were extracted correctly | correct fields ÷ scored fields. Text ignores case and punctuation, numbers must match within 0.01, and dates can be in any valid format | code |
| **Precision** | When the system fills in a value, how often it's right | TP ÷ (TP + FP). A wrong value or an invented value counts as FP | code |
| **Recall** | Of the values printed on the document, how many were found correctly | TP ÷ (TP + FN). A missed or wrong value counts as FN | code |
| **F1** | One number that balances precision and recall | 2 × P × R ÷ (P + R) | code |
| **Hallucination rate** | How often the system **invents** a value that isn't on the document, for example calculating a missing tax | fields filled in but absent ÷ fields absent from the document | code |
| **Line items fully correct** | Whether each invoice line is right in every column | lines matched by description (≥ 85% similar), and correct only if quantity, unit price and amount are all right | code |
| **Validation status correct** | Whether the system gave the expected Passed / Needs review / Failed result | matching status ÷ labeled statuses | code |
| **Document success rate** | How many accepted files were processed to the end | processed ÷ accepted | code |
| **Failure rate** | How many accepted files failed | failed ÷ accepted | code |
| **Outcome as expected** | Whether every file, including the deliberately broken ones, ended as it should (processed, rejected or failed) | expected outcome ÷ all files | code |
| **Processing time** | How long one document takes, from the start of processing to the end | median and 95th percentile (p95: 95% of documents were faster) | timer |
| **Throughput** | How many documents the system finishes per minute when many are uploaded at once | documents ÷ processing time span | timer |
| **Context precision** | Whether search returns passages from the **right** document, ranked first | average precision over the retrieved passages, rank-weighted | code |
| **Context recall** | Whether search returns **every fact** the answer needs | needed facts found in the passages ÷ needed facts | code |
| **Faithfulness** | Whether every claim in the answer is **supported by its sources**, with nothing made up | supported claims ÷ all claims. A separate AI judge quotes the passage behind each claim, and code checks that the quote really exists | AI judge + code |
| **Answer correctness** | Whether the answer contains the right value | expected facts found in the answer | code |
| **Refusal accuracy** | For questions whose answer isn't in the documents, whether it says "not found" instead of guessing | correct refusals ÷ such questions | code |

### Extraction by file format

| Format | Field accuracy (both runs) | Median time, latest run | Median time, earlier run |
|---|---|---|---|
| CSV | 100.0% (27/27) | 23.16 s | 16.94 s |
| JPG (scans, photos) | 100.0% (90/90) | 18.85 s | 17.53 s |
| PDF (text layer and scanned) | 100.0% (99/99) | 20.08 s | 15.82 s |
| PNG | 100.0% (98/98) | 21.12 s | 17.88 s |
| TIFF | 100.0% (18/18) | 25.81 s | 17.13 s |
| TXT | 100.0% (8/8) | 20.18 s | 14.91 s |
| XLSX | 100.0% (45/45) | 18.20 s | 18.22 s |

All 9 fields (invoice number, date, supplier, customer, currency, subtotal, tax, tax rate, total) were 100% correct in both runs, with 0% hallucination for every field.

**Line items:** description, unit price and amount were 100% correct. The only errors are in **quantity** (97.8% in the latest run). In the latest run, the 8 imperfect lines came from 4 files:
- 2 heavily degraded scans: `inv018_heavy_scan.jpg` (4/6 lines correct) and `inv019_heavy_scan.jpg` (0/1);
- 1 light scan: `inv013_scan.jpg` (6/7);
- the real "slogan" invoice, whose placeholder line descriptions are cut off (0/4).

*Source: "By file format", "Line items" and `documents.csv` in the reports.*

### Chat results by question type (latest run)

| Question type | Questions | Context precision | Context recall | Faithfulness | Correct |
|---|---|---|---|---|---|
| total | 10 | 100.0% | 100.0% | 100.0% | 100.0% |
| supplier | 6 | 91.7% | 100.0% | 100.0% | 100.0% |
| customer | 5 | 100.0% | 100.0% | 100.0% | 100.0% |
| line item | 5 | 100.0% | 100.0% | 100.0% | 100.0% |
| tax | 4 | 86.1% | 100.0% | 100.0% | 100.0% |
| why did it fail | 4 | 93.9% | 100.0% | 100.0% | 100.0% |
| missing tax ("not on the invoice") | 3 | 100.0% | – | 100.0% | 100.0% |
| unknown (answer not in any document) | 3 | – | – | 100.0% | 100.0% |

*Source: [reports/evaluation_report.md](app/evaluation/reports/evaluation_report.md), "Chat (RAG) evaluation".*

### Time per processing stage

| Stage | Latest run: median / p95 | Earlier run: median / p95 |
|---|---|---|
| Ingestion (reading and OCR) | 3.77 s / 13.32 s | 3.58 s / 14.00 s |
| Extraction (Gemini) | 5.39 s / 16.17 s | 2.05 s / 2.83 s |
| Validation | 0.51 s / 0.76 s | 0.51 s / 0.77 s |
| Storage | 1.62 s / 1.97 s | 1.58 s / 2.09 s |
| Indexing (embeddings) | 3.42 s / 4.35 s | 3.42 s / 5.67 s |
| **Whole pipeline, one document** | **20.85 s / 35.06 s** | **17.37 s / 28.39 s** |
| Upload to done, including the queue wait in a 45-file batch | 120.41 s / 202.17 s | 88.44 s / 148.19 s |

*Source: "Processing time" in both reports.*

### Scaling with more workers

How throughput grows when more worker processes run in parallel. The same 47 accepted documents were processed three times, with 1, 2 and 4 workers:

| Worker processes | Documents | Processing span | **Documents / min** | Median latency | p95 latency | Field accuracy | Agreement with round 1 |
|---|---|---|---|---|---|---|---|
| 1 | 47 | 841.5 s | **3.35** | 419.06 s | 735.72 s | 100.0% | – |
| 2 | 47 | 431.2 s | **6.54** | 199.98 s | 345.62 s | 100.0% | 100.0% |
| 4 | 47 | 235.5 s | **11.97** | 92.26 s | 153.81 s | 100.0% | 100.0% |

- **Throughput grew almost in proportion to the number of workers:** 2 workers were 1.95× faster than 1, and 4 workers were 3.57× faster. So the PostgreSQL job queue isn't the bottleneck.
- **Accuracy didn't change with parallel processing:** every round extracted 100% of the fields correctly, and every round gave the same results as round 1.

> **Note: measured on 2026-12-06.** This run's report file no longer exists. Every run overwrites `reports/evaluation_report.md`, and this run happened before runs were also saved in `reports/runs/`. The numbers above are copied from that run's evaluation log and report output, recorded at the time. Other conditions of that run differed from the two runs above: 47 files were accepted and 3 failed, and 17 chat requests failed (probably rate limits). So only its throughput and accuracy figures are quoted here. To re-measure, run `python -m app.evaluation.evaluate`, which uses 1, 2 and 4 workers by default.

### Success and failure

- **48 files uploaded; 3 rejected at upload, as expected:**
  - a corrupted JPG ("The content is not a .jpg file");
  - an empty PNG;
  - an unreadable PDF.
- **45 accepted: 44 processed, 1 failed.** The failure is a **blank page** (nothing to extract), which is expected to fail. It failed cleanly after 3 attempts.
- A **truncated PDF** was still processed, as expected.
- **Every file ended exactly as expected:** 100% "outcome as expected" in both runs.

*Source: "Success and failure" in both reports.*

### Why the two runs differ

Both runs extracted every field correctly. The differences have clear causes, which I checked in the run's `results.json`:

- **Validation status: 92.9% vs 100%.** Before the latest run, the demo files had been uploaded to the same database. Three of them are **byte-for-byte copies** of dataset invoices:
  - `1_digital_invoice.pdf` = `inv022`;
  - `3_excel_invoice.xlsx` = `inv033`;
  - `4_csv_invoice.csv` = `inv039`.

  So the system's **duplicate-invoice check** correctly marked the test copies as FAILED. Their fields and line items were all correct. This was a setup issue in the test, not an error.
- **Context precision: 96.5% vs 100%.** The same demo copies again. For the 3 questions below 100%, search returned passages from the demo copy as well as from the test file. The content is identical, but the file name differs, so those passages count as "wrong document".
- **Speed: 20.85 s vs 17.37 s per document.** The only stage that slowed down noticeably is **extraction** (median 2.05 s → 5.39 s, p95 2.83 s → 16.17 s), which is the time spent waiting for Gemini's API. The local stages took the same time. Throughput fell for the same reason (11.75 → 8.92 documents/min).

**What this means for your own results:**
- Accuracy should be similar on similar invoices.
- **Speed depends on the AI provider's response time and rate limits**, your CPU (for OCR) and your number of workers.
- If your database already contains copies of the test invoices, duplicate detection will lower the validation score and context precision, as above.

### OCR engines: which ones, and how they perform

The system uses **three OCR engines**, each for a different job:

| Engine | Role in the system | Why |
|---|---|---|
| **PaddleOCR** (PP-OCRv5) | **Main engine** for English and Latin-script pages | Most accurate on English invoices in the benchmark below |
| **Indra OCR** | **Fallback**: used when PaddleOCR fails or finds no text. It also finds the text lines for Bangla | Nearly as accurate and about 8× faster |
| **EasyOCR** (Bangla model) | Reads **Bangla** text, together with Indra (the `indra_easyocr` hybrid) | Best at reading Bangla letters and digits |

The code also supports a fourth engine, `mirage`, which isn't used and wasn't benchmarked.

**English and Latin-script invoices:** 27 image and scanned files, 414 labeled values.

| | PaddleOCR (main) | Indra OCR (fallback) |
|---|---|---|
| Text accuracy | **99.0%** (410/414) | 98.8% (409/414) |
| Time per file (median) | 1.28 s | **0.16 s** |
| Clean images (10 files) | 100.0% | 100.0% |
| Light scans (8 files) | 100.0% | 100.0% |
| Heavy scans (3 files) | 100.0% | 100.0% |
| Scanned PDFs (4 files) | **100.0%** | 97.9% |
| Real invoices (2 files) | 87.5% | 87.5% |

*Source: [reports/ocr_benchmark.md](app/evaluation/reports/ocr_benchmark.md). Both engines missed the same 4 values on the real "slogan" invoice (cut-off placeholder text), and Indra also missed one line description on a scanned PDF.*

**Bangla invoice:** a photo taken at an angle, with uneven light, shadow, noise and blur.

| Engine | Time | Bangla character accuracy | Key values read (of 11) | Gemini extraction checks passed (of 11) |
|---|---|---|---|---|
| PaddleOCR | 1.10 s | 18.0% | 0 | 0 (unusable) |
| Indra | 0.22 s | 94.0% | 8 | 7 (missed subtotal, tax, total, currency) |
| EasyOCR | 9.23 s | 94.8% | 8 | 9 (missed customer, currency) |
| **Indra + EasyOCR (used for Bangla)** | 4.36 s | **97.5%** | **11** | **10** (missed only currency) |

*Source: [reports/bangla_ocr.md](app/evaluation/reports/bangla_ocr.md). The 11 extraction checks are supplier, customer, invoice number, date, subtotal, tax, tax rate, total, currency, line-item count and line amounts. The invoice doesn't print a currency, so no engine can pass that check.*

That's why Bangla pages are **detected automatically and routed to the hybrid**. PaddleOCR can't read Bangla script (18% of characters), while the hybrid read every key value.

### Gemini vs Groq (main AI model vs backup)

| | Gemini `gemini-3.5-flash-lite` (main) | Groq `openai/gpt-oss-20b` (backup) |
|---|---|---|
| Chat questions answered (earlier run) | 29 | 11 (Gemini was rate-limited) |
| Answer correctness | **100%** (29/29) | **100%** (11/11) |
| Faithfulness (claims supported by sources) | **100%** (53/53) | **100%** (15/15) |
| Errors | 0 | 0 |
| Answer time: median | **4.13 s** | 5.58 s |
| Answer time: slowest | **5.36 s** | 12.20 s |

*Source: `rag.rows` in [runs/20261207-005659/results.json](app/evaluation/reports/runs/20261207-005659/results.json). Each answer records the model that gave it; the report shows "11 answered by the fallback model".*

**What this shows:**
- When Gemini was rate-limited, Groq took over automatically, and the **answers stayed fully correct and grounded**. The only visible difference was speed.
- Gemini was faster: a median of 4.13 s vs 5.58 s, and its slowest answer took 5.36 s vs 12.20 s.
- Gemini stays the main model; Groq is the safety net.

**Limits of this comparison:**
- It covers **chat answers only**. The reports don't record which model extracted each document, so extraction can't be compared per model. (In the database, `invoices.extraction_model` does record it.)
- Groq answered only 11 questions, which weren't chosen at random: they were mostly tax and line-item questions, asked while Gemini was rate-limited.

**The judge model:**
- The configured judge is `gemini-3-flash-preview`. When it was rate-limited, the backup judges took over.
- In the earlier run, all 40 answers were judged by Groq `openai/gpt-oss-120b`. In the latest run, 17 were judged by `gemini-3.5-flash` and 23 by `gpt-oss-120b`.
- A judge is never the same model as the one that answered, and its quotes are always checked by code.

---

## 1. What you need

| What | Version | Why |
|---|---|---|
| **Python** | 3.11 (recommended) | The backend: OCR, AI extraction, the API |
| **Node.js** | 20 or newer | The web interface (React) |
| **PostgreSQL** | 15 or newer, **with the `pgvector` extension** | Stores everything; pgvector is needed for semantic search |
| **A Gemini API key** | free tier works | AI extraction, chat answers and embeddings. Get one at <https://aistudio.google.com/apikey> |
| **A Groq API key** | optional | Backup AI model, used automatically when Gemini fails. Get one at <https://console.groq.com/keys> |
| **A Render account** | free plan works | Hosts the PostgreSQL database (step 3). Or use Docker or a local PostgreSQL instead |
| **Docker** | optional | Runs PostgreSQL on your own machine instead of Render |

**Disk and memory:** the OCR engines (PaddleOCR, EasyOCR with PyTorch, Indra OCR) are large. Allow about **5 GB of free disk** and **8 GB of RAM**. The first time a document is read, the OCR models are downloaded, so the first upload is slow and needs internet.

---

## 2. Get the code and install Python packages

Open a terminal in the project folder (the folder that contains this README).

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**macOS / Linux:**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

The install takes several minutes because of PyTorch and PaddlePaddle.

> If PowerShell says "running scripts is disabled", run this once and try again:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

**Every time you open a new terminal** for this project, activate the environment again (`.\.venv\Scripts\Activate.ps1` on Windows, `source .venv/bin/activate` on macOS/Linux). All commands below are run **from the project folder**.

---

## 3. Set up the database

You need a PostgreSQL database that has the **pgvector** extension. This project runs on **PostgreSQL hosted on Render** (Option A). You can also run it on your own machine (Options B and C).

### Option A: PostgreSQL on Render (what this project uses)

Render runs the database for you, so there's nothing to install and it's reachable from anywhere.

1. Create an account at <https://render.com> and open the **Dashboard**.
2. Click **New +**, then **Postgres**.
3. Fill in the form:
   - **Name:** for example `docintel-db`;
   - **Database:** for example `docintel`;
   - **Region:** the one closest to you. This project uses Oregon (US West);
   - **PostgreSQL version:** the newest one offered;
   - **Instance type:** Free is enough to try the project. Check Render's page for the current limits of the free plan; a free database can expire after a while.
4. Click **Create Database** and wait until the status says **Available** (a minute or two).
5. On the database page, open **Connect**, then the **External** tab, and copy the **External Database URL**. It looks like this:

   ```
   postgresql://docintel_user:PASSWORD@dpg-xxxxxxxxxxxx-a.oregon-postgres.render.com/docintel
   ```

6. Put that URL in `.env` as `DATABASE_URL` (step 4).

Notes:

- **Use the External URL**, not the Internal one. The Internal URL only works for services that also run inside Render.
- **pgvector:** Render's PostgreSQL includes the pgvector extension. You don't need to enable it yourself, because the setup script in step 5 runs `CREATE EXTENSION vector`.
- **SSL:** Render requires an encrypted connection. The project connects with SSL automatically. If you get an SSL error, add `?sslmode=require` to the end of the URL.
- **Keep the URL secret:** it contains the database password. Only put it in `.env`, never in code or in git.
- **Access:** by default Render accepts connections from any IP address (with the password). You can limit this under **Networking → Access Control** on the database page.

### Option B: Docker on your machine

```bash
docker run -d --name docintel-db -e POSTGRES_USER=docintel -e POSTGRES_PASSWORD=docintel -e POSTGRES_DB=docintel -p 5432:5432 pgvector/pgvector:pg17
```

Your connection string is:

```
postgresql://docintel:docintel@localhost:5432/docintel
```

To stop it later, run `docker stop docintel-db`. To start it again, run `docker start docintel-db`. Your data is kept.

### Option C: PostgreSQL already installed on your machine

Install the pgvector extension for your PostgreSQL version (see <https://github.com/pgvector/pgvector#installation>). Then create a database:

```sql
CREATE DATABASE docintel;
```

You don't need to enable the extensions yourself: the setup script in step 5 does it.

Other hosted services that support pgvector (Neon, Supabase and others) work the same way as Render: create a database and use its external connection string.

---

## 4. Create the `.env` settings file

Copy the example file to **`.env`**:

```powershell
copy .env.example .env      # Windows
```

```bash
cp .env.example .env        # macOS / Linux
```

Open `.env` and fill in your own values. The important ones are below. `.env.example` lists every setting, each with a comment.

```ini
# ---------- Required ----------

# Database (from step 3). Render example:
#   postgresql://USER:PASSWORD@dpg-xxxx-a.oregon-postgres.render.com/docintel
# Docker example:
#   postgresql://docintel:docintel@localhost:5432/docintel
DATABASE_URL=

# Main AI model: Gemini, through its OpenAI-compatible endpoint
LLM_API_KEY=your-gemini-api-key
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-3.5-flash-lite

# Embeddings for semantic search (Gemini, 768 dimensions).
# Leave EMBEDDING_API_KEY empty to reuse LLM_API_KEY.
EMBEDDING_API_KEY=
EMBEDDING_MODEL=gemini-embedding-2
EMBEDDING_DIM=768

# ---------- Optional: backup AI model (used when Gemini fails) ----------
FALLBACK_LLM_API_KEY=your-groq-api-key
FALLBACK_LLM_BASE_URL=https://api.groq.com/openai/v1
FALLBACK_LLM_MODEL=openai/gpt-oss-20b

# ---------- OCR ----------
OCR_ENGINE=paddleocr
OCR_DEVICE=cpu
OCR_LANGUAGES=bn,en
OCR_FALLBACK_ENGINE=indra
OCR_BANGLA_ENGINE=indra_easyocr
OCR_BANGLA_MIN_SHARE=0.1

# ---------- Background workers ----------
# How many documents are processed at the same time. Each worker loads its own
# OCR engine (about 1-2 GB of RAM each). Start with 1 or 2 on a laptop.
WORKER_PROCESSES=2

# ---------- Upload limits and rate limits ----------
MAX_UPLOAD_MB=50
MAX_DOCUMENT_PAGES=50
MAX_IMAGE_MEGAPIXELS=60
RATE_LIMIT_ENABLED=true

# ---------- Optional: evaluation judge (only for the evaluation, step 10) ----------
# Use a separate key and a different model than LLM_MODEL.
JUDGE_API_KEY=your-second-gemini-api-key
JUDGE_MODEL=gemini-3-flash-preview
JUDGE_FALLBACK_MODELS=gemini-3.5-flash,fallback:openai/gpt-oss-120b
```

Notes:

- **Never share or commit your `.env` file.** It contains your keys, and it is already listed in `.gitignore`.
- Without the Groq key everything still works. You just have no backup when Gemini is unavailable.
- If your database needs SSL, add `?sslmode=require` to the end of `DATABASE_URL`. Hosted databases usually need it.

---

## 5. Create the database tables

```bash
python database_migrations/migrate.py
```

This creates all the tables, the search indexes, and the `vector` and `pg_trgm` extensions. It is safe to run again: it only applies what is missing. To see what is applied, run:

```bash
python database_migrations/migrate.py --status
```

You should see four files marked `[applied]`: `001_initial_schema`, `002_semantic_search`, `003_conversations` and `004_answer_cache`.

---

## 6. Start the backend

In a terminal with the virtual environment active:

```bash
uvicorn app.apis.main:app --port 8000
```

This one command starts:

- the **REST API** on <http://localhost:8000>;
- the **background workers**, which do the OCR, AI extraction and validation for every uploaded document.

Check that it works:

- <http://localhost:8000/health> should answer with a status.
- <http://localhost:8000/docs> opens **Swagger**, the interactive API documentation. It shows every endpoint, and you can try them from there (see [API documentation (Swagger)](#api-documentation-swagger)).

**Keep this terminal open.**

---

## 7. Start the web interface

Open a **second terminal** and run:

```bash
cd app/UI
npm install
npm run dev
```

`npm install` is only needed the first time. Then open **<http://localhost:3000>** in your browser.

The web page talks to the backend on port 8000 automatically, so you don't need to configure anything.

---

## 8. Try it out

The folder `demo_test_files/` has sample documents. Each one shows something different:

| File | What it shows |
|---|---|
| `1_digital_invoice.pdf` | A clean PDF: text is read directly, no OCR |
| `2_phone_photo_invoice.jpg` | A phone photo: OCR on a tilted, uneven image |
| `3_excel_invoice.xlsx` | A spreadsheet invoice |
| `4_csv_invoice.csv` | A CSV invoice |
| `5_corrupted_file.jpg` | A broken file: it is rejected with a clear reason |
| `bangla_invoice_photo.jpg` | A Bangla invoice: read with the Bangla OCR engine |
| `invoice.png`, `slogan_invoice.jpg` | Other layouts |

1. **Documents page:** drag the files onto the upload area. Each file shows its progress (queued, OCR, extraction, validation, done).
2. **Open a document** to see the extracted fields, the line items, the validation result, and the original file side by side.
3. **Correct a value:** change a wrong or missing field and save. The invoice is validated again, and search and chat use the new value.
4. **Invoices page:** all invoices in one table. Filter them by status (Passed, Needs review, Failed), supplier, customer, amount or date.
5. **Search page:** search the text of all documents by keyword, by meaning (semantic), or both (hybrid).
6. **Chat page:** ask questions in plain language, for example "What is the total of invoice 1047?", then a follow-up like "And the tax?". Each answer lists the documents it used.

> The **first** upload takes longer because the OCR models are downloaded and loaded. Later uploads are much faster.

---

## 9. Optional: the command-line chat

With the backend running, open another terminal:

```bash
python query.py
```

You can type questions, or one of these commands:

| Command | What it does |
|---|---|
| `\error invoice.png` | Why a document needs review |
| `\correction invoice.png` | Correct extracted values |
| `\search website design` | Keyword search |
| `\history` | What the conversation remembers |
| `\new` | Start a new conversation |
| `\help` | List all commands |
| `\exit` | Quit |

---

## 10. Optional: tests and evaluation

Full details are in [app/evaluation/README.md](app/evaluation/README.md).

### Automated tests

```bash
pytest -m "not db and not ocr"   # fastest: no database, no OCR (seconds)
pytest -m "not db"               # adds real OCR
pytest                           # everything, uses the database
```

The tests that use the database only create documents named `evaltest_*`, and delete them afterwards. They never call the paid AI. To include one real Gemini test, set `RUN_LLM_TESTS=1`.

### Accuracy evaluation

The evaluation measures extraction accuracy, chat answer quality, speed and failure rate on a labeled dataset. That dataset is 49 files in `app/evaluation/dataset/files/`, with their correct values in `labels.json`.

> **Before running an evaluation, stop the main backend** (step 6), or start it with `RUN_WORKER=false`. Otherwise its workers would take the evaluation's documents.

**With the evaluation web interface:**

```bash
# terminal 1
python -m app.evaluation.server          # http://localhost:8100

# terminal 2
cd app/evaluation/UI
npm install
npm run dev                              # open http://localhost:3001
```

**Or from the command line:**

```bash
python -m app.evaluation.evaluate --workers 1   # one round
python -m app.evaluation.evaluate --limit 8     # quick check on 8 files
```

Reports are saved in `app/evaluation/reports/`.

---

### Optional: run the backend in Docker

Instead of step 6, you can run the backend in a container. The web interface (step 7) still runs with npm.

```bash
docker build -t docintel-backend .
docker run --rm -p 8000:8080 --env-file .env docintel-backend
```

- The container serves the API on port 8080 inside; `-p 8000:8080` makes it reachable at <http://localhost:8000>, so the web interface works unchanged.
- If your database runs in Docker on the same machine, replace `localhost` in `DATABASE_URL` with `host.docker.internal`.
- To create the tables from inside the container: `docker run --rm --env-file .env docintel-backend python database_migrations/migrate.py`.
- The image is large (about 5 GB) because of the OCR engines, and the first build takes a while.

---

## 11. Troubleshooting

| Problem | Fix |
|---|---|
| `DATABASE_URL is not set in .env` | The `.env` file is missing or isn't in the project folder. See step 4. |
| `type "vector" does not exist` or `extension "vector" is not available` | Your PostgreSQL doesn't have pgvector installed. Use the Docker image from step 3, or install pgvector. |
| `LLM_API_KEY environment variable is not configured` | Add your Gemini key to `.env` and restart the backend. |
| `ModuleNotFoundError: No module named 'app'` | Run the commands **from the project folder**, not from inside `app/`. |
| `npm` error: `ENOENT ... package.json` | You are in the wrong folder. Run `cd app/UI` from the project folder first. If you are already inside `app/UI`, use `cd ../evaluation/UI` for the evaluation UI. |
| The web page loads but shows no data, or network errors | The backend isn't running on port 8000. Start it (step 6). |
| A document stays in "processing" for a long time | The first OCR run downloads models, so give it a few minutes. Check the backend terminal for errors. |
| The computer runs out of memory | Lower `WORKER_PROCESSES` in `.env` (for example to `1`) and restart the backend. |
| Errors mentioning `429` or "rate limit" | Your Gemini free-tier quota is used up. Wait a minute, or add the Groq backup key (step 4). |
| The evaluation refuses to start | The main backend's worker is running. Stop it, or start it with `RUN_WORKER=false`. |
| A port is already in use | Start the backend on another port (`--port 8001`), then start the UI with `API_URL=http://localhost:8001`. |

---

## 12. How it works (the pipeline)

### The big picture

![System architecture](diagram/architecture.png)

```
 Upload ──► Checks ──► Queue ──► Read the file ──► AI extraction ──► Validation ──► Save ──► Index ──► Search and chat
            (type,     (Postgres  (PDF text / OCR /  (Gemini; Groq     (sums, missing  (Postgres) (embeddings  (keyword + semantic,
             size,      job        Excel / CSV)       as backup)        fields,                  + full-text) answers with sources)
             duplicate) queue)                                          duplicates)
```

The web page and `query.py` talk to the **FastAPI backend** (port 8000). The backend never does the heavy work itself: it saves the file, puts a job in a queue, and answers immediately. **Background workers** pick up the jobs and run the processing pipeline. Everything is stored in **PostgreSQL** (with pgvector).

### The document processing pipeline

![Processing pipeline](diagram/processing_pipeline.png)

What happens to one uploaded file, step by step:

1. **Upload checks** (in the API, before anything is queued):
   - the file type is supported (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV, and some Office/HTML files);
   - the content really is that type (checked from the file's first bytes, not just its name);
   - size, page and pixel limits (`MAX_UPLOAD_MB`, `MAX_DOCUMENT_PAGES`, `MAX_IMAGE_MEGAPIXELS`);
   - an exact re-upload (same SHA-256 fingerprint) is recorded as a **duplicate** and not processed again.
2. **Queue:** the file is saved in `uploads/`, and a job is added to the `processing_jobs` table. The API replies **202 Accepted** right away.
3. **A worker claims the job.** Each worker is a separate process with its own OCR engine (`WORKER_PROCESSES`). Jobs are claimed with `FOR UPDATE SKIP LOCKED`, so two workers never take the same job. While working, the worker sends a heartbeat.
4. **Stage 1, ingestion (reading the file):**
   - **digital PDF pages** are read directly from their text layer (PyMuPDF);
   - **scanned pages and images** are cleaned up first (resized, denoised, contrast fixed), then read with OCR:
     - **PaddleOCR** is the main engine;
     - pages in **Bangla script** are detected and sent to the **Indra + EasyOCR** hybrid;
     - if an engine crashes or finds no text, **Indra OCR** tries as a fallback;
   - **Excel and CSV** are parsed with pandas, keeping every sheet.
5. **Stage 2, AI extraction:**
   - **Gemini** (`gemini-3.5-flash-lite`) reads the text and returns the invoice fields as JSON;
   - if Gemini fails, **Groq** (`openai/gpt-oss-20b`) answers instead;
   - code then checks the answer: any value that can't be found in the document is **dropped, never invented**, and missing values are never calculated.
6. **Stage 3, validation** (plain code, no AI):
   - required fields that are missing;
   - line items that don't add up to the subtotal;
   - subtotal plus tax that doesn't equal the total;
   - numbers or dates that can't be read;
   - duplicate invoices (same supplier and invoice number in another file).

   The result is **Passed**, **Needs review** (warnings) or **Failed** (a real error), with a readable reason for each problem.
7. **Stage 4, storage:** the pages, the invoice, the line items and the validation issues are saved in PostgreSQL. Each stage's timing goes into the processing history (the **History** tab).
8. **Stage 5, indexing:** the document is split into passages: an **invoice summary** plus the **page text**. Each passage gets a Gemini **embedding** (768 numbers, stored with pgvector) and a **full-text** index. Now it can be searched and asked about.

**When something goes wrong:**
- **AI errors** (timeouts, rate limits) are retried with a growing delay, up to `JOB_MAX_ATTEMPTS` (3) times.
- **Unreadable files** fail at once with a clear reason, because retrying wouldn't help.
- If a **worker crashes**, its heartbeat stops and the job goes back into the queue. A supervisor restarts the worker.
- **Failed documents can be reprocessed**, one at a time (`POST /documents/{id}/reprocess`) or all together (`POST /jobs/reprocess-failed`).

**When you correct a value:** the invoice is **validated again**, the change is saved in the **correction history** (old value, new value, who and when), and the document is **indexed again** with new embeddings. That's why saving takes a moment, and why search and chat use the corrected value immediately.

### The chat pipeline

![Chat flow](diagram/chat_rag_flow.png)

What happens when you ask a question:

1. **Memory:** the conversation's recent messages, plus a summary of older ones, are loaded.
2. **Understanding the question:** a follow-up like "and the tax?" is rewritten into a full question, like "What is the tax of invoice 1047?". The first question of a conversation is used as is.
3. **Answer cache:**
   - if the same question was answered before, the saved answer is returned instantly;
   - a **similar** question is also accepted, but only if it mentions the same numbers and invoices, and an AI check confirms it means the same thing;
   - a cached answer is never used if a document was processed or corrected after it was saved.
4. **Search:** if the question names an invoice or file, only that document is searched. Otherwise **hybrid search** runs keyword and semantic search and merges the two rankings.
5. **Answer:** the AI answers **only from the passages it found**, using the corrected values and the current validation status. It lists its sources, and says "not found" instead of guessing.
6. **Saving:** the question, the answer and the sources are saved in the conversation, and the answer is added to the cache.

### The evaluation pipeline

![Evaluation system](diagram/evaluation_system.png)

The evaluation (step 10) runs the **real pipeline** above on a labeled dataset, in isolation: its own API process and workers, with test documents named `evaltest_*` that are deleted afterwards. It then compares the results with the correct values and reports accuracy, chat answer quality, speed and failure rate.

More detail, including the database tables, is in [ARCHITECTURE.md](ARCHITECTURE.md).

### Main API endpoints

| Endpoint | What it does |
|---|---|
| `POST /documents` | Upload one or more files |
| `GET /documents`, `GET /documents/{id}` | List documents, or get one |
| `GET /documents/{id}/status` | Processing progress |
| `GET /documents/{id}/result` | Extracted data and validation |
| `POST /documents/{id}/reprocess` | Process a document again |
| `POST /jobs/reprocess-failed` | Retry all failed documents |
| `GET /invoices`, `PATCH /invoices/{id}` | List invoices with filters; correct values |
| `GET /invoices/{id}/corrections` | History of corrections |
| `GET /search` | Keyword, semantic or hybrid search |
| `POST /ask` | Ask a question (chat) |
| `GET /conversations` | Saved conversations |

### API documentation (Swagger)

The backend has built-in, interactive API documentation, generated by FastAPI. It's always up to date with the code, and you don't need to install anything. While the backend is running (step 6), open:

| Page | Address | What it is |
|---|---|---|
| **Swagger UI** | <http://localhost:8000/docs> | Every endpoint, its parameters and its response format. You can call the API from the browser. |
| **ReDoc** | <http://localhost:8000/redoc> | The same documentation as a clean, read-only page |
| **OpenAPI file** | <http://localhost:8000/openapi.json> | The machine-readable description. You can import it into Postman or Insomnia, or use it to generate a client. |

**How to try an endpoint in Swagger:**

1. Open <http://localhost:8000/docs>.
2. Click an endpoint, for example **`POST /documents`**, then click **Try it out**.
3. Fill in the fields. For an upload, click **Choose File** and pick a file from `demo_test_files/`.
4. Click **Execute**. Below it you'll see the response, its status code, and the matching `curl` command.
5. Copy the `document_id` from the response. Then try **`GET /documents/{document_id}/status`** to follow the processing, and **`GET /documents/{document_id}/result`** to see the extracted invoice.

Good endpoints to try next:
- **`POST /ask`** to ask a question about your invoices;
- **`GET /search`** to search all documents;
- **`PATCH /invoices/{invoice_id}`** to correct a value.

Notes:

- Swagger calls the **real** API. Uploads, corrections and deletions really change your data.
- The rate limits apply here too. If you click too quickly you'll get `429 Too Many Requests`; wait a minute.
- The evaluation backend has its own Swagger page at <http://localhost:8100/docs> while it's running.
- In Docker (step 6, optional), Swagger is at the same address: <http://localhost:8000/docs>.

---

## 13. Codebase guide

This section tells you **which file does what**. Every path is relative to the project folder, and you can click it to open the file.

### Quick finder: "where is ...?"

| I want to find ... | File |
|---|---|
| Where the API starts (FastAPI app, middleware, `/health`) | [app/apis/main.py](app/apis/main.py) |
| The API endpoints (routes) | [app/apis/routers/](app/apis/routers/): [documents.py](app/apis/routers/documents.py), [invoices.py](app/apis/routers/invoices.py), [search.py](app/apis/routers/search.py), [jobs.py](app/apis/routers/jobs.py), [conversations.py](app/apis/routers/conversations.py) |
| Upload safety checks (real file type, page and pixel limits) | [app/security.py](app/security.py) |
| The background worker that processes uploaded documents | [app/apis/worker.py](app/apis/worker.py) |
| The job queue (claim, retry, heartbeat, stuck jobs) | [app/apis/services/jobs.py](app/apis/services/jobs.py) |
| The pipeline for one document (ingestion, extraction, validation, storage, indexing) | [app/reporting/report.py](app/reporting/report.py) (`process_document`) |
| Choosing the right loader for a file type | [app/ingestion/processor.py](app/ingestion/processor.py) |
| **Image processing** (resize, denoise, contrast, before OCR) | [app/ingestion/loaders/preprocessing/image_preprocessor.py](app/ingestion/loaders/preprocessing/image_preprocessor.py) |
| **OCR** (PaddleOCR, Indra fallback, Bangla detection and routing) | [app/ingestion/loaders/ocr/ocr.py](app/ingestion/loaders/ocr/ocr.py) |
| Turning OCR boxes into lines, layout text and tables | [app/ingestion/normalizer.py](app/ingestion/normalizer.py) |
| Reading PDFs (text layer, or OCR for scanned pages) | [app/ingestion/loaders/pdf.py](app/ingestion/loaders/pdf.py) |
| Reading Excel and CSV | [app/ingestion/loaders/excel.py](app/ingestion/loaders/excel.py), [app/ingestion/loaders/csv.py](app/ingestion/loaders/csv.py) |
| **The AI prompt** for extraction | [app/extraction/prompts.py](app/extraction/prompts.py) |
| **The raw JSON from the AI**, and how it's cleaned (invented values dropped) | [app/extraction/extractor.py](app/extraction/extractor.py) (`extract_invoice`, `normalize_llm_extraction`) |
| The structured JSON format of an invoice (fields, line items, evidence) | [app/extraction/schemas.py](app/extraction/schemas.py) |
| A readable JSON report per document, written to disk (CLI) | [app/reporting/report.py](app/reporting/report.py), which writes `processed_data/reports/` |
| The full raw debug JSON (OCR elements, pages, extraction, validation) | [app/reporting/raw_data.py](app/reporting/raw_data.py) |
| **Validation rules** (missing fields, sums, dates, Passed / Needs review / Failed) | [app/validation/validator.py](app/validation/validator.py) |
| Comparing two documents (PDF vs PDF, PDF vs Excel) | [app/validation/cross_validator.py](app/validation/cross_validator.py) |
| Saving to the database, and duplicate detection | [app/db/repository.py](app/db/repository.py) |
| **Manual corrections** (save, re-validate, re-index) | [app/apis/services/corrections.py](app/apis/services/corrections.py) |
| Gemini, and the switch to Groq when Gemini fails | [app/services/llm.py](app/services/llm.py) |
| **Embeddings** (Gemini, 768 dimensions) | [app/services/retrieval/embedding.py](app/services/retrieval/embedding.py) |
| Splitting documents into searchable passages | [app/ingestion/chunking/chunker.py](app/ingestion/chunking/chunker.py) |
| Building the search index for a document | [app/services/retrieval/indexing.py](app/services/retrieval/indexing.py) |
| **Search** (keyword, semantic, hybrid) | [app/services/retrieval/search_service.py](app/services/retrieval/search_service.py) |
| **Chat**: understanding the question, follow-ups, finding the documents | [app/services/conversation/chat.py](app/services/conversation/chat.py) |
| **Conversation memory** (recent messages and summary) | [app/services/conversation/memory.py](app/services/conversation/memory.py) |
| **Answer cache** (instant answers to repeated or similar questions) | [app/services/conversation/answer_cache.py](app/services/conversation/answer_cache.py) |
| Writing the answer from the passages, with citations | [app/services/retrieval/answer.py](app/services/retrieval/answer.py) |
| Rate limits (429 Too Many Requests) | [app/apis/rate_limit.py](app/apis/rate_limit.py) |
| Database tables | [database_migrations/](database_migrations/) |

### Backend: `app/`

#### API: [app/apis/](app/apis/)

| File | Responsible for |
|---|---|
| [main.py](app/apis/main.py) | Creates the FastAPI app. Adds security headers, rate limits and CORS, registers all routers, starts the background workers when the API starts (`RUN_WORKER`), and has `GET /health`. |
| [deps.py](app/apis/deps.py) | Shared API settings (upload folder, size limit, retries, CORS) and the PostgreSQL connection pool |
| [schemas.py](app/apis/schemas.py) | The request bodies the API accepts: corrections, search filters, chat questions |
| [rate_limit.py](app/apis/rate_limit.py) | Per-client limits per minute for chat, uploads, search and writes. Over the limit, it answers `429` with `Retry-After`. |
| [worker.py](app/apis/worker.py) | The background worker. It takes jobs from the queue and runs the pipeline for each document. With `WORKER_PROCESSES` > 1 it runs several processes and restarts any that crash. |
| [routers/documents.py](app/apis/routers/documents.py) | `POST /documents` (upload), list, details, `/status`, `/result`, `/text`, `/file` (the original), `DELETE`, `/reprocess` |
| [routers/invoices.py](app/apis/routers/invoices.py) | `GET /invoices` with filters, one invoice, `PATCH` (correct values), `/corrections` (history) |
| [routers/search.py](app/apis/routers/search.py) | `GET /search` (keyword, semantic, hybrid) and `POST /ask` (chat) |
| [routers/jobs.py](app/apis/routers/jobs.py) | Background jobs: list, details, `POST /jobs/reprocess-failed` |
| [routers/conversations.py](app/apis/routers/conversations.py) | Saved chat conversations: list, history, delete |
| [services/jobs.py](app/apis/services/jobs.py) | The job queue in PostgreSQL: add a job, claim the next one (`FOR UPDATE SKIP LOCKED`), heartbeat, retry with delay, recover stuck jobs |
| [services/results.py](app/apis/services/results.py) | Reads documents, invoices, page text and processing history from the database for the API |
| [services/corrections.py](app/apis/services/corrections.py) | Applies corrections and confirmations in one transaction, logs each change (old value, new value, who, why), re-validates, and re-indexes the document |

#### Security: [app/security.py](app/security.py)

Checks every upload before it's processed:
- the file really is what its extension says (its first bytes are checked);
- text files aren't binary;
- PDFs don't have too many pages, and images don't have too many pixels.

It also removes server paths from error messages shown to users.

#### Reading files (ingestion): [app/ingestion/](app/ingestion/)

| File | Responsible for |
|---|---|
| [processor.py](app/ingestion/processor.py) | Picks the loader from the file extension (`LOADERS` table) and runs it. Heavy libraries are loaded only when a file type needs them. |
| [normalizer.py](app/ingestion/normalizer.py) | Turns the raw output of any loader into one common format. It groups OCR boxes into rows, rebuilds the page layout as text, and reconstructs tables. |
| [loaders/pdf.py](app/ingestion/loaders/pdf.py) | PDFs: pages with a text layer are read directly (PyMuPDF); scanned pages are rendered as images and sent to OCR |
| [loaders/image.py](app/ingestion/loaders/image.py) | PNG, JPG, BMP and WEBP images, and the shared "OCR one page" helper |
| [loaders/tiff.py](app/ingestion/loaders/tiff.py) | Multi-page TIFF files: every page goes through OCR |
| [loaders/excel.py](app/ingestion/loaders/excel.py) | Excel files (`.xlsx` with openpyxl, `.xls` with xlrd), every sheet |
| [loaders/csv.py](app/ingestion/loaders/csv.py) | CSV files (different delimiters and encodings) |
| [loaders/html.py](app/ingestion/loaders/html.py), [loaders/office.py](app/ingestion/loaders/office.py), [loaders/text.py](app/ingestion/loaders/text.py) | HTML, Word and PowerPoint, and plain text |
| [loaders/preprocessing/image_preprocessor.py](app/ingestion/loaders/preprocessing/image_preprocessor.py) | **Image processing before OCR.** It upscales small images, shrinks huge ones, and removes noise or fixes low contrast only when the image needs it, so clean images aren't damaged. |
| [loaders/ocr/ocr.py](app/ingestion/loaders/ocr/ocr.py) | **The OCR engine.** PaddleOCR is the main engine. It measures how much of a page is Bangla script and sends Bangla pages to the Indra + EasyOCR hybrid. If an engine fails or finds no text, it falls back to Indra. It also fixes Bangla digits. |
| [chunking/chunker.py](app/ingestion/chunking/chunker.py) | Splits a processed document into passages for search: one **invoice summary** per invoice, plus the **page text** in pieces of about 1,500 characters |

#### AI extraction: [app/extraction/](app/extraction/)

| File | Responsible for |
|---|---|
| [prompts.py](app/extraction/prompts.py) | Builds the prompt: the instructions for the AI, plus the document's text and tables |
| [extractor.py](app/extraction/extractor.py) | Sends the prompt to the AI in JSON mode, then **cleans the raw JSON**: it unwraps values, checks the evidence, drops values that aren't in the document, and marks fields as missing or uncertain. It retries when the JSON is invalid. |
| [schemas.py](app/extraction/schemas.py) | The final invoice structure (Pydantic): the 9 fields, line items, the evidence for each field, and number parsing (`1.234,56`, `1,234.56`, ...) |

#### Validation: [app/validation/](app/validation/)

| File | Responsible for |
|---|---|
| [validator.py](app/validation/validator.py) | **All validation rules.** Checks for missing required fields, unreadable dates (`validate_date`), invalid or negative amounts, line items that don't add up to the subtotal, and subtotal plus tax that doesn't equal the total. Each problem gets a code, a severity (error or warning) and a message. It also decides **Passed / Needs review / Failed**. |
| [cross_validator.py](app/validation/cross_validator.py) | Compares two extracted documents field by field, for example a PDF against an Excel export of the same invoice. Available as a function (`compare_documents`); it isn't part of the upload pipeline. |

Duplicate invoices (same supplier and invoice number in another file) are found in [app/db/repository.py](app/db/repository.py) (`find_duplicate_invoice`).

#### Pipeline and reports: [app/reporting/](app/reporting/)

| File | Responsible for |
|---|---|
| [report.py](app/reporting/report.py) | **`process_document` runs the whole pipeline for one document**: ingestion, extraction, validation, storage, then indexing. The worker calls it for every job. It also has a command-line mode that writes one readable JSON report per file to `processed_data/reports/`. |
| [raw_data.py](app/reporting/raw_data.py) | Debug output: the complete raw JSON of a document (OCR elements, pages, loader data, extraction and validation) |

#### Database access: [app/db/repository.py](app/db/repository.py)

Every database write for a processed document goes through this file: the document row, pages, the invoice, line items, validation issues, processing events, and duplicate detection (same file hash or same invoice). One document is saved in one transaction, so a failure never leaves half a document.

#### AI, search and chat: [app/services/](app/services/)

| File | Responsible for |
|---|---|
| [llm.py](app/services/llm.py) | **One gateway for every AI call.** It tries Gemini first. If Gemini fails, it switches to Groq and skips Gemini for 60 seconds. It records which model answered. |
| [retrieval/embedding.py](app/services/retrieval/embedding.py) | Gemini embeddings (`gemini-embedding-2`, 768 dimensions). There is deliberately no fallback model, because vectors from different models can't be compared. |
| [retrieval/indexing.py](app/services/retrieval/indexing.py) | Builds the search index for a document: database rows, then passages, then embeddings, saved into `document_chunks`. Used after processing and after corrections. |
| [retrieval/search_service.py](app/services/retrieval/search_service.py) | Keyword search (PostgreSQL full-text), semantic search (pgvector), and hybrid search (both, merged with reciprocal rank fusion), with filters. Every result carries its source. |
| [retrieval/ranking_service.py](app/services/retrieval/ranking_service.py) | Optional re-ranking with FlashRank, used only if that package is installed |
| [retrieval/answer.py](app/services/retrieval/answer.py) | Writes the answer **only from the retrieved passages**, with `[1]`, `[2]` citations |
| [conversation/chat.py](app/services/conversation/chat.py) | **The chat flow** behind `POST /ask`. It rewrites a follow-up into a full question (`understand`), works out which documents are meant, checks the cache, searches, answers and saves. |
| [conversation/memory.py](app/services/conversation/memory.py) | **Conversation memory.** It keeps the recent messages word for word, folds older ones into a short summary, and remembers up to 3 documents being discussed, so follow-up questions work without naming the invoice again. |
| [conversation/answer_cache.py](app/services/conversation/answer_cache.py) | **The answer cache.** An exact repeat is answered instantly. A similar question (embedding similarity) is accepted only if it has the same numbers and invoice IDs and an AI check agrees. A cached answer is never used after a document has changed. |

#### Other backend files

| File | Responsible for |
|---|---|
| [query.py](query.py) | The command-line chat client. It talks to the API (`/ask`, `\error`, `\correction`, `\search`). |
| [database_migrations/migrate.py](database_migrations/migrate.py) | Applies the SQL files below, in order, and records which ones have been applied |
| [database_migrations/001_initial_schema.sql](database_migrations/001_initial_schema.sql) | Documents, pages, invoices, line items, validation issues, corrections, the job queue, processing events |
| [database_migrations/002_semantic_search.sql](database_migrations/002_semantic_search.sql) | pgvector and the `document_chunks` search table (768-dimension vectors, HNSW index) |
| [database_migrations/003_conversations.sql](database_migrations/003_conversations.sql) | Chat conversations and messages |
| [database_migrations/004_answer_cache.sql](database_migrations/004_answer_cache.sql) | The answer cache |

### Frontend (main web interface): [app/UI/](app/UI/)

React + TypeScript, built with Vite and styled with Tailwind. It runs on port 3000 and sends `/api/*` to the backend ([app/UI/vite.config.ts](app/UI/vite.config.ts)).

| File | Responsible for |
|---|---|
| [src/main.tsx](app/UI/src/main.tsx) | Starts the app and defines the pages (routes) |
| [src/api/client.ts](app/UI/src/api/client.ts) | **All calls to the backend** (fetch wrapper), with readable error messages |
| [src/api/hooks.ts](app/UI/src/api/hooks.ts) | React Query hooks: caching, live refresh while documents are processing, and refreshing data after uploads and corrections |
| [src/api/types.ts](app/UI/src/api/types.ts) | TypeScript types of the API responses |
| [src/pages/DocumentsPage.tsx](app/UI/src/pages/DocumentsPage.tsx) | **Documents page:** upload area, the list of documents and their live processing status |
| [src/pages/DocumentDetailPage.tsx](app/UI/src/pages/DocumentDetailPage.tsx) | **One document:** processing progress, tabs for the result, text, validation and history, and the original file |
| [src/pages/InvoicesPage.tsx](app/UI/src/pages/InvoicesPage.tsx) | **Invoices page:** table of all invoices, with filters (status, supplier, customer, amount, date) |
| [src/pages/SearchPage.tsx](app/UI/src/pages/SearchPage.tsx) | **Search page:** hybrid, semantic or keyword search, with filters and sources |
| [src/pages/ChatPage.tsx](app/UI/src/pages/ChatPage.tsx) | **Chat page:** questions and answers, citations, sources, conversation history, and the `\error` command |
| [src/components/UploadArea.tsx](app/UI/src/components/UploadArea.tsx) | Drag-and-drop upload of several files |
| [src/components/ResultView.tsx](app/UI/src/components/ResultView.tsx) | Shows the extracted fields and line items, with the **correction editor** and "confirm as correct" |
| [src/components/FilePreview.tsx](app/UI/src/components/FilePreview.tsx) | Shows the original file (images and PDFs inline) |
| [src/components/DocumentSources.tsx](app/UI/src/components/DocumentSources.tsx), [SourceCard.tsx](app/UI/src/components/SourceCard.tsx) | The sources of a chat answer or search result, one card per document |
| [src/components/Markdown.tsx](app/UI/src/components/Markdown.tsx) | Formats the AI's answers (lists, bold, `[1]` citation chips) |
| [src/components/Highlight.tsx](app/UI/src/components/Highlight.tsx) | Highlights the searched words in results |
| [src/components/DeleteDocumentButton.tsx](app/UI/src/components/DeleteDocumentButton.tsx) | Deletes a document, after confirmation |
| [src/components/Layout.tsx](app/UI/src/components/Layout.tsx), [ui.tsx](app/UI/src/components/ui.tsx) | Page frame and navigation; small shared pieces (buttons, cards, status badges) |
| [src/lib/format.ts](app/UI/src/lib/format.ts) | Formatting of dates, money and file sizes, and the field names shown on screen |

### Evaluation backend: [app/evaluation/](app/evaluation/)

| File | Responsible for |
|---|---|
| [server.py](app/evaluation/server.py) | **The evaluation backend** (port 8100) for the evaluation UI. It checks inputs, starts and cancels a run, and reports live progress. |
| [evaluate.py](app/evaluation/evaluate.py) | **Runs an evaluation.** It starts the real API and workers in a separate process, uploads the dataset, waits for processing, asks the chat questions, computes all metrics and writes the reports. It can also run from the command line. |
| [inputs.py](app/evaluation/inputs.py) | Reads and checks the optional inputs: the golden dataset (`labels.json`) and the questions (`questions.json`) |
| [api.py](app/evaluation/api.py) | Read-only API for saved results (`/evaluation/runs`). It's also included in the main backend. |
| [common.py](app/evaluation/common.py) | Marks test documents (`evaltest_*`) and removes them afterwards, so real data is never touched |
| [metrics/comparison.py](app/evaluation/metrics/comparison.py) | Compares extracted values with the correct values: text, numbers within 0.01, dates in any format, and matching line items |
| [metrics/precision/extraction.py](app/evaluation/metrics/precision/extraction.py) | Extraction **precision**: of the values extracted, how many are right |
| [metrics/recall/extraction.py](app/evaluation/metrics/recall/extraction.py) | Extraction **recall** (of the values printed, how many were found) and **F1** |
| [metrics/faithfulness/extraction.py](app/evaluation/metrics/faithfulness/extraction.py) | **Hallucination rate**: values filled in that aren't on the document |
| [metrics/precision/context.py](app/evaluation/metrics/precision/context.py) | **Context precision**: did search return relevant passages, ranked first |
| [metrics/recall/context.py](app/evaluation/metrics/recall/context.py) | **Context recall**: did search return the facts needed for the answer |
| [metrics/faithfulness/judge.py](app/evaluation/metrics/faithfulness/judge.py) | **Answer faithfulness**: an AI judge checks every claim against the passages. Its quotes are verified by code. |
| [metrics/correctness/answer.py](app/evaluation/metrics/correctness/answer.py) | **Answer correctness** and **refusal accuracy**: does the answer contain the right facts, or correctly say "not found" |
| [dataset/generate.py](app/evaluation/dataset/generate.py) | Builds the labeled dataset (49 files in [dataset/files/](app/evaluation/dataset/files/)) and [dataset/labels.json](app/evaluation/dataset/labels.json) |
| [dataset/questions.py](app/evaluation/dataset/questions.py) | Builds the chat questions in [dataset/questions.json](app/evaluation/dataset/questions.json) |
| [ocr_benchmark.py](app/evaluation/ocr_benchmark.py), [bangla_ocr_test.py](app/evaluation/bangla_ocr_test.py) | Stand-alone OCR experiments: PaddleOCR vs Indra, and reading Bangla invoices |
| [reports/](app/evaluation/reports/) | The results: `evaluation_report.md`, `documents.csv`, `results.json`, and every run in `reports/runs/` |

### Evaluation frontend: [app/evaluation/UI/](app/evaluation/UI/)

React + TypeScript (Vite) on port 3001. It sends `/api/*` to the evaluation backend on port 8100 ([app/evaluation/UI/vite.config.ts](app/evaluation/UI/vite.config.ts)).

| File | Responsible for |
|---|---|
| [src/main.tsx](app/evaluation/UI/src/main.tsx) | Starts the app and defines the pages |
| [src/api.ts](app/evaluation/UI/src/api.ts) | Calls to the evaluation backend, and the types of `results.json` |
| [src/pages/Layout.tsx](app/evaluation/UI/src/pages/Layout.tsx) | Page frame, the list of runs, and opening the newest run |
| [src/pages/NewEvaluationPage.tsx](app/evaluation/UI/src/pages/NewEvaluationPage.tsx) | **New evaluation:** choose files and the optional golden dataset and questions, see which metrics they enable, and start the run |
| [src/pages/JobPage.tsx](app/evaluation/UI/src/pages/JobPage.tsx) | **Live progress** of a running evaluation |
| [src/pages/RunPage.tsx](app/evaluation/UI/src/pages/RunPage.tsx) | One finished run, with its tabs |
| [src/pages/OverviewTab.tsx](app/evaluation/UI/src/pages/OverviewTab.tsx) | Headline numbers, the change since the previous run, and what needs attention |
| [src/pages/ExtractionTab.tsx](app/evaluation/UI/src/pages/ExtractionTab.tsx) | Precision, recall and F1 per field and per format; line items; validation status |
| [src/pages/DocumentsTab.tsx](app/evaluation/UI/src/pages/DocumentsTab.tsx) | One row per file: outcome, status and time |
| [src/pages/ChatTab.tsx](app/evaluation/UI/src/pages/ChatTab.tsx) | Chat metrics per question type, and each question's answer, passages and judge verdict |
| [src/pages/PerformanceTab.tsx](app/evaluation/UI/src/pages/PerformanceTab.tsx) | Time per stage, throughput per number of workers, and agreement between rounds |
| [src/components/viz.tsx](app/evaluation/UI/src/components/viz.tsx), [ui.tsx](app/evaluation/UI/src/components/ui.tsx) | Charts (stat tiles, bars, meters) and shared pieces |
| [src/lib/format.ts](app/evaluation/UI/src/lib/format.ts) | Formatting of percentages and seconds, and field and stage names |

### Automated tests: [app/evaluation/tests/](app/evaluation/tests/)

| File | Tests |
|---|---|
| [test_ingestion.py](app/evaluation/tests/test_ingestion.py) | File type detection, loaders, broken and unsupported files |
| [test_ocr.py](app/evaluation/tests/test_ocr.py) | Real OCR on clean, scanned and photographed images, PDFs and TIFFs |
| [test_spreadsheets.py](app/evaluation/tests/test_spreadsheets.py) | CSV and Excel parsing |
| [test_extraction.py](app/evaluation/tests/test_extraction.py) | Cleaning of the AI's JSON (invented values dropped, number parsing, retries) |
| [test_validation.py](app/evaluation/tests/test_validation.py) | Every validation rule, and the Passed / Needs review / Failed decision |
| [test_api.py](app/evaluation/tests/test_api.py) | Every API endpoint |
| [test_failures.py](app/evaluation/tests/test_failures.py) | AI outages, retries, worker crashes, stuck jobs, reprocessing |
| [test_llm_fallback.py](app/evaluation/tests/test_llm_fallback.py) | The switch from Gemini to Groq |
| [test_security.py](app/evaluation/tests/test_security.py) | Upload safety checks |
| [test_precision.py](app/evaluation/tests/test_precision.py), [test_recall.py](app/evaluation/tests/test_recall.py), [test_faithfulness.py](app/evaluation/tests/test_faithfulness.py), [test_correctness.py](app/evaluation/tests/test_correctness.py), [test_metrics.py](app/evaluation/tests/test_metrics.py) | The evaluation's own metrics |
| [test_worker_parent_watch.py](app/evaluation/tests/test_worker_parent_watch.py) | Worker processes stop when the API stops |
| [conftest.py](app/evaluation/tests/conftest.py) | Shared test setup: a test database client, and cleanup of `evaltest_*` documents |

### Ports at a glance

| Port | What |
|---|---|
| 8000 | Backend API (and its workers) |
| 3000 | Main web interface |
| 8100 | Evaluation backend (optional) |
| 3001 | Evaluation web interface (optional) |
| 5432 | PostgreSQL (only for a local or Docker database) |

---

## 14. Codebase architecture

### Folder layout

```
AI_Powered_Document_Intelligence_System/
├── app/
│   ├── apis/                     # BACKEND API (FastAPI, port 8000)
│   │   ├── main.py               #   app, middleware, starts the workers
│   │   ├── worker.py             #   background worker processes
│   │   ├── deps.py · schemas.py · rate_limit.py
│   │   ├── routers/              #   endpoints: documents, invoices, search, jobs, conversations
│   │   └── services/             #   job queue, read models, corrections
│   ├── security.py               # upload safety checks
│   ├── ingestion/                # READING FILES
│   │   ├── processor.py          #   picks the loader
│   │   ├── normalizer.py         #   common format, layout, tables
│   │   ├── loaders/              #   pdf, image, tiff, excel, csv, html, office, text
│   │   │   ├── preprocessing/    #     image clean-up before OCR
│   │   │   └── ocr/              #     OCR engines and Bangla routing
│   │   └── chunking/             #   passages for search
│   ├── extraction/               # AI EXTRACTION: prompt, raw JSON cleanup, invoice schema
│   ├── validation/               # VALIDATION RULES
│   ├── reporting/                # per-document pipeline (process_document) and JSON reports
│   ├── db/                       # database writes (repository.py)
│   ├── services/
│   │   ├── llm.py                #   Gemini, with Groq as the fallback
│   │   ├── retrieval/            #   embeddings, indexing, search, answers
│   │   └── conversation/         #   chat, memory, answer cache
│   ├── UI/                       # FRONTEND (React, port 3000)
│   │   └── src/  api/ · pages/ · components/ · lib/
│   └── evaluation/               # EVALUATION
│       ├── server.py · evaluate.py · inputs.py · api.py
│       ├── metrics/              #   precision, recall, faithfulness, correctness
│       ├── dataset/              #   49 labeled files, labels.json, questions.json
│       ├── tests/                #   pytest suite
│       ├── reports/              #   results of every run
│       └── UI/                   #   EVALUATION FRONTEND (React, port 3001)
├── database_migrations/          # SQL schema + migrate.py
├── diagram/                      # architecture diagrams (.mmd + .png)
├── demo_test_files/              # sample documents
├── demo_video/                   # demo videos
├── query.py                      # command-line chat client
├── requirements.txt · Dockerfile · .env.example
└── README.md · ARCHITECTURE.md
```

### How the code fits together

Each arrow means "calls" or "uses".

```mermaid
flowchart TD
    subgraph FE["Frontend · app/UI (port 3000)"]
        Pages["pages/*.tsx"] --> Hooks["api/hooks.ts"] --> Client["api/client.ts"]
    end
    CLI["query.py"]

    subgraph API["Backend API · app/apis (port 8000)"]
        Main["main.py<br/>middleware · rate_limit.py"]
        Routers["routers/<br/>documents · invoices · search · jobs · conversations"]
        Sec["app/security.py"]
        Jobs["services/jobs.py<br/>job queue"]
        Corr["services/corrections.py"]
        Results["services/results.py"]
        Worker["worker.py<br/>background workers"]
    end

    subgraph PIPE["Document pipeline · app/reporting/report.py → process_document"]
        Proc["ingestion/processor.py"] --> Loaders["ingestion/loaders/*<br/>pdf · image · tiff · excel · csv"]
        Loaders --> Pre["preprocessing/image_preprocessor.py"] --> OCR["ocr/ocr.py<br/>PaddleOCR · Indra · Bangla"]
        Loaders --> Norm["ingestion/normalizer.py"]
        Ext["extraction/extractor.py<br/>prompts.py · schemas.py"]
        Val["validation/validator.py"]
        Repo["db/repository.py"]
        Idx["services/retrieval/indexing.py<br/>chunker.py · embedding.py"]
    end

    subgraph CHAT["Search and chat · app/services"]
        Chat["conversation/chat.py"] --> Mem["conversation/memory.py"]
        Chat --> Cache["conversation/answer_cache.py"]
        Chat --> Search["retrieval/search_service.py"]
        Chat --> Ans["retrieval/answer.py"]
    end

    LLM["services/llm.py<br/>Gemini → Groq fallback"]
    DB[("PostgreSQL + pgvector<br/>database_migrations/")]

    Client -->|"/api/*"| Main
    CLI --> Main
    Main --> Routers
    Routers --> Sec
    Routers -->|upload| Jobs
    Routers -->|PATCH /invoices| Corr
    Routers -->|GET| Results
    Routers -->|"POST /ask"| Chat
    Routers -->|"GET /search"| Search
    Worker -->|claims jobs| Jobs
    Worker --> Proc
    Proc --> Ext --> Val --> Repo --> Idx
    Corr --> Val
    Corr --> Idx
    Ext --> LLM
    Ans --> LLM
    Chat --> LLM
    Cache --> LLM
    Jobs --> DB
    Repo --> DB
    Idx --> DB
    Search --> DB
    Mem --> DB
    Cache --> DB
    Results --> DB

    subgraph EV["Evaluation · app/evaluation"]
        EUI["UI (port 3001)"] --> EServer["server.py (port 8100)"] --> EEval["evaluate.py"]
        EEval --> Metrics["metrics/*"]
        Metrics --> Judge["faithfulness/judge.py"]
    end
    EEval -->|"starts its own API + workers"| Main
```

**In words:**

1. The **frontend** (`app/UI`) and **`query.py`** only talk to the **API** (`app/apis/main.py`), never to the database.
2. The **routers** check uploads (`security.py`) and put jobs in the **queue** (`services/jobs.py`). They read results (`services/results.py`), apply corrections (`services/corrections.py`), and hand chat and search to `app/services`.
3. The **worker** (`worker.py`) takes jobs from the queue and calls **`process_document`** in `app/reporting/report.py`. That runs the pipeline in order:
   1. **ingestion:** `processor.py`, then the loaders, image preprocessing and OCR, then `normalizer.py`;
   2. **extraction:** `extractor.py`;
   3. **validation:** `validator.py`;
   4. **storage:** `repository.py`;
   5. **indexing:** `indexing.py`, `chunker.py` and `embedding.py`.
4. **Chat** (`conversation/chat.py`) uses memory, the answer cache, search and `answer.py`.
5. **Every AI call** goes through `services/llm.py`, the single place where Gemini falls back to Groq.
6. **Everything is stored in PostgreSQL**, whose tables are defined in `database_migrations/`.
7. The **evaluation** (`app/evaluation`) runs the same backend in a separate process, then scores the results with `metrics/`.

The full diagrams (system, pipeline, chat, evaluation, database) are in [ARCHITECTURE.md](ARCHITECTURE.md).
