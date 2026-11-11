from __future__ import annotations

import hashlib
import json
from pathlib import Path

from health_ocr.evidence_registry import (
    acceptance_evidence_keys,
    validate_evidence_registry,
)

ROOT = Path(__file__).resolve().parents[1]


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _registry(root: Path, evidence_path: Path, *, key: str = "supported_scope_freeze") -> Path:
    relative = evidence_path.relative_to(root).as_posix()
    registry = root / "state" / "evidence_registry.json"
    _write_json(
        registry,
        {
            "schema_version": "1.0.0",
            "candidate_id": "UNIT-TEST-CANDIDATE",
            "candidate_sha256": hashlib.sha256(b"UNIT_TEST_ONLY").hexdigest(),
            "candidate_frozen_at": "2026-01-01T00:00:00+00:00",
            "entries": {
                key: {
                    "path": relative,
                    "sha256": _sha256(evidence_path),
                    "status": "PASS",
                    "scope": "formal_product_unit_test_fixture",
                    "formal_product_evidence": True,
                    "approved_by": [
                        {
                            "name": "UNIT_TEST_ONLY",
                            "role": "technical",
                            "approved_at": "2026-01-01T00:00:00+00:00",
                            "evidence_reference": "UNIT_TEST_ONLY_NOT_AN_APPROVAL",
                        }
                    ],
                }
            },
        },
    )
    return registry


def _validate(root: Path, registry: Path, key: str) -> dict[str, object]:
    return validate_evidence_registry(
        {key},
        root=root,
        registry_path=registry,
        schema_path=ROOT / "configs" / "evidence_registry.schema.json",
        contract_path=ROOT / "configs" / "product_acceptance_contract.json",
    )


def test_hash_bound_formal_fixture_is_structurally_valid_only(tmp_path: Path) -> None:
    evidence = tmp_path / "reports" / "scope.json"
    _write_json(evidence, {"scope": "UNIT_TEST_ONLY"})
    result = _validate(tmp_path, _registry(tmp_path, evidence), "supported_scope_freeze")
    assert result["structurally_valid"] is True
    assert result["formal_product_acceptance_evidence"] is False


def test_registry_rejects_evidence_tampering(tmp_path: Path) -> None:
    evidence = tmp_path / "reports" / "scope.json"
    _write_json(evidence, {"scope": "UNIT_TEST_ONLY"})
    registry = _registry(tmp_path, evidence)
    evidence.write_text("TAMPERED\n", encoding="utf-8")
    result = _validate(tmp_path, registry, "supported_scope_freeze")
    assert result["structurally_valid"] is False
    assert "evidence:supported_scope_freeze:hash_mismatch" in result["errors"]


def test_registry_rejects_synthetic_or_outside_project_evidence(tmp_path: Path) -> None:
    synthetic = tmp_path / "data" / "synthetic" / "scope.json"
    _write_json(synthetic, {"scope": "UNIT_TEST_ONLY"})
    result = _validate(
        tmp_path,
        _registry(tmp_path, synthetic),
        "supported_scope_freeze",
    )
    assert result["structurally_valid"] is False
    assert "evidence:supported_scope_freeze:forbidden_evidence_path" in result["errors"]

    outside = tmp_path.parent / "outside-evidence.json"
    _write_json(outside, {"scope": "UNIT_TEST_ONLY"})
    registry = tmp_path / "state" / "outside-registry.json"
    _write_json(
        registry,
        {
            "schema_version": "1.0.0",
            "candidate_id": "UNIT-TEST-CANDIDATE",
            "candidate_sha256": hashlib.sha256(b"UNIT_TEST_ONLY").hexdigest(),
            "candidate_frozen_at": "2026-01-01T00:00:00+00:00",
            "entries": {
                "supported_scope_freeze": {
                    "path": "../outside-evidence.json",
                    "sha256": _sha256(outside),
                    "status": "PASS",
                    "scope": "formal_product_unit_test_fixture",
                    "formal_product_evidence": True,
                    "approved_by": [
                        {
                            "name": "UNIT_TEST_ONLY",
                            "role": "technical",
                            "approved_at": "2026-01-01T00:00:00+00:00",
                            "evidence_reference": "UNIT_TEST_ONLY",
                        }
                    ],
                }
            },
        },
    )
    result = _validate(tmp_path, registry, "supported_scope_freeze")
    assert result["structurally_valid"] is False
    assert "evidence:supported_scope_freeze:file_missing_or_unsafe" in result["errors"]


def test_data_dependent_evidence_cannot_disclaim_formal_data(tmp_path: Path) -> None:
    evidence = tmp_path / "reports" / "development-test.json"
    _write_json(
        evidence,
        {"formal_data_used": False, "product_acceptance_evidence": False},
    )
    registry = _registry(tmp_path, evidence, key="development_test")
    result = _validate(tmp_path, registry, "development_test")
    assert result["structurally_valid"] is False
    assert "evidence:development_test:formal_data_not_used" in result["errors"]
    assert "evidence:development_test:explicitly_not_product_evidence" in result["errors"]


def test_missing_registry_fails_closed(tmp_path: Path) -> None:
    result = _validate(
        tmp_path,
        tmp_path / "state" / "missing.json",
        "supported_scope_freeze",
    )
    assert result["structurally_valid"] is False
    assert result["errors"] == ["evidence_registry_missing_or_invalid"]


def test_stage_requirements_avoid_circular_release_evidence() -> None:
    pre_onnx = acceptance_evidence_keys(stage="pre_onnx")
    pre_release = acceptance_evidence_keys(stage="pre_release")
    complete = acceptance_evidence_keys(stage="complete")
    assert "onnx_alignment" not in pre_onnx
    assert "rk3568_hardware_validation" not in pre_onnx
    assert "release_manifest" not in pre_release
    assert "onnx_alignment" in pre_release
    assert "release_manifest" in complete
    assert pre_onnx < pre_release < complete
