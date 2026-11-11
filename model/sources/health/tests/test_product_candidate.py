from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from health_model import product_training
from health_model.product_candidate import validate_product_candidate, verify_product_candidate_run
from health_model.product_data import validate_registered_product_data
from health_model.product_data_receipt import (
    EVIDENCE_REGISTRY_PATH,
    RECEIPT_PATH,
    verify_product_data_receipt,
)
from health_model.product_sample_size import (
    SAMPLE_SIZE_APPROVAL,
    SAMPLE_SIZE_REPORT,
    SAMPLE_SIZE_SCHEMA_VERSION,
    SAMPLE_SIZE_SCOPE,
    SIMPLE_BASELINE_FAMILY,
    analyze_registered_product_data,
    verify_product_sample_size_gate,
)
from health_model.product_training import train_product_simple_baseline


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _frame(prefix: str, split_values: list[str]) -> pd.DataFrame:
    size = len(split_values)
    return pd.DataFrame(
        {
            "person_id": [f"SOFTWARE-TEST-{prefix}-{index}" for index in range(size)],
            "split": split_values,
            "source_center": [f"software-test-{prefix}-center"] * size,
            "region": ["software-test-region"] * size,
            "measurement_date": ["2026-01-01"] * size,
            "age": [30 + index for index in range(size)],
            "gender": ["female" if index % 2 else "male" for index in range(size)],
            "label_ht": [index % 2 for index in range(size)],
            "label_dm": [(index + 1) % 2 for index in range(size)],
            "label_heart": [index % 2 for index in range(size)],
            "label_stroke": [(index + 1) % 2 for index in range(size)],
            "label_source_ht": ["diagnosis"] * size,
            "label_source_dm": ["measurement"] * size,
            "label_source_heart": ["diagnosis"] * size,
            "label_source_stroke": ["diagnosis"] * size,
        }
    )


def _write_manifest(root: Path) -> Path:
    external = root / "data" / "external"
    external.mkdir(parents=True)
    development_path = external / "software_test_development.csv"
    independent_path = external / "software_test_independent.csv"
    _frame(
        "dev",
        ["train", "train", "validation", "validation", "test", "test"],
    ).to_csv(development_path, index=False)
    _frame(
        "independent",
        ["external_center", "external_center", "temporal_holdout", "temporal_holdout"],
    ).to_csv(independent_path, index=False)
    manifest = {
        "schema_version": "1.0.0",
        "software_test_fixture": True,
        "datasets": [
            {
                "path": development_path.relative_to(root).as_posix(),
                "sha256": _hash(development_path),
                "role": "development",
                "column_units": {"age": "year"},
            },
            {
                "path": independent_path.relative_to(root).as_posix(),
                "sha256": _hash(independent_path),
                "role": "independent_validation",
                "column_units": {"age": "year"},
            },
        ],
    }
    manifest_path = root / "software_test_product_data_manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


def _fast_ci(*_args, **_kwargs) -> dict[str, list[float]]:
    return {
        name: [0.0, 1.0]
        for name in ["roc_auc", "pr_auc", "f1", "balanced_accuracy", "brier", "ece"]
    }


def _sample_size_gate(root: Path, manifest: Path) -> dict:
    analysis = analyze_registered_product_data(root, manifest)
    report = root / SAMPLE_SIZE_REPORT
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(analysis), encoding="utf-8")
    tasks = {}
    for task, task_item in analysis["tasks"].items():
        summaries = {
            f"{role}/{split}": summary
            for role, role_item in task_item["roles"].items()
            for split, summary in role_item["splits"].items()
        }
        tasks[task] = {
            "decision": "PROCEED_SIMPLE_BASELINE",
            "methodology": "SOFTWARE TEST ONLY",
            "rationale": "SOFTWARE TEST ONLY",
            "maximum_candidate_parameters": max(
                summary["candidate_feature_count"] for summary in summaries.values()
            ),
            "minimum_counts": {
                name: {"observed_outcomes": 1, "positive": 1, "negative": 1}
                for name in summaries
            },
        }
    approval = root / SAMPLE_SIZE_APPROVAL
    approval.parent.mkdir(parents=True, exist_ok=True)
    approval.write_text(
        json.dumps(
            {
                "schema_version": SAMPLE_SIZE_SCHEMA_VERSION,
                "scope": SAMPLE_SIZE_SCOPE,
                "status": "PASS",
                "approved": True,
                "analysis_report": SAMPLE_SIZE_REPORT,
                "analysis_report_sha256": _hash(report),
                "product_data_manifest": manifest.relative_to(root).as_posix(),
                "product_data_manifest_sha256": _hash(manifest),
                "allowed_model_family": SIMPLE_BASELINE_FAMILY,
                "methodology_reviewed": True,
                "no_fabricated_data_or_assumptions": True,
                "signed_by": "SOFTWARE-TEST-ONLY",
                "role": "SOFTWARE-TEST-ONLY",
                "signed_at": "2026-01-01",
                "approval_id": "SOFTWARE-TEST-ONLY",
                "tasks": tasks,
            }
        ),
        encoding="utf-8",
    )
    return verify_product_sample_size_gate(root, manifest, report, approval)


def _receipt_gate(root: Path, manifest: Path) -> dict:
    evidence_root = root / "docs" / "compliance" / "data_rights_evidence"
    evidence_root.mkdir(parents=True, exist_ok=True)
    support_paths = {
        "data_dictionary": evidence_root / "software_test_dictionary.md",
        "label_definition": evidence_root / "software_test_labels.md",
        "deidentification_record": evidence_root / "software_test_deidentification.md",
    }
    rights = evidence_root / "software_test_rights.md"
    for path in [rights, *support_paths.values()]:
        path.write_text("SOFTWARE TEST ONLY\n", encoding="utf-8")
    manifest_payload = json.loads(manifest.read_text(encoding="utf-8"))
    ids = ["software-test-development", "software-test-independent"]
    registry = root / EVIDENCE_REGISTRY_PATH
    registry.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "scope": "商业授权中国目标人群正式产品数据 / 权利证据",
                "documents": [
                    {
                        "evidence_id": "SOFTWARE-TEST-RIGHTS",
                        "path": rights.relative_to(root).as_posix(),
                        "sha256": _hash(rights),
                        "covers_dataset_ids": ids,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    support = {
        name: {"path": path.relative_to(root).as_posix(), "sha256": _hash(path)}
        for name, path in support_paths.items()
    }
    receipt = root / RECEIPT_PATH
    receipt.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "scope": "商业授权中国目标人群正式产品数据 / 接收与权利证据链",
                "status": "PASS",
                "product_data_manifest": manifest.relative_to(root).as_posix(),
                "product_data_manifest_sha256": _hash(manifest),
                "checks": {
                    "secure_transfer_reviewed": True,
                    "malware_scan_passed": True,
                    "raw_files_read_only": True,
                    "deidentification_reviewed_before_analysis": True,
                    "no_unapproved_copy_or_transfer": True,
                },
                "received_by": "SOFTWARE-TEST-ONLY",
                "role": "SOFTWARE-TEST-ONLY",
                "received_at": "2026-01-01T00:00:00+08:00",
                "receipt_id": "SOFTWARE-TEST-ONLY",
                "datasets": [
                    {
                        "dataset_id": ids[index],
                        "dataset_version": "software-test-v1",
                        "path": item["path"],
                        "sha256": item["sha256"],
                        "role": item["role"],
                        "source_organization": f"SOFTWARE-TEST-{index}",
                        "acquisition_route": "hospital_or_exam_center",
                        "source_period_start": "2025-01-01",
                        "source_period_end": "2025-12-31",
                        "rights_evidence_ids": ["SOFTWARE-TEST-RIGHTS"],
                        **support,
                    }
                    for index, item in enumerate(manifest_payload["datasets"])
                ],
            }
        ),
        encoding="utf-8",
    )
    return verify_product_data_receipt(root, manifest, registry, receipt)


def _trained_candidate(tmp_path: Path, monkeypatch) -> tuple[dict, Path]:
    manifest = _write_manifest(tmp_path)
    machine_validation = validate_registered_product_data(tmp_path, manifest)
    assert machine_validation["status"] == "PASS"
    receipt_gate = _receipt_gate(tmp_path, manifest)
    assert receipt_gate["status"] == "PASS", receipt_gate
    sample_size_gate = _sample_size_gate(tmp_path, manifest)
    assert sample_size_gate["status"] == "PASS", sample_size_gate
    monkeypatch.setattr(product_training, "bootstrap_intervals", _fast_ci)
    result = train_product_simple_baseline(
        tmp_path,
        manifest,
        {
            "status": "PASS",
            "product_training_allowed": True,
            "machine_data_validation": machine_validation,
            "receipt_gate": receipt_gate,
            "sample_size_gate": sample_size_gate,
            "software_test_fixture": True,
        },
    )
    run_manifest = tmp_path / result["tasks"]["ht"]["checkpoint"]
    return result, run_manifest.parent / "run_manifest.json"


def test_software_fixture_exercises_positive_candidate_and_verifier(
    tmp_path: Path,
    monkeypatch,
) -> None:
    trained, manifest = _trained_candidate(tmp_path, monkeypatch)
    verified = verify_product_candidate_run(tmp_path, manifest)

    assert trained["status"] == "SIMPLE_BASELINE_CANDIDATE_COMPLETE"
    assert trained["candidate_only"] is True
    assert trained["product_model_complete"] is False
    assert verified["status"] == "PASS"
    assert verified["candidate_verified"] is True
    assert verified["product_model_complete"] is False
    assert set(verified["tasks"]) == {"ht", "dm", "heart", "stroke"}


def test_candidate_verifier_rejects_checkpoint_tampering(tmp_path: Path, monkeypatch) -> None:
    trained, manifest = _trained_candidate(tmp_path, monkeypatch)
    checkpoint = tmp_path / trained["tasks"]["ht"]["checkpoint"]
    checkpoint.write_bytes(checkpoint.read_bytes() + b"TAMPERED-SOFTWARE-TEST")

    verified = verify_product_candidate_run(tmp_path, manifest)

    assert verified["status"] == "FAIL"
    assert verified["candidate_verified"] is False
    assert any("checkpoint SHA256 不匹配" in error for error in verified["errors"])


def test_candidate_verifier_rejects_changed_training_input(tmp_path: Path, monkeypatch) -> None:
    trained, manifest = _trained_candidate(tmp_path, monkeypatch)
    input_path = tmp_path / trained["input_snapshot"]["datasets"][0]["path"]
    input_path.write_text(input_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    verified = verify_product_candidate_run(tmp_path, manifest)

    assert verified["status"] == "FAIL"
    assert any("文件字节数已变化" in error for error in verified["errors"])
    assert any("文件 SHA256 已变化" in error for error in verified["errors"])


def test_missing_candidate_is_blocked_and_never_product_complete(tmp_path: Path) -> None:
    verified = verify_product_candidate_run(
        tmp_path,
        tmp_path
        / "checkpoints"
        / "product_candidates"
        / "simple_baseline"
        / "missing"
        / "run_manifest.json",
    )

    assert verified["status"] == "BLOCKED"
    assert verified["candidate_verified"] is False
    assert verified["product_model_complete"] is False


def test_full_candidate_gate_rechecks_product_data_before_formal_selection(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, candidate_manifest = _trained_candidate(tmp_path, monkeypatch)
    data_manifest = tmp_path / "software_test_product_data_manifest.json"
    machine_validation = validate_registered_product_data(tmp_path, data_manifest)
    result = validate_product_candidate(
        tmp_path,
        data_manifest,
        candidate_manifest,
        {
            "status": "PASS",
            "product_training_allowed": True,
            "machine_data_validation": machine_validation,
            "software_test_fixture": True,
        },
    )

    assert result["status"] == "PASS"
    assert result["candidate_ready_for_formal_selection"] is True
    assert result["product_data_gate_rechecked"] is True
    assert result["product_model_complete"] is False


def test_full_candidate_gate_fails_closed_before_rights_approval(tmp_path: Path) -> None:
    result = validate_product_candidate(
        tmp_path,
        tmp_path / "missing.json",
        None,
        {
            "status": "BLOCKED",
            "product_training_allowed": False,
            "errors": ["SOFTWARE TEST: rights evidence missing"],
        },
    )

    assert result["status"] == "BLOCKED"
    assert result["candidate_ready_for_formal_selection"] is False
    assert result["product_model_complete"] is False
    assert not (tmp_path / "checkpoints").exists()
