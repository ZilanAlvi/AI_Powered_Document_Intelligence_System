# OCR benchmark: PaddleOCR (current) vs Indra OCR

Run 2026-12-06 21:38 · 27 image / scanned files from the labeled dataset · Indra with 4 CPU threads · both engines warmed up first.

Text accuracy = share of the labeled printed values (invoice number, date, parties, amounts, line-item descriptions and amounts) present in the OCR text. Numbers count in any printed format.

## Overall

| | PaddleOCR (current) | Indra OCR |
|---|---|---|
| Text accuracy | **99.0%** (410/414) | **98.8%** (409/414) |
| Time per file (median) | 1.28s | 0.16s |
| Time per file (mean) | 1.28s | 0.19s |
| Mean line confidence (engine's own) | 99.1% | 98.1% |

PaddleOCR time is the production loader (image preprocessing + OCR + normalizing); Indra time is its own conversion (it does its own rotation / skew handling) + the same normalizer.

## By scan quality

| Files | Count | PaddleOCR accuracy | Indra accuracy | PaddleOCR time | Indra time |
|---|---|---|---|---|---|
| clean image | 10 | 100.0% | 100.0% | 1.28s | 0.16s |
| light scan | 8 | 100.0% | 100.0% | 1.37s | 0.16s |
| heavy scan | 3 | 100.0% | 100.0% | 1.01s | 0.15s |
| scanned PDF | 4 | 100.0% | 97.9% | 1.16s | 0.23s |
| real invoices | 2 | 87.5% | 87.5% | 1.82s | 0.36s |

## Per file

| File | PaddleOCR found | Indra found | PaddleOCR time | Indra time | Missed by PaddleOCR | Missed by Indra |
|---|---|---|---|---|---|---|
| inv001_clean.png | 23/23 | 23/23 | 1.34s | 0.32s | – | – |
| inv002_clean.png | 19/19 | 19/19 | 1.35s | 0.16s | – | – |
| inv003_clean.png | 15/15 | 15/15 | 1.26s | 0.14s | – | – |
| inv004_clean.png | 15/15 | 15/15 | 1.14s | 0.17s | – | – |
| inv005_clean.png | 15/15 | 15/15 | 1.14s | 0.15s | – | – |
| inv006_clean.png | 10/10 | 10/10 | 0.99s | 0.15s | – | – |
| inv007_clean.png | 21/21 | 21/21 | 1.37s | 0.16s | – | – |
| inv008_clean.png | 15/15 | 15/15 | 1.33s | 0.16s | – | – |
| inv009_clean.png | 17/17 | 17/17 | 1.27s | 0.17s | – | – |
| inv010_clean.png | 15/15 | 15/15 | 1.29s | 0.15s | – | – |
| inv011_scan.jpg | 17/17 | 17/17 | 1.28s | 0.17s | – | – |
| inv012_scan.jpg | 9/9 | 9/9 | 0.95s | 0.14s | – | – |
| inv013_scan.jpg | 21/21 | 21/21 | 1.38s | 0.16s | – | – |
| inv014_scan.jpg | 23/23 | 23/23 | 1.39s | 0.17s | – | – |
| inv015_scan.jpg | 23/23 | 23/23 | 1.43s | 0.18s | – | – |
| inv016_scan.jpg | 11/11 | 11/11 | 0.99s | 0.16s | – | – |
| inv017_heavy_scan.jpg | 9/9 | 9/9 | 1.01s | 0.15s | – | – |
| inv018_heavy_scan.jpg | 19/19 | 19/19 | 1.28s | 0.16s | – | – |
| inv019_heavy_scan.jpg | 8/8 | 8/8 | 0.95s | 0.14s | – | – |
| inv020_scan.tiff | 20/20 | 20/20 | 1.75s | 0.16s | – | – |
| inv021_scan.tiff | 9/9 | 9/9 | 1.36s | 0.15s | – | – |
| inv029_scanned.pdf | 13/13 | 13/13 | 1.19s | 0.22s | – | – |
| inv030_scanned.pdf | 9/9 | 9/9 | 1.04s | 0.22s | – | – |
| inv031_scanned.pdf | 15/15 | 14/15 | 1.32s | 0.25s | – | line_description=Business cards (500 pcs) |
| inv032_scanned.pdf | 11/11 | 11/11 | 1.14s | 0.23s | – | – |
| real_invoice.png | 17/17 | 17/17 | 1.62s | 0.28s | – | – |
| real_slogan_invoice.jpg | 11/15 | 11/15 | 2.01s | 0.43s | line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin, line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin, line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin, line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin | line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin, line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin, line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin, line_description=Item Description Here Lorem ipsum dolor sit amet, consectetuer adipiscing elit, sed diam nonummy nibh euismod tin |

## Notes

- Indra OCR: code Apache-2.0; model weights under a modified OpenRAIL-M license (free for research, personal use and startups under $5M; other commercial use needs a Datalab license).
- Indra is not officially tested on Windows; it ran here without problems.
- The pipeline still uses PaddleOCR; this benchmark changes nothing.
