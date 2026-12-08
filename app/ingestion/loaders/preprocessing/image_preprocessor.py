from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np


logger = logging.getLogger(__name__)


MIN_LONG_SIDE = int(os.getenv("OCR_MIN_LONG_SIDE", "1600"))
MAX_LONG_SIDE = int(os.getenv("OCR_MAX_LONG_SIDE", "2500"))
MAX_UPSCALE = float(os.getenv("OCR_MAX_UPSCALE", "2.5"))
NOISE_SIGMA_THRESHOLD = float(os.getenv("OCR_NOISE_SIGMA_THRESHOLD", "2.5"))
LOW_CONTRAST_THRESHOLD = float(os.getenv("OCR_LOW_CONTRAST_THRESHOLD", "110"))
MIN_SKEW_DEGREES = 0.5
MAX_SKEW_DEGREES = 15.0


@dataclass
class PreprocessResult:
    image: np.ndarray
    matrix: np.ndarray
    original_size: tuple[int, int]
    steps: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    content_bounds: tuple[int, int, int, int] | None = None
    saved_path: str | None = None

    @property
    def processed_size(self) -> tuple[int, int]:
        height, width = self.image.shape[:2]
        return width, height

    def to_original_bbox(self, bbox) -> list[int] | None:
        if bbox is None:
            return None

        x1, y1, x2, y2 = map(float, bbox)
        corners = np.array(
            [[x1, y1, 1], [x2, y1, 1], [x2, y2, 1], [x1, y2, 1]],
            dtype=np.float64,
        ).T
        mapped = np.linalg.inv(self.matrix) @ corners

        width, height = self.original_size
        xs = np.clip(mapped[0], 0, width)
        ys = np.clip(mapped[1], 0, height)

        return [
            int(round(xs.min())),
            int(round(ys.min())),
            int(round(xs.max())),
            int(round(ys.max())),
        ]

    def metadata(self) -> dict:
        return {
            "steps": self.steps,
            "metrics": self.metrics,
            "content_bounds": self.content_bounds,
            "original_size": self.original_size,
            "processed_size": self.processed_size,
        }


def _affine3(matrix_2x3: np.ndarray) -> np.ndarray:
    return np.vstack([matrix_2x3, [0.0, 0.0, 1.0]])


class ImagePreprocessor:
    def __init__(self, output_dir: str | Path = "processed_data/preprocessed"):
        self.output_dir = Path(output_dir)
        self.save_debug = os.getenv("OCR_SAVE_PREPROCESSED", "0") == "1"


    @staticmethod
    def load_image(image_path) -> np.ndarray:
        from app.security import check_image_size

        check_image_size(Path(image_path))
        data = np.fromfile(str(image_path), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)

        if image is None:
            raise ValueError(f"Could not load image: {image_path}")

        return ImagePreprocessor.to_bgr(image)

    @staticmethod
    def to_bgr(image: np.ndarray) -> np.ndarray:
        if image.dtype != np.uint8:
            image = cv2.normalize(image, None, 0, 255, cv2.NORM_MINMAX)
            image = image.astype(np.uint8)

        if image.ndim == 2:
            return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

        if image.shape[2] == 4:
            alpha = image[:, :, 3:4].astype(np.float32) / 255.0
            rgb = image[:, :, :3].astype(np.float32)
            image = (rgb * alpha + 255.0 * (1.0 - alpha)).astype(np.uint8)

        return image

    @staticmethod
    def to_grayscale(image: np.ndarray) -> np.ndarray:
        if image.ndim == 2:
            return image
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


    @staticmethod
    def estimate_noise(gray: np.ndarray) -> float:
        kernel = np.array(
            [[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float32
        )
        response = cv2.filter2D(gray.astype(np.float32), -1, kernel)
        height, width = gray.shape

        if height < 3 or width < 3:
            return 0.0

        total = np.abs(response[1:-1, 1:-1]).sum()

        return float(
            np.sqrt(np.pi / 2) * total / (6.0 * (width - 2) * (height - 2))
        )

    @staticmethod
    def estimate_contrast(gray: np.ndarray) -> float:
        low, high = np.percentile(gray, [1, 99])
        return float(high - low)

    @staticmethod
    def estimate_skew(gray: np.ndarray) -> float:
        height, width = gray.shape
        scale = min(1.0, 1000.0 / max(height, width))

        small = (
            cv2.resize(gray, None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_AREA)
            if scale < 1.0 else gray
        )

        binary = cv2.threshold(
            small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )[1]

        binary = cv2.dilate(
            binary, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 1))
        )

        contours, _ = cv2.findContours(
            binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        angles, weights = [], []

        for contour in contours:
            _, (rect_w, rect_h), angle = cv2.minAreaRect(contour)

            if rect_w < rect_h:
                rect_w, rect_h = rect_h, rect_w
                angle += 90

            if angle > 45:
                angle -= 90
            elif angle < -45:
                angle += 90

            if rect_w >= 40 and rect_w >= 4 * rect_h:
                angles.append(angle)
                weights.append(rect_w)

        if len(angles) < 3:
            return 0.0

        order = np.argsort(angles)
        sorted_angles = np.asarray(angles)[order]
        cumulative = np.cumsum(np.asarray(weights)[order])

        return float(
            sorted_angles[np.searchsorted(cumulative, cumulative[-1] / 2)]
        )

    @staticmethod
    def detect_content_bounds(gray: np.ndarray, threshold=245, padding=20):
        height, width = gray.shape
        binary = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY_INV)[1]

        binary = cv2.morphologyEx(
            binary, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)
        )

        points = cv2.findNonZero(binary)

        if points is None:
            return (0, 0, width, height)

        x, y, box_w, box_h = cv2.boundingRect(points)

        return (
            max(0, x - padding),
            max(0, y - padding),
            min(width, x + box_w + padding),
            min(height, y + box_h + padding),
        )


    def process(self, image: np.ndarray, name: str = "image") -> PreprocessResult:
        image = self.to_bgr(image)
        original_h, original_w = image.shape[:2]
        matrix = np.eye(3)
        steps: list[str] = []

        gray = self.to_grayscale(image)
        noise = self.estimate_noise(gray)
        contrast = self.estimate_contrast(gray)

        if noise > NOISE_SIGMA_THRESHOLD:
            strength = float(np.clip(noise * 1.5, 5, 15))
            gray_denoised = cv2.fastNlMeansDenoising(
                cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image,
                None, strength, 7, 21,
            )
            image = cv2.cvtColor(gray_denoised, cv2.COLOR_GRAY2BGR)
            steps.append(f"denoise h={strength:.0f}")

        long_side = max(original_h, original_w)

        if long_side > MAX_LONG_SIDE:
            scale = MAX_LONG_SIDE / long_side
            image = cv2.resize(
                image, None, fx=scale, fy=scale,
                interpolation=cv2.INTER_AREA,
            )
            matrix = _affine3(np.array([[scale, 0, 0], [0, scale, 0]])) @ matrix
            steps.append(f"downscale x{scale:.2f}")

        elif long_side < MIN_LONG_SIDE:
            scale = min(MAX_UPSCALE, MIN_LONG_SIDE / long_side)
            image = cv2.resize(
                image, None, fx=scale, fy=scale,
                interpolation=cv2.INTER_CUBIC,
            )
            matrix = _affine3(np.array([[scale, 0, 0], [0, scale, 0]])) @ matrix
            steps.append(f"upscale x{scale:.2f}")

        if contrast < LOW_CONTRAST_THRESHOLD:
            lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            lab[:, :, 0] = clahe.apply(lab[:, :, 0])
            image = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
            steps.append("clahe")

        gray = self.to_grayscale(image)

        skew = self.estimate_skew(gray)

        if MIN_SKEW_DEGREES <= abs(skew) <= MAX_SKEW_DEGREES:
            height, width = image.shape[:2]
            rotation = cv2.getRotationMatrix2D((width / 2, height / 2), skew, 1.0)
            image = cv2.warpAffine(
                image, rotation, (width, height),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=(255, 255, 255),
            )
            matrix = _affine3(rotation) @ matrix
            gray = self.to_grayscale(image)
            steps.append(f"deskew {skew:+.2f}deg")

        x1, y1, x2, y2 = self.detect_content_bounds(gray)
        height, width = image.shape[:2]

        if (x2 - x1) * (y2 - y1) < 0.98 * width * height:
            image = np.ascontiguousarray(image[y1:y2, x1:x2])
            matrix = _affine3(np.array([[1, 0, -x1], [0, 1, -y1]], float)) @ matrix
            steps.append("crop")

        result = PreprocessResult(
            image=image,
            matrix=matrix,
            original_size=(original_w, original_h),
            steps=steps,
            metrics={
                "noise_sigma": round(noise, 2),
                "contrast": round(contrast, 1),
                "skew_degrees": round(skew, 2),
            },
            content_bounds=(int(x1), int(y1), int(x2), int(y2)),
        )

        if self.save_debug:
            result.saved_path = self.save_image(image, f"{name}_processed.png")

        logger.info(
            "Preprocessed %s: %dx%d -> %dx%d | steps=%s | %s",
            name, original_w, original_h, *result.processed_size,
            steps or ["none"], result.metrics,
        )

        return result

    def save_image(self, image: np.ndarray, filename: str) -> str:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        output_path = self.output_dir / filename
        success, encoded = cv2.imencode(".png", image)

        if not success:
            raise RuntimeError(f"Could not encode image: {output_path}")

        encoded.tofile(str(output_path))
        return str(output_path)

    def preprocess(self, image_path, output_dir=None) -> dict:
        image_path = Path(image_path)

        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        preprocessor = self if output_dir is None else ImagePreprocessor(output_dir)
        result = preprocessor.process(
            preprocessor.load_image(image_path), name=image_path.stem
        )
        saved = result.saved_path or preprocessor.save_image(
            result.image, f"{image_path.stem}_processed.png"
        )

        return {
            "original": str(image_path),
            "processed": saved,
            "content_bounds": result.content_bounds,
            "original_size": result.original_size,
            "processed_size": result.processed_size,
            "steps": result.steps,
            "metrics": result.metrics,
        }
