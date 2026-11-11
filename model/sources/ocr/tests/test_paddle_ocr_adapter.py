from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest

from health_ocr.ocr_engine import (
    OCRBackendUnavailable,
    PaddleOCREngine,
    verify_official_model_files,
)


def test_paddle_result_schema_maps_text_scores_and_polygon() -> None:
    result = {
        "rec_texts": ["空腹血糖 6.8 mmol/L"],
        "rec_scores": np.array([0.97]),
        "rec_polys": [np.array([[10, 20], [200, 20], [200, 50], [10, 50]])],
    }
    lines = PaddleOCREngine._parse_result(result, page_number=2)
    assert len(lines) == 1
    assert lines[0].text == "空腹血糖 6.8 mmol/L"
    assert lines[0].source_page == 2
    assert lines[0].source_box == [10.0, 20.0, 200.0, 20.0, 200.0, 50.0, 10.0, 50.0]


def test_paddle_result_schema_fails_closed_on_length_mismatch() -> None:
    with pytest.raises(OCRBackendUnavailable, match="inconsistent_paddleocr_result_lengths"):
        PaddleOCREngine._parse_result(
            {"rec_texts": ["A"], "rec_scores": [], "rec_polys": []},
            page_number=1,
        )


def test_missing_official_model_fails_closed(tmp_path) -> None:
    with pytest.raises(OCRBackendUnavailable, match="official_pretrained_ocr_model_missing"):
        PaddleOCREngine(
            detection_model_dir=tmp_path / "missing-det",
            recognition_model_dir=tmp_path / "missing-rec",
            cache_dir=tmp_path / "cache",
        )


def test_corrupted_official_model_file_is_rejected_by_manifest_hash(tmp_path) -> None:
    detection = tmp_path / "det"
    recognition = tmp_path / "rec"
    detection.mkdir()
    recognition.mkdir()
    detection_file = detection / "inference.pdiparams"
    recognition_file = recognition / "inference.pdiparams"
    detection_file.write_bytes(b"det-unit-test")
    recognition_file.write_bytes(b"rec-unit-test")

    def record(name: str, path) -> dict:
        data = path.read_bytes()
        return {
            "name": name,
            "size_bytes": len(data),
            "files": [
                {
                    "path": path.name,
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            ],
        }

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "scope": "official_pretrained_engineering_baseline_only",
                "product_model": False,
                "models": [
                    record("PP-OCRv5_mobile_det", detection_file),
                    record("PP-OCRv5_mobile_rec", recognition_file),
                ],
            }
        ),
        encoding="utf-8",
    )
    integrity = verify_official_model_files(detection, recognition, manifest)
    assert len(integrity) == 64
    detection_file.write_bytes(b"tampered-unit-test")
    with pytest.raises(OCRBackendUnavailable, match="model_size_mismatch|model_hash_mismatch"):
        verify_official_model_files(detection, recognition, manifest)
