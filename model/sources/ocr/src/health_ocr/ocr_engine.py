from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from health_ocr.schemas import OCRLine

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OFFICIAL_MANIFEST = ROOT / "models" / "official_pretrained" / "manifest.json"


class OCRBackendUnavailable(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_official_model_files(
    detection_model_dir: Path,
    recognition_model_dir: Path,
    manifest_path: Path = DEFAULT_OFFICIAL_MANIFEST,
) -> str:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OCRBackendUnavailable("official_pretrained_manifest_unreadable") from exc
    if (
        manifest.get("schema_version") != "1.0.0"
        or manifest.get("product_model") is not False
        or manifest.get("scope") != "official_pretrained_engineering_baseline_only"
    ):
        raise OCRBackendUnavailable("official_pretrained_manifest_scope_invalid")
    expected_models = {
        "PP-OCRv5_mobile_det": detection_model_dir.resolve(),
        "PP-OCRv5_mobile_rec": recognition_model_dir.resolve(),
    }
    records = manifest.get("models")
    if not isinstance(records, list):
        raise OCRBackendUnavailable("official_pretrained_manifest_models_invalid")
    by_name = {
        str(record.get("name")): record for record in records if isinstance(record, dict)
    }
    if set(by_name) != set(expected_models):
        raise OCRBackendUnavailable("official_pretrained_manifest_model_set_mismatch")
    combined = hashlib.sha256()
    for model_name, model_dir in expected_models.items():
        record = by_name[model_name]
        files = record.get("files")
        if not isinstance(files, list) or not files:
            raise OCRBackendUnavailable("official_pretrained_manifest_files_invalid")
        expected_paths: set[str] = set()
        expected_size = 0
        for file_record in files:
            if not isinstance(file_record, dict):
                raise OCRBackendUnavailable("official_pretrained_manifest_file_record_invalid")
            relative = str(file_record.get("path", ""))
            expected_hash = str(file_record.get("sha256", "")).lower()
            expected_file_size = file_record.get("size_bytes")
            candidate = (model_dir / relative).resolve()
            if (
                not relative
                or model_dir not in candidate.parents
                or not candidate.is_file()
                or not isinstance(expected_file_size, int)
                or expected_file_size < 1
                or len(expected_hash) != 64
            ):
                raise OCRBackendUnavailable("official_pretrained_model_file_missing_or_unsafe")
            normalized = candidate.relative_to(model_dir).as_posix()
            if normalized in expected_paths:
                raise OCRBackendUnavailable("official_pretrained_manifest_duplicate_file")
            expected_paths.add(normalized)
            if candidate.stat().st_size != expected_file_size:
                raise OCRBackendUnavailable("official_pretrained_ocr_model_size_mismatch")
            actual_hash = _sha256(candidate)
            if actual_hash != expected_hash:
                raise OCRBackendUnavailable("official_pretrained_ocr_model_hash_mismatch")
            expected_size += expected_file_size
            combined.update(model_name.encode("ascii"))
            combined.update(normalized.encode("utf-8"))
            combined.update(bytes.fromhex(actual_hash))
        actual_paths = {
            path.relative_to(model_dir).as_posix()
            for path in model_dir.rglob("*")
            if path.is_file()
        }
        if actual_paths != expected_paths:
            raise OCRBackendUnavailable("official_pretrained_model_unlisted_files")
        if record.get("size_bytes") != expected_size:
            raise OCRBackendUnavailable("official_pretrained_manifest_total_size_mismatch")
    return combined.hexdigest()


class OCREngine(Protocol):
    name: str
    version: str
    synthetic_engineering_only: bool

    def recognize(self, image: np.ndarray, *, page_number: int) -> list[OCRLine]: ...


@dataclass
class StaticEngineeringEngine:
    """Deterministic fixture engine; never a real OCR performance source."""

    pages: dict[int, list[OCRLine]]
    name: str = "static_synthetic_engineering_engine"
    version: str = "1.0.0"
    synthetic_engineering_only: bool = True

    def recognize(self, image: np.ndarray, *, page_number: int) -> list[OCRLine]:
        del image
        return [line.model_copy(deep=True) for line in self.pages.get(page_number, [])]


class UnavailableOCREngine:
    name = "unavailable"
    version = "0"
    synthetic_engineering_only = False

    def recognize(self, image: np.ndarray, *, page_number: int) -> list[OCRLine]:
        del image, page_number
        raise OCRBackendUnavailable("official_pretrained_ocr_not_prepared")


class PaddleOCREngine:
    """Local PaddleOCR adapter that never downloads a model implicitly."""

    name = "paddleocr_official_pretrained"
    synthetic_engineering_only = False

    def __init__(
        self,
        *,
        detection_model_dir: Path,
        recognition_model_dir: Path,
        cache_dir: Path,
        manifest_path: Path = DEFAULT_OFFICIAL_MANIFEST,
    ) -> None:
        self.detection_model_dir = detection_model_dir.resolve()
        self.recognition_model_dir = recognition_model_dir.resolve()
        self.cache_dir = cache_dir.resolve()
        for model_dir in (self.detection_model_dir, self.recognition_model_dir):
            if not model_dir.is_dir() or not any(model_dir.iterdir()):
                raise OCRBackendUnavailable("official_pretrained_ocr_model_missing")
        self._model_integrity_digest = verify_official_model_files(
            self.detection_model_dir,
            self.recognition_model_dir,
            manifest_path,
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        os.environ["PADDLE_PDX_CACHE_HOME"] = str(self.cache_dir)
        detection_runtime_path = self._runtime_path(self.detection_model_dir)
        recognition_runtime_path = self._runtime_path(self.recognition_model_dir)
        try:
            from paddleocr import PaddleOCR

            self._pipeline = PaddleOCR(
                text_detection_model_name="PP-OCRv5_mobile_det",
                text_detection_model_dir=detection_runtime_path,
                text_recognition_model_name="PP-OCRv5_mobile_rec",
                text_recognition_model_dir=recognition_runtime_path,
                device="cpu",
                enable_mkldnn=False,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        except Exception as exc:
            raise OCRBackendUnavailable("official_pretrained_ocr_initialization_failed") from exc
        self.version = self._version_from_models()

    @staticmethod
    def _runtime_path(path: Path) -> str:
        absolute = path.resolve()
        if os.name != "nt" or str(absolute).isascii():
            return str(absolute)
        try:
            relative = absolute.relative_to(Path.cwd().resolve())
        except ValueError as exc:
            raise OCRBackendUnavailable("non_ascii_model_path_requires_project_cwd") from exc
        if not relative.as_posix().isascii():
            raise OCRBackendUnavailable("non_ascii_model_path_requires_project_cwd")
        return relative.as_posix()

    def _version_from_models(self) -> str:
        return f"paddleocr-3.7.0-sha256-{self._model_integrity_digest[:16]}"

    @staticmethod
    def _parse_result(result: object, *, page_number: int) -> list[OCRLine]:
        try:
            texts = result["rec_texts"]  # type: ignore[index]
            scores = result["rec_scores"]  # type: ignore[index]
            polygons = result["rec_polys"]  # type: ignore[index]
        except (KeyError, TypeError) as exc:
            raise OCRBackendUnavailable("unexpected_paddleocr_result_schema") from exc
        if not (len(texts) == len(scores) == len(polygons)):
            raise OCRBackendUnavailable("inconsistent_paddleocr_result_lengths")
        lines: list[OCRLine] = []
        for text, score, polygon in zip(texts, scores, polygons, strict=True):
            flattened = np.asarray(polygon, dtype=float).reshape(-1).tolist()
            if len(flattened) != 8:
                flattened = []
            stripped = str(text).strip()
            if stripped:
                lines.append(
                    OCRLine(
                        text=stripped,
                        confidence=float(score),
                        source_page=page_number,
                        source_box=flattened,
                    )
                )
        return lines

    def recognize(self, image: np.ndarray, *, page_number: int) -> list[OCRLine]:
        try:
            results = list(
                self._pipeline.predict(
                    image,
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                )
            )
        except Exception as exc:
            raise OCRBackendUnavailable("official_pretrained_ocr_inference_failed") from exc
        if len(results) != 1:
            raise OCRBackendUnavailable("unexpected_paddleocr_result_count")
        return self._parse_result(results[0], page_number=page_number)
