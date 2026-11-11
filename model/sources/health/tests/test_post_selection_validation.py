from __future__ import annotations

import hashlib
import json
from pathlib import Path

import onnx
from onnx import TensorProto, helper

from health_model.nhanes import LABELS
from health_model.post_selection_validation import (
    VALIDATION_SCOPE,
    validate_post_selection_evidence,
)
from health_model.product_api_smoke import run_product_candidate_api_smoke
from health_model.product_onnx import PRODUCT_ONNX_SCOPE

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTRACT = PROJECT_ROOT / "configs" / "post_selection_validation_contract.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_upstream(root: Path) -> dict:
    upstream = root / "upstream"
    upstream.mkdir(parents=True)
    paths = {}
    for name in ["selection_report", "selection_approval", "candidate_manifest"]:
        path = upstream / f"{name}.json"
        path.write_text(json.dumps({"software_test_only": name}), encoding="utf-8")
        paths[name] = path
    selected_models = {task: f"software-test-{task}" for task in LABELS}
    selected_checkpoints = {}
    for task in LABELS:
        checkpoint = root / "checkpoints" / "product_candidates" / "software-test" / f"{task}.pt"
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        checkpoint.write_bytes(f"SOFTWARE TEST CHECKPOINT {task}\n".encode())
        selected_checkpoints[task] = {
            "model_id": selected_models[task],
            "path": checkpoint.relative_to(root).as_posix(),
            "sha256": _sha256(checkpoint),
        }
    return {
        "status": "PASS",
        "formal_model_selection_complete": True,
        "product_model_complete": False,
        "selection_report": paths["selection_report"].relative_to(root).as_posix(),
        "selection_report_sha256": _sha256(paths["selection_report"]),
        "selection_approval": paths["selection_approval"].relative_to(root).as_posix(),
        "selection_approval_sha256": _sha256(paths["selection_approval"]),
        "candidate_manifest": paths["candidate_manifest"].relative_to(root).as_posix(),
        "candidate_manifest_sha256": _sha256(paths["candidate_manifest"]),
        "independent_validation_splits": ["external_center"],
        "selected_models": selected_models,
        "selected_checkpoints": selected_checkpoints,
        "errors": [],
    }


def _write_product_onnx(root: Path, selection: dict) -> dict:
    run_root = root / "deploy" / "product_candidates" / "onnx" / "software-test"
    run_root.mkdir(parents=True)
    models = {}
    for task in LABELS:
        onnx_path = run_root / f"{task}.onnx"
        features = ["age", "gender"]
        model = helper.make_model(
            helper.make_graph(
                [
                    helper.make_node(
                        "Constant",
                        [],
                        ["zero"],
                        value=helper.make_tensor("zero_value", TensorProto.FLOAT, [], [0.0]),
                    ),
                    helper.make_node("IsNaN", ["features"], ["nan_mask"]),
                    helper.make_node("Where", ["nan_mask", "zero", "features"], ["imputed"]),
                    helper.make_node("Sigmoid", ["imputed"], ["raw_probability"]),
                ],
                f"software-test-{task}",
                [helper.make_tensor_value_info("features", TensorProto.FLOAT, [None, 2])],
                [helper.make_tensor_value_info("raw_probability", TensorProto.FLOAT, [None, 2])],
            ),
            opset_imports=[helper.make_opsetid("", 18)],
        )
        metadata = {
            "scope": PRODUCT_ONNX_SCOPE,
            "candidate_only": "true",
            "product_model_complete": "false",
            "task": task,
            "selected_model_id": selection["selected_models"][task],
            "features_json": json.dumps(features),
            "platt_coefficient": "1.0",
            "platt_intercept": "0.0",
            "threshold": "0.5",
            "selection_report_sha256": selection["selection_report_sha256"],
            "selection_approval_sha256": selection["selection_approval_sha256"],
            "candidate_manifest_sha256": selection["candidate_manifest_sha256"],
        }
        for key, value in metadata.items():
            prop = model.metadata_props.add()
            prop.key = key
            prop.value = value
        onnx.checker.check_model(model)
        onnx.save(model, onnx_path)
        checkpoint = selection["selected_checkpoints"][task]
        models[task] = {
            "task": task,
            "selected_model_id": selection["selected_models"][task],
            "features": features,
            "checkpoint": checkpoint["path"],
            "checkpoint_sha256": checkpoint["sha256"],
            "onnx_file": onnx_path.relative_to(root).as_posix(),
            "onnx_sha256": _sha256(onnx_path),
            "checker": "PASS",
            "alignment_samples": 1200,
            "raw_max_abs_error": 0.000001,
            "calibrated_max_abs_error": 0.000001,
            "numeric_alignment": "PASS",
        }
    manifest = {
        "status": "PASS",
        "scope": PRODUCT_ONNX_SCOPE,
        "candidate_only": True,
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "selection_report_sha256": selection["selection_report_sha256"],
        "selection_approval_sha256": selection["selection_approval_sha256"],
        "candidate_manifest_sha256": selection["candidate_manifest_sha256"],
        "selected_models": selection["selected_models"],
        "models": models,
    }
    manifest_path = run_root / "model_manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return {
        "status": "PASS",
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "manifest": manifest_path.relative_to(root).as_posix(),
        "manifest_sha256": _sha256(manifest_path),
        "selected_models": selection["selected_models"],
        "models": models,
        "errors": [],
    }


def _write_api_smoke(root: Path, selection: dict, product_onnx: dict) -> dict:
    result = run_product_candidate_api_smoke(root, selection, product_onnx)
    assert result["status"] == "PASS", result
    return result


def _policy() -> dict:
    return {
        "minimum_roc_auc_lower_ci": 0.60,
        "minimum_pr_auc_lower_ci": 0.40,
        "minimum_sensitivity_lower_ci": 0.60,
        "minimum_specificity_lower_ci": 0.60,
        "maximum_brier_upper_ci": 0.25,
        "maximum_ece_upper_ci": 0.10,
        "maximum_subgroup_sensitivity_drop": 0.05,
        "maximum_missingness_roc_auc_drop": 0.05,
        "minimum_ood_rejection_rate": 0.80,
        "maximum_ood_false_accept_rate": 0.10,
        "maximum_onnx_abs_error": 0.00001,
        "minimum_onnx_alignment_samples": 1000,
    }


def _write_approval(root: Path) -> Path:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    approval = {
        "schema_version": contract["schema_version"],
        "scope": VALIDATION_SCOPE,
        "approved": True,
        "task_policies": {task: _policy() for task in LABELS},
        "signed_by": "SOFTWARE-TEST-ONLY",
        "role": "SOFTWARE-TEST-ONLY",
        "signed_at": "2026-01-01",
        "approval_id": "SOFTWARE-TEST-ONLY",
        "no_fabricated_data_authorization_or_metrics": True,
    }
    path = root / "post_selection_validation_approval.json"
    path.write_text(json.dumps(approval), encoding="utf-8")
    return path


def _artifact(root: Path, group: str, role: str) -> dict:
    path = root / "post_selection_evidence" / group / f"{role}.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("SOFTWARE TEST ONLY\n", encoding="utf-8")
    return {
        "role": role,
        "path": path.relative_to(root).as_posix(),
        "sha256": _sha256(path),
        "scope": VALIDATION_SCOPE,
        "post_selection_evidence": True,
        "product_evidence": False,
    }


def _metrics() -> dict:
    return {
        "roc_auc": 0.72,
        "pr_auc": 0.58,
        "sensitivity": 0.71,
        "specificity": 0.70,
        "brier": 0.20,
        "ece": 0.05,
        "n": 1200,
        "positive": 240,
    }


def _intervals() -> dict:
    return {
        "roc_auc": [0.68, 0.76],
        "pr_auc": [0.50, 0.65],
        "sensitivity": [0.67, 0.75],
        "specificity": [0.66, 0.74],
        "brier": [0.18, 0.22],
        "ece": [0.03, 0.07],
    }


def _write_report(
    root: Path,
    selection: dict,
    product_onnx: dict,
    api_smoke: dict,
    approval_path: Path,
) -> tuple[Path, dict]:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    tasks = {}
    for task in LABELS:
        onnx_model = product_onnx["models"][task]
        selected_checkpoint = selection["selected_checkpoints"][task]
        artifacts = []
        for role in contract["required_task_artifact_roles"]:
            if role == "selected_checkpoint":
                artifacts.append(
                    {
                        "role": role,
                        "path": selected_checkpoint["path"],
                        "sha256": selected_checkpoint["sha256"],
                        "scope": VALIDATION_SCOPE,
                        "post_selection_evidence": True,
                        "product_evidence": False,
                    }
                )
            elif role == "onnx_model":
                artifacts.append(
                    {
                        "role": role,
                        "path": onnx_model["onnx_file"],
                        "sha256": onnx_model["onnx_sha256"],
                        "scope": VALIDATION_SCOPE,
                        "post_selection_evidence": True,
                        "product_evidence": False,
                    }
                )
            else:
                artifacts.append(_artifact(root, task, role))
        tasks[task] = {
            "selected_model_id": selection["selected_models"][task],
            "independent_validation": {
                "external_center": {
                    "metrics": _metrics(),
                    "bootstrap_95ci_1000": _intervals(),
                }
            },
            "subgroup_max_sensitivity_drop": 0.02,
            "missingness_max_roc_auc_drop": 0.02,
            "ood_rejection": {"rejection_rate": 0.90, "false_accept_rate": 0.05},
            "onnx_alignment": {
                "checker_pass": True,
                "samples": onnx_model["alignment_samples"],
                "max_abs_error": max(
                    onnx_model["raw_max_abs_error"],
                    onnx_model["calibrated_max_abs_error"],
                ),
                "raw_max_abs_error": onnx_model["raw_max_abs_error"],
                "calibrated_max_abs_error": onnx_model["calibrated_max_abs_error"],
                "onnx_file": onnx_model["onnx_file"],
                "onnx_sha256": onnx_model["onnx_sha256"],
                "checkpoint_sha256": onnx_model["checkpoint_sha256"],
            },
            "explainability_review_pass": True,
            "medical_error_review_pass": True,
            "test_set_used_for_tuning": False,
            "artifacts": artifacts,
        }
    report = {
        "schema_version": contract["schema_version"],
        "scope": contract["scope"],
        "status": "PASS",
        "post_selection_validation_complete": True,
        "product_model_complete": False,
        "selection_report": selection["selection_report"],
        "selection_report_sha256": selection["selection_report_sha256"],
        "selection_approval": selection["selection_approval"],
        "selection_approval_sha256": selection["selection_approval_sha256"],
        "candidate_manifest": selection["candidate_manifest"],
        "candidate_manifest_sha256": selection["candidate_manifest_sha256"],
        "product_onnx_manifest": product_onnx["manifest"],
        "product_onnx_manifest_sha256": product_onnx["manifest_sha256"],
        "product_api_smoke_report": api_smoke["report"],
        "product_api_smoke_report_sha256": api_smoke["report_sha256"],
        "approval_sha256": _sha256(approval_path),
        "checks": {name: True for name in contract["required_checks"]},
        "tasks": tasks,
        "global_artifacts": [
            (
                {
                    "role": role,
                    "path": api_smoke["report"],
                    "sha256": api_smoke["report_sha256"],
                    "scope": VALIDATION_SCOPE,
                    "post_selection_evidence": True,
                    "product_evidence": False,
                }
                if role == "api_smoke_report"
                else _artifact(root, "global", role)
            )
            for role in contract["required_global_artifact_roles"]
        ],
        "validation_attestation": {
            "approved": True,
            "signed_by": "SOFTWARE-TEST-ONLY",
            "role": "SOFTWARE-TEST-ONLY",
            "signed_at": "2026-01-01",
            "approval_id": "SOFTWARE-TEST-ONLY",
            "no_fabricated_data_or_evidence": True,
        },
    }
    path = root / "post_selection_evidence_report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    return path, report


def test_post_selection_is_blocked_before_formal_selection(tmp_path: Path) -> None:
    result = validate_post_selection_evidence(
        tmp_path,
        {"status": "BLOCKED", "errors": ["SOFTWARE TEST BLOCK"]},
        {"status": "BLOCKED", "errors": ["SOFTWARE TEST BLOCK"]},
        {"status": "BLOCKED", "errors": ["SOFTWARE TEST BLOCK"]},
        tmp_path / "missing-report.json",
        tmp_path / "missing-approval.json",
        CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert result["post_selection_validation_complete"] is False
    assert result["product_model_complete"] is False


def test_complete_software_only_post_selection_structure_passes(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    api_smoke = _write_api_smoke(tmp_path, selection, product_onnx)
    approval = _write_approval(tmp_path)
    report, _ = _write_report(tmp_path, selection, product_onnx, api_smoke, approval)

    result = validate_post_selection_evidence(
        tmp_path, selection, product_onnx, api_smoke, report, approval, CONTRACT
    )

    assert result["status"] == "PASS"
    assert result["post_selection_validation_complete"] is True
    assert result["product_model_complete"] is False


def test_calibration_and_onnx_threshold_failures_are_rejected(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    api_smoke = _write_api_smoke(tmp_path, selection, product_onnx)
    approval = _write_approval(tmp_path)
    report_path, report = _write_report(tmp_path, selection, product_onnx, api_smoke, approval)
    item = report["tasks"]["ht"]
    item["independent_validation"]["external_center"]["bootstrap_95ci_1000"]["ece"] = [
        0.11,
        0.20,
    ]
    item["onnx_alignment"]["samples"] = 999
    item["onnx_alignment"]["max_abs_error"] = 0.01
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = validate_post_selection_evidence(
        tmp_path, selection, product_onnx, api_smoke, report_path, approval, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert any("ece CI 上界超过" in error for error in result["errors"])
    assert any("ONNX 对齐样本数不足" in error for error in result["errors"])
    assert any("ONNX 最大绝对误差超限" in error for error in result["errors"])


def test_upstream_selection_tampering_after_validation_is_rejected(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    api_smoke = _write_api_smoke(tmp_path, selection, product_onnx)
    approval = _write_approval(tmp_path)
    report, _ = _write_report(tmp_path, selection, product_onnx, api_smoke, approval)
    selection_report = tmp_path / selection["selection_report"]
    selection_report.write_text("TAMPERED SOFTWARE TEST\n", encoding="utf-8")

    result = validate_post_selection_evidence(
        tmp_path, selection, product_onnx, api_smoke, report, approval, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert any("选模后发生变化" in error for error in result["errors"])


def test_missing_product_onnx_candidate_is_rejected(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    approval = _write_approval(tmp_path)

    result = validate_post_selection_evidence(
        tmp_path,
        selection,
        {"status": "BLOCKED", "errors": ["SOFTWARE TEST MISSING ONNX"]},
        {"status": "BLOCKED", "errors": ["SOFTWARE TEST MISSING API"]},
        tmp_path / "missing-report.json",
        approval,
        CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert result["reason"] == "正式产品 ONNX 候选尚未通过"


def test_product_onnx_tampering_after_export_is_rejected(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    api_smoke = _write_api_smoke(tmp_path, selection, product_onnx)
    approval = _write_approval(tmp_path)
    report, _ = _write_report(tmp_path, selection, product_onnx, api_smoke, approval)
    onnx_path = tmp_path / product_onnx["models"]["ht"]["onnx_file"]
    onnx_path.write_bytes(b"TAMPERED SOFTWARE TEST\n")

    result = validate_post_selection_evidence(
        tmp_path, selection, product_onnx, api_smoke, report, approval, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert any("ONNX SHA256 不匹配" in error for error in result["errors"])


def test_report_cannot_swap_product_onnx_binding(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    api_smoke = _write_api_smoke(tmp_path, selection, product_onnx)
    approval = _write_approval(tmp_path)
    report_path, report = _write_report(tmp_path, selection, product_onnx, api_smoke, approval)
    report["tasks"]["ht"]["onnx_alignment"]["onnx_sha256"] = "0" * 64
    for artifact in report["tasks"]["ht"]["artifacts"]:
        if artifact["role"] == "onnx_model":
            artifact["path"] = product_onnx["models"]["dm"]["onnx_file"]
            artifact["sha256"] = product_onnx["models"]["dm"]["onnx_sha256"]
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = validate_post_selection_evidence(
        tmp_path, selection, product_onnx, api_smoke, report_path, approval, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert any("manifest 字段 onnx_sha256" in error for error in result["errors"])
    assert any("onnx_model artifact 未绑定" in error for error in result["errors"])


def test_missing_product_candidate_api_smoke_is_rejected(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    approval = _write_approval(tmp_path)

    result = validate_post_selection_evidence(
        tmp_path,
        selection,
        product_onnx,
        {"status": "BLOCKED", "errors": ["SOFTWARE TEST MISSING API"]},
        tmp_path / "missing-report.json",
        approval,
        CONTRACT,
    )

    assert result["status"] == "BLOCKED"
    assert result["reason"] == "正式产品候选 API 烟雾尚未通过"


def test_product_candidate_api_smoke_tampering_is_rejected(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    api_smoke = _write_api_smoke(tmp_path, selection, product_onnx)
    approval = _write_approval(tmp_path)
    report, _ = _write_report(tmp_path, selection, product_onnx, api_smoke, approval)
    api_report = tmp_path / api_smoke["report"]
    payload = json.loads(api_report.read_text(encoding="utf-8"))
    payload["checks"]["unknown_field_rejected"] = False
    api_report.write_text(json.dumps(payload), encoding="utf-8")

    result = validate_post_selection_evidence(
        tmp_path, selection, product_onnx, api_smoke, report, approval, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert result["reason"] == "正式产品候选 API 烟雾实时复验失败"


def test_post_selection_report_cannot_swap_api_smoke_binding(tmp_path: Path) -> None:
    selection = _write_upstream(tmp_path)
    product_onnx = _write_product_onnx(tmp_path, selection)
    api_smoke = _write_api_smoke(tmp_path, selection, product_onnx)
    approval = _write_approval(tmp_path)
    report_path, report = _write_report(tmp_path, selection, product_onnx, api_smoke, approval)
    report["product_api_smoke_report_sha256"] = "0" * 64
    for artifact in report["global_artifacts"]:
        if artifact["role"] == "api_smoke_report":
            artifact["sha256"] = "0" * 64
    report_path.write_text(json.dumps(report), encoding="utf-8")

    result = validate_post_selection_evidence(
        tmp_path, selection, product_onnx, api_smoke, report_path, approval, CONTRACT
    )

    assert result["status"] == "BLOCKED"
    assert any("API 烟雾报告 SHA256" in error for error in result["errors"])
    assert any("global.api_smoke_report artifact" in error for error in result["errors"])
