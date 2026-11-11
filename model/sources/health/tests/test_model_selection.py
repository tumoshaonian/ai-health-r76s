from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from health_model.model_selection import SELECTION_SCOPE, validate_formal_model_selection
from health_model.nhanes import LABELS

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTRACT = PROJECT_ROOT / "configs" / "formal_model_selection_contract.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _metrics() -> dict:
    return {
        "roc_auc": 0.70,
        "pr_auc": 0.60,
        "f1": 0.55,
        "balanced_accuracy": 0.65,
        "sensitivity": 0.70,
        "specificity": 0.60,
        "brier": 0.20,
        "ece": 0.05,
        "threshold": 0.50,
        "n": 200,
        "positive": 50,
    }


def _candidate_validation() -> dict:
    return {
        "status": "PASS",
        "candidate_verified": True,
        "candidate_ready_for_formal_selection": True,
        "product_data_gate_rechecked": True,
        "product_model_complete": False,
        "manifest": "checkpoints/product_candidates/simple_baseline/software-test/run_manifest.json",
        "manifest_sha256": "a" * 64,
        "independent_validation_splits": ["external_center"],
        "baseline_metrics": {
            task: {
                "development_test": _metrics(),
                "independent_validation": {"external_center": _metrics()},
            }
            for task in LABELS
        },
        "errors": [],
    }


def _write_approval(root: Path) -> tuple[Path, dict]:
    policies = {
        task: {
            "primary_metric": "pr_auc",
            "minimum_paired_improvement_lower_bound": 0.0,
            "minimum_brier_reduction": 0.0,
            "minimum_ece_reduction": 0.0,
            "maximum_sensitivity_drop": 0.05,
            "maximum_specificity_drop": 0.05,
            "maximum_subgroup_sensitivity_drop": 0.05,
            "maximum_missingness_roc_auc_drop": 0.05,
        }
        for task in LABELS
    }
    approval = {
        "schema_version": "1.0.0",
        "scope": SELECTION_SCOPE,
        "approved": True,
        "permitted_phases": ["BASELINE"],
        "real_wearable_data_available": False,
        "task_policies": policies,
        "signed_by": "SOFTWARE-TEST-ONLY",
        "role": "SOFTWARE-TEST-ONLY",
        "signed_at": "2026-01-01",
        "approval_id": "SOFTWARE-TEST-ONLY",
        "no_fabricated_data_authorization_or_metrics": True,
    }
    path = root / "model_selection_approval.json"
    path.write_text(json.dumps(approval), encoding="utf-8")
    return path, approval


def _artifacts(root: Path, task: str) -> list[dict]:
    result = []
    for role in ["model_checkpoint", "prediction_evidence", "evaluation_report"]:
        path = root / "selection_evidence" / task / f"{role}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("SOFTWARE TEST ONLY\n", encoding="utf-8")
        result.append(
            {
                "role": role,
                "path": path.relative_to(root).as_posix(),
                "sha256": _sha256(path),
                "scope": SELECTION_SCOPE,
                "selection_evidence": True,
                "product_evidence": False,
            }
        )
    return result


def _write_report(root: Path, approval_path: Path) -> tuple[Path, dict]:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    tasks = {}
    for task in LABELS:
        metrics = _metrics()
        tasks[task] = {
            "selected_phase": "BASELINE",
            "selected_model_id": "simple_baseline",
            "selected_is_simple_baseline": True,
            "baseline": {
                "development_test": deepcopy(metrics),
                "independent_validation": {"external_center": deepcopy(metrics)},
            },
            "selected": {
                "development_test": deepcopy(metrics),
                "independent_validation": {"external_center": deepcopy(metrics)},
            },
            "paired_primary_metric_improvement_95ci_1000": {},
            "subgroup_max_sensitivity_drop": 0.0,
            "missingness_max_roc_auc_drop": 0.0,
            "explainability_review_pass": True,
            "ood_rejection_review_pass": True,
            "onnx_feasible": True,
            "complexity_justified": True,
            "test_set_used_for_tuning": False,
            "artifacts": _artifacts(root, task),
        }
    report = {
        "schema_version": contract["schema_version"],
        "scope": contract["scope"],
        "status": "PASS",
        "candidate_manifest": _candidate_validation()["manifest"],
        "candidate_manifest_sha256": _candidate_validation()["manifest_sha256"],
        "approval_sha256": _sha256(approval_path),
        "formal_model_selection_complete": True,
        "product_model_complete": False,
        "checks": {name: True for name in contract["required_checks"]},
        "tasks": tasks,
        "selection_attestation": {
            "approved": True,
            "signed_by": "SOFTWARE-TEST-ONLY",
            "role": "SOFTWARE-TEST-ONLY",
            "signed_at": "2026-01-01",
            "approval_id": "SOFTWARE-TEST-ONLY",
            "no_fabricated_data_or_evidence": True,
        },
    }
    path = root / "formal_model_selection_report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    return path, report


def test_formal_selection_is_blocked_before_candidate_integrity(tmp_path: Path) -> None:
    result = validate_formal_model_selection(
        tmp_path,
        {"status": "BLOCKED", "errors": ["SOFTWARE TEST BLOCK"]},
        tmp_path / "missing-report.json",
        tmp_path / "missing-approval.json",
        CONTRACT,
    )
    assert result["status"] == "BLOCKED"
    assert result["formal_model_selection_complete"] is False
    assert result["product_model_complete"] is False


def test_software_only_simple_baseline_selection_structure_passes(tmp_path: Path) -> None:
    approval_path, _ = _write_approval(tmp_path)
    report_path, _ = _write_report(tmp_path, approval_path)
    result = validate_formal_model_selection(
        tmp_path, _candidate_validation(), report_path, approval_path, CONTRACT
    )
    assert result["status"] == "PASS"
    assert result["formal_model_selection_complete"] is True
    assert result["product_model_complete"] is False


def test_complex_model_without_positive_paired_ci_is_rejected(tmp_path: Path) -> None:
    approval_path, approval = _write_approval(tmp_path)
    approval["permitted_phases"].append("P1")
    policy = approval["task_policies"]["ht"]
    policy["minimum_paired_improvement_lower_bound"] = 0.01
    policy["minimum_brier_reduction"] = 0.005
    policy["minimum_ece_reduction"] = 0.005
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    report_path, report = _write_report(tmp_path, approval_path)
    item = report["tasks"]["ht"]
    item["selected_phase"] = "P1"
    item["selected_model_id"] = "xgboost-candidate"
    item["selected_is_simple_baseline"] = False
    for metrics in [
        item["selected"]["development_test"],
        item["selected"]["independent_validation"]["external_center"],
    ]:
        metrics["pr_auc"] = 0.65
        metrics["brier"] = 0.19
        metrics["ece"] = 0.04
    item["paired_primary_metric_improvement_95ci_1000"] = {
        "development_test": [0.0, 0.10],
        "external_center": [0.0, 0.10],
    }
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = validate_formal_model_selection(
        tmp_path, _candidate_validation(), report_path, approval_path, CONTRACT
    )
    assert result["status"] == "BLOCKED"
    assert any("显著改善门槛" in error for error in result["errors"])


def test_p7_is_rejected_without_real_wearable_data_approval(tmp_path: Path) -> None:
    approval_path, approval = _write_approval(tmp_path)
    approval["permitted_phases"].append("P7")
    policy = approval["task_policies"]["ht"]
    policy["minimum_paired_improvement_lower_bound"] = 0.01
    policy["minimum_brier_reduction"] = 0.005
    policy["minimum_ece_reduction"] = 0.005
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    report_path, report = _write_report(tmp_path, approval_path)
    item = report["tasks"]["ht"]
    item["selected_phase"] = "P7"
    item["selected_model_id"] = "tcn-candidate"
    item["selected_is_simple_baseline"] = False
    item["real_wearable_data_used"] = False
    for metrics in [
        item["selected"]["development_test"],
        item["selected"]["independent_validation"]["external_center"],
    ]:
        metrics["pr_auc"] = 0.65
        metrics["brier"] = 0.19
        metrics["ece"] = 0.04
    item["paired_primary_metric_improvement_95ci_1000"] = {
        "development_test": [0.02, 0.08],
        "external_center": [0.02, 0.08],
    }
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = validate_formal_model_selection(
        tmp_path, _candidate_validation(), report_path, approval_path, CONTRACT
    )
    assert result["status"] == "BLOCKED"
    assert any("P7 缺少真实穿戴数据" in error for error in result["errors"])


def test_unsigned_or_incomplete_selection_policy_is_rejected(tmp_path: Path) -> None:
    approval_path, approval = _write_approval(tmp_path)
    approval["approved"] = False
    approval["signed_by"] = ""
    approval["task_policies"]["ht"].pop("maximum_missingness_roc_auc_drop")
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    report_path, _ = _write_report(tmp_path, approval_path)

    result = validate_formal_model_selection(
        tmp_path, _candidate_validation(), report_path, approval_path, CONTRACT
    )
    assert result["status"] == "BLOCKED"
    assert any("尚未经批准" in error for error in result["errors"])
    assert any("缺少字段: signed_by" in error for error in result["errors"])
    assert any("maximum_missingness_roc_auc_drop" in error for error in result["errors"])


def test_selection_report_cannot_rewrite_verified_baseline_metrics(tmp_path: Path) -> None:
    approval_path, _ = _write_approval(tmp_path)
    report_path, report = _write_report(tmp_path, approval_path)
    report["tasks"]["ht"]["baseline"]["development_test"]["pr_auc"] = 0.99
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = validate_formal_model_selection(
        tmp_path, _candidate_validation(), report_path, approval_path, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert any("基线指标与已复验候选快照不一致" in error for error in result["errors"])


def test_selection_report_must_bind_verified_candidate_manifest_hash(tmp_path: Path) -> None:
    approval_path, _ = _write_approval(tmp_path)
    report_path, report = _write_report(tmp_path, approval_path)
    report["candidate_manifest_sha256"] = "b" * 64
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = validate_formal_model_selection(
        tmp_path, _candidate_validation(), report_path, approval_path, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert any("manifest 的 SHA256" in error for error in result["errors"])
