from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from health_model.product_data import validate_registered_product_data
from health_model.product_sample_size import (
    SAMPLE_SIZE_APPROVAL,
    SAMPLE_SIZE_REPORT,
    SAMPLE_SIZE_SCHEMA_VERSION,
    SAMPLE_SIZE_SCOPE,
    SIMPLE_BASELINE_FAMILY,
    analyze_registered_product_data,
    verify_product_sample_size_gate,
)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _frame(prefix: str, split_values: list[str]) -> pd.DataFrame:
    size = len(split_values)
    return pd.DataFrame(
        {
            "person_id": [f"{prefix}-{index}" for index in range(size)],
            "split": split_values,
            "source_center": [f"{prefix}-center"] * size,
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


def _write_manifest(root: Path, external_people_overlap: bool = False) -> Path:
    external = root / "data" / "external"
    external.mkdir(parents=True)
    development = _frame(
        "dev",
        ["train", "train", "validation", "validation", "test", "test"],
    )
    independent = _frame(
        "external",
        [
            "external_center",
            "external_center",
            "temporal_holdout",
            "temporal_holdout",
        ],
    )
    if external_people_overlap:
        independent.loc[0, "person_id"] = development.loc[0, "person_id"]
    development_path = external / "development.csv"
    independent_path = external / "independent.csv"
    development.to_csv(development_path, index=False)
    independent.to_csv(independent_path, index=False)
    manifest = {
        "schema_version": "1.0.0",
        "datasets": [
            {
                "path": "data/external/development.csv",
                "sha256": _hash(development_path),
                "role": "development",
                "column_units": {"age": "year"},
            },
            {
                "path": "data/external/independent.csv",
                "sha256": _hash(independent_path),
                "role": "independent_validation",
                "column_units": {"age": "year"},
            },
        ],
    }
    manifest_path = root / "product_data_manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


def test_software_only_fixture_passes_machine_contract(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    result = validate_registered_product_data(tmp_path, manifest)
    assert result["status"] == "PASS"
    assert result["contains_raw_values"] is False


def test_person_overlap_between_development_and_independent_is_rejected(
    tmp_path: Path,
) -> None:
    manifest = _write_manifest(tmp_path, external_people_overlap=True)
    result = validate_registered_product_data(tmp_path, manifest)
    assert result["status"] == "FAIL"
    assert any("person_id 重叠" in error for error in result["errors"])


def test_direct_identifier_and_out_of_range_are_rejected(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    data_path = tmp_path / "data" / "external" / "development.csv"
    frame = pd.read_csv(data_path)
    frame["Phone"] = "SOFTWARE-TEST-ONLY"
    frame.loc[0, "age"] = 999
    frame.to_csv(data_path, index=False)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["datasets"][0]["sha256"] = _hash(data_path)
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    result = validate_registered_product_data(tmp_path, manifest)
    assert result["status"] == "FAIL"
    assert any("直接身份字段" in error for error in result["errors"])
    assert any("age 越界" in error for error in result["errors"])


def test_renamed_synthetic_demo_is_rejected_by_content_markers(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    data_path = tmp_path / "data" / "external" / "development.csv"
    frame = pd.read_csv(data_path)
    frame["synthetic_demo_only"] = True
    frame["data_origin"] = "AI_SIMULATED_NOT_REAL"
    frame.loc[0, "person_id"] = "SYNTH-CN-DEMO-0000001"
    frame.to_csv(data_path, index=False)
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["datasets"][0]["sha256"] = _hash(data_path)
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    result = validate_registered_product_data(tmp_path, manifest)

    assert result["status"] == "FAIL"
    assert any("合成/模拟数据来源字段" in error for error in result["errors"])
    assert any("person_id 命中合成/演示前缀" in error for error in result["errors"])


def _write_sample_size_evidence(root: Path, manifest: Path) -> tuple[Path, Path, dict]:
    analysis = analyze_registered_product_data(root, manifest)
    assert analysis["status"] == "ANALYSIS_COMPLETE_REQUIRES_APPROVAL"
    report = root / SAMPLE_SIZE_REPORT
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(analysis), encoding="utf-8")
    task_approvals = {}
    for task, task_item in analysis["tasks"].items():
        summaries = {
            f"{role}/{split}": summary
            for role, role_item in task_item["roles"].items()
            for split, summary in role_item["splits"].items()
        }
        task_approvals[task] = {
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
                "tasks": task_approvals,
            }
        ),
        encoding="utf-8",
    )
    return report, approval, analysis


def test_sample_size_analysis_is_aggregate_and_requires_named_approval(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    report, approval, analysis = _write_sample_size_evidence(tmp_path, manifest)

    serialized = json.dumps(analysis)
    assert "dev-0" not in serialized
    assert analysis["contains_raw_values"] is False
    assert analysis["product_training_allowed"] is False
    verified = verify_product_sample_size_gate(
        tmp_path,
        manifest,
        report,
        approval,
    )
    assert verified["status"] == "PASS", verified
    assert verified["product_training_allowed"] is True


def test_sample_size_gate_rejects_report_tampering(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    report, approval, _analysis = _write_sample_size_evidence(tmp_path, manifest)
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["tasks"]["ht"]["roles"]["development"]["splits"]["train"]["positive"] += 1
    report.write_text(json.dumps(payload), encoding="utf-8")

    verified = verify_product_sample_size_gate(
        tmp_path,
        manifest,
        report,
        approval,
    )
    assert verified["status"] == "BLOCKED"
    assert any("实时重算结果不一致" in error for error in verified["errors"])
