from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path

os.environ.setdefault("CACTUS_TELEMETRY", "0")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

import cv2
import numpy as np
from dotenv import load_dotenv

from app.ingestion.loaders.preprocessing.image_preprocessor import (
    ImagePreprocessor,
    PreprocessResult,
)


load_dotenv(override=False)

logger = logging.getLogger(__name__)

SUPPORTED_ENGINES = {"mirage", "paddleocr", "easyocr", "ppstructurev3", "indra", "indra_easyocr"}

_BANGLA_DIGITS = "০১২৩৪৫৬৭৮৯"
_LOOKALIKES = str.maketrans({"8": "৪", "0": "০", "o": "০", "O": "০"})
_NUMBER_TOKEN = re.compile(r"[0-9০-৯oO][0-9০-৯oO,.\-/]*")


TORCH_THREADS = max(1, int(os.getenv("OCR_TORCH_THREADS", str(max(1, (os.cpu_count() or 2) // 2)))))


def _ensure_torch_threads():
    import torch

    if torch.get_num_threads() != TORCH_THREADS:
        torch.set_num_threads(TORCH_THREADS)


_SPLIT_NUMBER = re.compile(r"(?<![০-৯0-9,.])[০-৯]+(?: [০-৯]+)+(?![০-৯0-9])")


def _join_split_number(match: "re.Match") -> str:
    groups = match.group(0).split(" ")
    decimals = None
    if len(groups[-1]) == 2 and len(groups) >= 2 and (len(groups[-2]) == 3 or len(groups) == 2):
        decimals = groups.pop()
    whole = groups
    if len(whole) > 1:
        valid = (1 <= len(whole[0]) <= 3 and len(whole[-1]) == 3
                 and all(len(group) in (2, 3) for group in whole[1:-1]))
        if not valid:
            return match.group(0)
    elif decimals is None:
        return match.group(0)
    number = ",".join(whole)
    return f"{number}.{decimals}" if decimals is not None else number


_DIGIT = re.compile(r"[0-9০-৯]")
_BANGLA_LETTER = re.compile(r"[\u0985-\u09B9\u09CE\u09DC-\u09DF]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")


def bangla_share(text: str) -> float:
    bangla = len(_BANGLA_LETTER.findall(text or ""))
    latin = len(_LATIN_LETTER.findall(text or ""))
    return bangla / (bangla + latin) if bangla + latin else 0.0


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def merge_line_readings(indra_text: str, easyocr_text: str) -> str:
    indra_text, easyocr_text = (indra_text or "").strip(), (easyocr_text or "").strip()
    if not _DIGIT.search(indra_text + easyocr_text):
        return indra_text or easyocr_text
    repaired = fix_bangla_digits(indra_text)
    if _digits(repaired) == _digits(easyocr_text):
        return repaired
    indra_words, easy_words = indra_text.split(), easyocr_text.split()
    if indra_words and len(indra_words) == len(easy_words):
        return " ".join(easy if _DIGIT.search(easy) or _DIGIT.search(indra) else indra
                        for indra, easy in zip(indra_words, easy_words))
    return easyocr_text or indra_text


def fix_bangla_digits(text: str) -> str:
    def fix(match: "re.Match") -> str:
        token = match.group(0)
        return token.translate(_LOOKALIKES) if any(ch in _BANGLA_DIGITS for ch in token) else token

    return _SPLIT_NUMBER.sub(_join_split_number, _NUMBER_TOKEN.sub(fix, text))

MIRAGE_MAX_DETECTIONS = 32
MIRAGE_LINES_PER_TILE = int(os.getenv("OCR_MIRAGE_LINES_PER_TILE", "7"))
MIRAGE_MAX_SPLIT_DEPTH = 4

PADDLE_REC_BATCH_SIZE = max(1, int(os.getenv("OCR_PADDLE_REC_BATCH", "8")))


class OCREngine:
    def __init__(self, engine_name: str | None = None, fallback_name: str | None = None,
                 use_fallback: bool = True):
        self.engine = None
        self._init_error: Exception | None = None
        self._init_lock = threading.Lock()
        self._run_lock = threading.Lock()

        self.engine_name = (
            engine_name or os.getenv("OCR_ENGINE", "mirage")
        ).strip().lower()

        self.device = os.getenv("OCR_DEVICE", "cpu").strip().lower()

        self.languages = [
            lang.strip()
            for lang in os.getenv("OCR_LANGUAGES", "en").split(",")
            if lang.strip()
        ]

        self.preprocessor = ImagePreprocessor()

        if self.engine_name not in SUPPORTED_ENGINES:
            raise ValueError(
                f"Unsupported OCR_ENGINE: {self.engine_name}. "
                f"Choose one of: {', '.join(sorted(SUPPORTED_ENGINES))}"
            )

        fallback = (fallback_name if fallback_name is not None
                    else os.getenv("OCR_FALLBACK_ENGINE", "")).strip().lower()
        self.fallback: OCREngine | None = None
        if use_fallback and fallback and fallback != self.engine_name:
            if fallback not in SUPPORTED_ENGINES:
                raise ValueError(f"Unsupported OCR_FALLBACK_ENGINE: {fallback}.")
            self.fallback = OCREngine(fallback, use_fallback=False)

        bangla = os.getenv("OCR_BANGLA_ENGINE", "").strip().lower() if use_fallback else ""
        self.bangla: OCREngine | None = None
        self.bangla_min_share = float(os.getenv("OCR_BANGLA_MIN_SHARE", "0.3"))
        if bangla and bangla != self.engine_name:
            if bangla not in SUPPORTED_ENGINES:
                raise ValueError(f"Unsupported OCR_BANGLA_ENGINE: {bangla}.")
            self.bangla = OCREngine(bangla, use_fallback=False)
        self._probe: OCREngine | None = None

        logger.info(
            "OCR engine=%s fallback=%s bangla=%s device=%s languages=%s",
            self.engine_name, self.fallback.engine_name if self.fallback else None,
            self.bangla.engine_name if self.bangla else None, self.device, self.languages,
        )


    def _initialize(self):
        if self.engine is not None:
            return self.engine
        if self._init_error is not None:
            raise RuntimeError(f"OCR engine {self.engine_name} is unavailable: {self._init_error}")

        with self._init_lock:
            if self.engine is not None:
                return self.engine
            try:
                return self._load()
            except Exception as exc:
                self._init_error = exc
                raise

    def _load(self):
        started = time.perf_counter()

        if self.engine_name == "mirage":
            import cactus

            engine = cactus.Mirage()

        elif self.engine_name == "paddleocr":
            engine = self._build_paddle()

        elif self.engine_name == "easyocr":
            import easyocr

            engine = easyocr.Reader(
                self.languages,
                gpu=self.device != "cpu",
                verbose=False,
            )

        elif self.engine_name == "indra":
            import indra_ocr

            engine = indra_ocr.load(threads=int(os.getenv("OCR_INDRA_THREADS", "4")))

        elif self.engine_name == "indra_easyocr":
            import easyocr
            import indra_ocr

            engine = {
                "lines": indra_ocr.load(threads=int(os.getenv("OCR_INDRA_THREADS", "4"))),
                "reader": easyocr.Reader(self.languages, gpu=self.device != "cpu", verbose=False),
            }

        else:
            from paddleocr import PPStructureV3

            engine = PPStructureV3(device=self.device, enable_mkldnn=False)

        self.engine = engine

        logger.info(
            "Initialised OCR engine %s in %.1fs",
            self.engine_name, time.perf_counter() - started,
        )

        return self.engine


    @staticmethod
    def _text_bands(gray: np.ndarray) -> list[tuple[int, int]]:
        ink_rows = (gray < 200).sum(axis=1) > 0
        bands, start = [], None

        for row, has_ink in enumerate(ink_rows):
            if has_ink and start is None:
                start = row
            elif not has_ink and start is not None:
                bands.append((start, row))
                start = None

        if start is not None:
            bands.append((start, len(ink_rows)))

        return bands

    def _mirage_describe(self, rgb: np.ndarray) -> list[dict]:
        engine = self._initialize()
        result = engine.describe(
            np.ascontiguousarray(rgb),
            sections=["text"],
            fields=["bbox", "score"],
        )
        return result.get("text", []) or []

    def _mirage_tile(self, rgb, bands, top, bottom, depth) -> list[dict]:
        tile = rgb[top:bottom]
        height, width = tile.shape[:2]
        raw_items = self._mirage_describe(tile)

        inner = [band for band in bands if band[0] >= top and band[1] <= bottom]

        if (
            len(raw_items) >= MIRAGE_MAX_DETECTIONS
            and len(inner) > 1
            and depth < MIRAGE_MAX_SPLIT_DEPTH
        ):
            middle = len(inner) // 2
            cut = (inner[middle - 1][1] + inner[middle][0]) // 2
            logger.debug("Mirage tile hit the %d cap; splitting", MIRAGE_MAX_DETECTIONS)
            return (
                self._mirage_tile(rgb, bands, top, cut, depth + 1)
                + self._mirage_tile(rgb, bands, cut, bottom, depth + 1)
            )

        items = []

        for item in raw_items:
            bbox = item.get("bbox")

            if bbox is not None and len(bbox) == 4:
                x1, y1, x2, y2 = (float(value) for value in bbox)
                bbox = [
                    x1 / 1000.0 * width,
                    top + y1 / 1000.0 * height,
                    x2 / 1000.0 * width,
                    top + y2 / 1000.0 * height,
                ]
            else:
                bbox = None

            items.append({
                "string": item.get("string", ""),
                "bbox": bbox,
                "score": item.get("score"),
            })

        return items

    def _recognize_mirage(self, image: np.ndarray) -> list[dict]:
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        height = gray.shape[0]
        bands = self._text_bands(gray)

        if not bands:
            return []

        cuts = [0]

        for index in range(MIRAGE_LINES_PER_TILE, len(bands), MIRAGE_LINES_PER_TILE):
            cuts.append((bands[index - 1][1] + bands[index][0]) // 2)

        cuts.append(height)

        items = []

        for top, bottom in zip(cuts, cuts[1:]):
            items.extend(self._mirage_tile(rgb, bands, top, bottom, 0))

        return items


    def _build_paddle(self) -> dict:
        from paddleocr import TextDetection, TextRecognition

        det_model = os.getenv("OCR_PADDLE_DET_MODEL", "PP-OCRv5_mobile_det")
        rec_model = os.getenv("OCR_PADDLE_REC_MODEL", "en_PP-OCRv5_mobile_rec")
        use_onednn = (
            self.device == "cpu"
            and os.getenv("OCR_PADDLE_REC_ONEDNN", "1") == "1"
        )

        detector = TextDetection(
            model_name=det_model, device=self.device, enable_mkldnn=False
        )

        recognizer = None

        if use_onednn:
            try:
                recognizer = TextRecognition(
                    model_name=rec_model, device=self.device, enable_mkldnn=True
                )
                recognizer.predict(np.full((32, 96, 3), 255, np.uint8))
            except Exception as exc:  # pragma: no cover - platform specific
                logger.warning(
                    "oneDNN recognition unavailable (%s); using plain CPU.", exc
                )
                recognizer = None

        if recognizer is None:
            recognizer = TextRecognition(
                model_name=rec_model, device=self.device, enable_mkldnn=False
            )

        return {"det": detector, "rec": recognizer}

    @staticmethod
    def _crop_text_region(image: np.ndarray, polygon: np.ndarray) -> np.ndarray:
        points = np.asarray(polygon, dtype=np.float32)

        if len(points) != 4:
            x, y, w, h = cv2.boundingRect(points.astype(np.int32))
            return image[max(y, 0):y + h, max(x, 0):x + w]

        width = int(max(
            np.linalg.norm(points[0] - points[1]),
            np.linalg.norm(points[2] - points[3]),
        ))
        height = int(max(
            np.linalg.norm(points[0] - points[3]),
            np.linalg.norm(points[1] - points[2]),
        ))
        width, height = max(width, 1), max(height, 1)

        target = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
        crop = cv2.warpPerspective(
            image,
            cv2.getPerspectiveTransform(points, target),
            (width, height),
            borderMode=cv2.BORDER_REPLICATE,
            flags=cv2.INTER_CUBIC,
        )

        if height / width >= 1.5:
            crop = np.rot90(crop)

        return np.ascontiguousarray(crop)

    def _recognize_paddle(self, image: np.ndarray) -> list[dict]:
        engine = self._initialize()

        detection = engine["det"].predict(image)
        polygons = list(detection[0]["dt_polys"]) if detection else []

        if not polygons:
            return []

        crops = [self._crop_text_region(image, polygon) for polygon in polygons]

        order = sorted(range(len(crops)),
                       key=lambda index: crops[index].shape[1] / max(crops[index].shape[0], 1))
        sorted_results = engine["rec"].predict([crops[index] for index in order],
                                               batch_size=PADDLE_REC_BATCH_SIZE)
        recognitions = [None] * len(crops)
        for index, recognition in zip(order, sorted_results):
            recognitions[index] = recognition

        items = []

        for polygon, recognition in zip(polygons, recognitions):
            points = np.asarray(polygon, dtype=np.float32)
            items.append({
                "string": str(recognition["rec_text"]),
                "bbox": [
                    float(points[:, 0].min()), float(points[:, 1].min()),
                    float(points[:, 0].max()), float(points[:, 1].max()),
                ],
                "score": float(recognition["rec_score"]),
            })

        return items

    def _recognize_easyocr(self, image: np.ndarray) -> list[dict]:
        engine = self._initialize()
        _ensure_torch_threads()
        items = []

        for bbox, text, score in engine.readtext(image, detail=1, batch_size=16):
            xs = [point[0] for point in bbox]
            ys = [point[1] for point in bbox]
            items.append({
                "string": text,
                "bbox": [min(xs), min(ys), max(xs), max(ys)],
                "score": float(score),
            })

        return items

    @staticmethod
    def _get_result_data(result) -> dict:
        if isinstance(result, dict):
            data = result
        else:
            data = getattr(result, "json", result)
            if callable(data):
                data = data()

        if not isinstance(data, dict):
            return {}

        if isinstance(data.get("res"), dict):
            data = data["res"]

        return data

    def _recognize_ppstructure(self, image: np.ndarray) -> list[dict]:
        engine = self._initialize()
        items = []

        for result in engine.predict(image):
            data = self._get_result_data(result)
            overall = data.get("overall_ocr_res", {}) or {}
            texts = overall.get("rec_texts") or []
            scores = overall.get("rec_scores") or []
            boxes = overall.get("rec_boxes")
            boxes = [] if boxes is None else list(boxes)

            for index, text in enumerate(texts):
                box = boxes[index] if index < len(boxes) else None
                items.append({
                    "string": str(text),
                    "bbox": [float(v) for v in box] if box is not None and len(box) == 4 else None,
                    "score": float(scores[index]) if index < len(scores) else None,
                })

            if not texts:
                for block in data.get("parsing_res_list", []):
                    content = block.get("block_content", "")
                    if content and block.get("block_label") != "table":
                        items.append({
                            "string": str(content),
                            "bbox": block.get("block_bbox"),
                            "score": None,
                        })

        return items

    def _recognize_indra(self, image: np.ndarray) -> list[dict]:
        engine = self._initialize()
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        page = engine.ocr(np.ascontiguousarray(gray))
        return [
            {"string": str(line.text), "bbox": [float(value) for value in line.box],
             "score": float(line.conf) if line.conf is not None else None}
            for line in page.lines
        ]

    def _recognize_indra_easyocr(self, image: np.ndarray, pad: int = 4, lines=None) -> list[dict]:
        engine = self._initialize()
        _ensure_torch_threads()
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        gray = np.ascontiguousarray(gray)
        if lines is None:
            lines = engine["lines"].ocr(gray).lines
        if not lines:
            return []

        height, width = gray.shape
        boxes = [[max(0, int(x0) - pad), min(width, int(x1) + pad), max(0, int(y0) - pad), min(height, int(y1) + pad)]
                 for x0, y0, x1, y1 in (line.box for line in lines)]
        results = engine["reader"].recognize(gray, horizontal_list=boxes, free_list=[], batch_size=16,
                                             detail=1, paragraph=False)

        if len(results) != len(lines):
            pairs = [(None, result) for result in results]
        else:
            pairs = list(zip(lines, results))

        items = []
        for line, (corners, text, score) in pairs:
            xs = [point[0] for point in corners]
            ys = [point[1] for point in corners]
            merged = merge_line_readings(line.text, str(text)) if line is not None else str(text)
            items.append({"string": merged, "bbox": [float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))],
                          "score": float(score)})
        return items

    def _dispatch(self):
        return {
            "mirage": self._recognize_mirage,
            "paddleocr": self._recognize_paddle,
            "easyocr": self._recognize_easyocr,
            "ppstructurev3": self._recognize_ppstructure,
            "indra": self._recognize_indra,
            "indra_easyocr": self._recognize_indra_easyocr,
        }[self.engine_name]

    def _recognize_processed(self, image: np.ndarray) -> list[dict]:
        with self._run_lock:
            return self._dispatch()(image)

    def _probe_lines(self, image: np.ndarray):
        if self.bangla is not None and self.bangla.engine_name == "indra_easyocr":
            indra = self.bangla._initialize()["lines"]
        else:
            if self._probe is None:
                self._probe = OCREngine("indra", use_fallback=False)
            indra = self._probe._initialize()
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        with (self.bangla or self._probe)._run_lock:
            return indra.ocr(np.ascontiguousarray(gray)).lines

    def _recognize_routed(self, image: np.ndarray, name: str) -> tuple[list[dict], str, str | None, dict]:
        script = {}
        if self.bangla is not None:
            try:
                lines = self._probe_lines(image)
                share = bangla_share(" ".join(line.text for line in lines))
                script = {"bangla_share": round(share, 3)}
                if share >= self.bangla_min_share:
                    script["routed_to"] = self.bangla.engine_name
                    with self.bangla._run_lock:
                        if self.bangla.engine_name == "indra_easyocr":
                            items = self.bangla._recognize_indra_easyocr(image, lines=lines)
                        else:
                            items = self.bangla._dispatch()(image)
                    return items, self.bangla.engine_name, None, script
            except Exception as exc:
                logger.warning("OCR %s: Bangla routing failed (%s: %s); using %s.",
                               name, type(exc).__name__, exc, self.engine_name)
                script["routing_error"] = f"{type(exc).__name__}: {exc}"[:200]

        items, engine, reason = self._recognize_with_fallback(image, name)
        return items, engine, reason, script

    def _recognize_with_fallback(self, image: np.ndarray, name: str) -> tuple[list[dict], str, str | None]:
        try:
            items = self._recognize_processed(image)
            if items or self.fallback is None:
                return items, self.engine_name, None
            reason = "main engine found no text"
        except Exception as exc:
            if self.fallback is None:
                raise
            reason = f"main engine failed: {type(exc).__name__}: {exc}"
            logger.warning("OCR %s: %s; using %s.", name, reason, self.fallback.engine_name)

        fallback_items = self.fallback._recognize_processed(image)
        if not fallback_items and reason == "main engine found no text":
            return [], self.engine_name, None
        return fallback_items, self.fallback.engine_name, reason


    def recognize_array(self, image: np.ndarray, name: str = "image") -> dict:
        started = time.perf_counter()
        prepared: PreprocessResult = self.preprocessor.process(image, name=name)
        preprocess_seconds = time.perf_counter() - started

        raw_items, used_engine, fallback_reason, script = self._recognize_routed(prepared.image, name)

        items = []

        for item in raw_items:
            text = fix_bangla_digits(str(item.get("string") or "").strip())

            if not text:
                continue

            score = item.get("score")

            items.append({
                "string": text,
                "bbox": prepared.to_original_bbox(item.get("bbox")),
                "score": round(float(score), 4) if score is not None else None,
            })

        items.sort(
            key=lambda item: (
                item["bbox"][1] if item["bbox"] else 0,
                item["bbox"][0] if item["bbox"] else 0,
            )
        )

        total = time.perf_counter() - started

        logger.info(
            "OCR %s: %d items in %.2fs (preprocess %.2fs, engine=%s)",
            name, len(items), total, preprocess_seconds, used_engine,
        )

        return {
            "filename": name,
            "engine": used_engine,
            "fallback_reason": fallback_reason,
            "script": script,
            "preprocessed_filename": (
                Path(prepared.saved_path).name if prepared.saved_path else None
            ),
            "preprocessing": prepared.metadata(),
            "timing": {
                "preprocess_seconds": round(preprocess_seconds, 3),
                "total_seconds": round(total, 3),
            },
            "text": items,
        }

    def recognize(self, image_path: str | Path) -> dict:
        image_path = Path(image_path)

        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        image = self.preprocessor.load_image(image_path)
        result = self.recognize_array(image, name=image_path.stem)
        result["filename"] = image_path.name

        return result

    def recognize_crop(
        self,
        image_path: str | Path,
        bbox: tuple[int, int, int, int],
        scale: int = 3,
    ) -> dict:
        if scale < 1:
            raise ValueError("Scale must be at least 1.")

        image_path = Path(image_path)

        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        image = self.preprocessor.load_image(image_path)
        height, width = image.shape[:2]

        x1, y1, x2, y2 = map(int, bbox)
        x1, x2 = max(0, min(x1, width)), max(0, min(x2, width))
        y1, y2 = max(0, min(y1, height)), max(0, min(y2, height))

        if x2 <= x1 or y2 <= y1:
            raise ValueError("Invalid crop bounding box.")

        crop = cv2.resize(
            image[y1:y2, x1:x2], None, fx=scale, fy=scale,
            interpolation=cv2.INTER_CUBIC,
        )

        result = self.recognize_array(crop, name=f"{image_path.stem}_crop")

        for item in result["text"]:
            if item["bbox"]:
                bx1, by1, bx2, by2 = item["bbox"]
                item["bbox"] = [
                    x1 + round(bx1 / scale), y1 + round(by1 / scale),
                    x1 + round(bx2 / scale), y1 + round(by2 / scale),
                ]

        result.update({
            "filename": image_path.name,
            "crop_bbox": [x1, y1, x2, y2],
            "scale": scale,
        })

        return result


_shared_engine: OCREngine | None = None
_shared_lock = threading.Lock()


def get_ocr_engine() -> OCREngine:
    global _shared_engine

    if _shared_engine is None:
        with _shared_lock:
            if _shared_engine is None:
                _shared_engine = OCREngine()

    return _shared_engine
