from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from health_ocr.evidence_registry import (
    acceptance_evidence_keys,
    validate_evidence_registry,
)
from health_ocr.rknn_calibration import validate_rknn_calibration_manifest

ROOT = Path(__file__).resolve().parents[2]


def load_release_inputs() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    state = json.loads((ROOT / "state" / "loop_state.json").read_text(encoding="utf-8"))
    contract = json.loads(
        (ROOT / "configs" / "product_acceptance_contract.json").read_text(encoding="utf-8")
    )
    registry = json.loads(
        (ROOT / "configs" / "model_registry.json").read_text(encoding="utf-8")
    )
    return state, contract, registry


def product_candidate_gate_errors(
    state: dict[str, Any],
    contract: dict[str, Any],
    registry: dict[str, Any],
) -> list[str]:
    statuses = state["statuses"]
    required_statuses = {
        "real_product_data_ready": "PASS",
        "annotation_quality_ready": "PASS",
        "formal_training_complete": True,
        "development_test_complete": True,
        "independent_validation_complete": True,
        "privacy_review_complete": True,
        "security_review_complete": True,
        "human_confirmation_complete": True,
        "health_model_integration_complete": True,
    }
    errors = [
        f"status_not_passed:{name}"
        for name, expected in required_statuses.items()
        if statuses.get(name) != expected
    ]
    if not registry.get("product_model_frozen"):
        errors.append("product_model_not_frozen")
    if not registry.get("product_candidates"):
        errors.append("no_product_candidate_registered")
    if not contract.get("product_owner_approved_threshold"):
        errors.append("product_owner_threshold_not_approved")
    if not contract.get("medical_or_domain_owner_approved_threshold"):
        errors.append("medical_or_domain_threshold_not_approved")
    return errors


def onnx_gate_errors() -> list[str]:
    errors = product_candidate_gate_errors(*load_release_inputs())
    validation = validate_evidence_registry(acceptance_evidence_keys(stage="pre_onnx"))
    if validation["structurally_valid"] is not True:
        errors.append("pre_onnx_evidence_registry_invalid")
    return sorted(set(errors))


def rknn_gate_errors() -> list[str]:
    state, _, _ = load_release_inputs()
    errors = []
    if state["statuses"].get("product_onnx_complete") is not True:
        errors.append("product_onnx_not_complete")
    calibration = ROOT / "data" / "processed" / "rknn_calibration_receipt.json"
    if not calibration.is_file():
        errors.append("authorized_real_rknn_calibration_receipt_missing")
    elif validate_rknn_calibration_manifest(calibration)["valid"] is not True:
        errors.append("authorized_real_rknn_calibration_receipt_invalid")
    return errors


def final_acceptance_errors() -> list[str]:
    state, contract, registry = load_release_inputs()
    statuses = state["statuses"]
    errors = product_candidate_gate_errors(state, contract, registry)
    final_true = (
        "product_onnx_complete",
        "product_rknn_complete",
        "rk3568_validation_complete",
    )
    errors.extend(
        f"status_not_passed:{name}" for name in final_true if statuses.get(name) is not True
    )
    approvals = contract.get("named_final_approvals")
    required_roles = {"medical", "product", "privacy", "security", "technical"}
    if not isinstance(approvals, dict) or not required_roles.issubset(approvals):
        errors.append("named_final_approvals_incomplete")
    if not (ROOT / "reports" / "rk3568_validation.json").is_file():
        errors.append("rk3568_real_device_report_missing")
    validation = validate_evidence_registry(acceptance_evidence_keys(stage="pre_release"))
    if validation["structurally_valid"] is not True:
        errors.append("pre_release_evidence_registry_invalid")
    return sorted(set(errors))
