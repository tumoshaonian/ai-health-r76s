from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

import health_model.product_rknn_calibration as calibration
from health_model.nhanes import LABELS


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture(root: Path) -> tuple[Path, dict, dict]:
    run = root / "artifacts" / "rknn_calibration" / "product" / "fixture"
    selected = {task: f"model-{task}" for task in LABELS}
    onnx = {
        "manifest": "deploy/product_candidates/onnx/fixture/model_manifest.json",
        "manifest_sha256": "a" * 64,
        "selected_models": selected,
        "models": {task: {"features": ["age", "gender"]} for task in LABELS},
    }
    snapshot = {"manifest_sha256": "b" * 64, "datasets": []}
    tasks = {}
    for task in LABELS:
        task_root = run / task
        samples = task_root / "samples"
        samples.mkdir(parents=True)
        sample_paths = []
        for index in range(2):
            path = samples / f"sample_{index:04d}.npy"
            np.save(path, np.asarray([[40 + index, 1]], dtype=np.float32))
            sample_paths.append(path)
        dataset = task_root / "dataset.txt"
        dataset.write_text(
            "\n".join(path.relative_to(root).as_posix() for path in sample_paths) + "\n",
            encoding="utf-8",
        )
        device = task_root / "device_test.npy"
        missing = task_root / "missingness_test.npy"
        np.save(device, np.asarray([[40, 1], [50, 2], [np.nan, 1]], dtype=np.float32))
        np.save(missing, np.asarray([[np.nan, 1]], dtype=np.float32))
        tasks[task] = {
            "task": task,
            "selected_model_id": selected[task],
            "features": ["age", "gender"],
            "source_calibration_split": "train",
            "source_device_test_split": "test",
            "calibration_samples": 2,
            "dataset_file": dataset.relative_to(root).as_posix(),
            "dataset_file_sha256": _sha256(dataset),
            "calibration_content_sha256": calibration._composite(sample_paths),
            "device_test_file": device.relative_to(root).as_posix(),
            "device_test_sha256": _sha256(device),
            "device_test_samples": 3,
            "missingness_test_file": missing.relative_to(root).as_posix(),
            "missingness_test_sha256": _sha256(missing),
            "missingness_test_samples": 1,
            "missingness_scenarios": 1,
            "contains_person_id": False,
            "synthetic": False,
        }
    manifest = run / "calibration_manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "status": "PASS",
                "scope": calibration.PRODUCT_RKNN_CALIBRATION_SCOPE,
                "candidate_only": True,
                "synthetic": False,
                "commercial_rights_gate_passed": True,
                "contains_person_id": False,
                "product_rknn_calibration_complete": True,
                "product_model_complete": False,
                "input_snapshot": snapshot,
                "product_onnx_manifest": onnx["manifest"],
                "product_onnx_manifest_sha256": onnx["manifest_sha256"],
                "selected_models": selected,
                "tasks": tasks,
            }
        ),
        encoding="utf-8",
    )
    return manifest, onnx, snapshot


def test_product_rknn_calibration_manifest_is_hash_bound(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(calibration, "MIN_CALIBRATION_SAMPLES", 2)
    monkeypatch.setattr(calibration, "MIN_DEVICE_TEST_SAMPLES", 3)
    manifest, onnx, snapshot = _fixture(tmp_path)
    result = calibration.verify_product_rknn_calibration(tmp_path, manifest, onnx, snapshot)
    assert result["status"] == "PASS"
    sample = next((manifest.parent / "ht" / "samples").glob("*.npy"))
    np.save(sample, np.asarray([[99, 2]], dtype=np.float32))
    tampered = calibration.verify_product_rknn_calibration(tmp_path, manifest, onnx, snapshot)
    assert tampered["status"] == "BLOCKED"


def test_product_rknn_calibration_is_blocked_before_data_gate(tmp_path: Path) -> None:
    result = calibration.prepare_product_rknn_calibration(
        tmp_path,
        tmp_path / "missing.json",
        {"status": "BLOCKED", "product_training_allowed": False},
        {},
        {},
    )
    assert result["status"] == "BLOCKED"
    assert not (tmp_path / "artifacts" / "rknn_calibration" / "product").exists()
