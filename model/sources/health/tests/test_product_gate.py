import json
from pathlib import Path

from scripts import verify_product_data_gate
from scripts.verify_product_data_gate import verify
from tests.test_product_candidate import _hash, _receipt_gate, _sample_size_gate, _write_manifest


def test_product_gate_is_blocked_without_real_evidence() -> None:
    result = verify()
    assert result["status"] == "BLOCKED"
    assert result["product_training_allowed"] is False
    assert result["errors"]


def test_health_csv_is_not_parsed_before_rights_and_receipt_pass(monkeypatch) -> None:
    def forbidden_read(*_args, **_kwargs):
        raise AssertionError("formal health CSV must not be parsed before authorization")

    monkeypatch.setattr(
        verify_product_data_gate,
        "validate_registered_product_data",
        forbidden_read,
    )
    result = verify_product_data_gate.verify_pre_sample_size()
    assert result["status"] == "BLOCKED"
    assert result["product_data_analysis_allowed"] is False
    assert result["machine_data_validation"]["status"] == "BLOCKED"
    assert any("未解析正式健康数据内容" in error for error in result["machine_data_validation"]["errors"])


def test_full_data_gate_passes_only_with_bound_receipt_quality_and_sample_approval(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_manifest = _write_manifest(tmp_path)
    evidence_root = tmp_path / "docs" / "compliance" / "data_rights_evidence"
    evidence_root.mkdir(parents=True, exist_ok=True)
    manifest = evidence_root / "product_data_manifest.json"
    source_manifest.replace(manifest)
    receipt_gate = _receipt_gate(tmp_path, manifest)
    assert receipt_gate["status"] == "PASS", receipt_gate
    sample_gate = _sample_size_gate(tmp_path, manifest)
    assert sample_gate["status"] == "PASS", sample_gate

    registry = evidence_root / "evidence_registry.json"
    registry_payload = json.loads(registry.read_text(encoding="utf-8"))
    registry_payload["legal_approval"] = {
        "approved": True,
        "signed_by": "SOFTWARE-TEST-ONLY",
        "role": "SOFTWARE-TEST-ONLY",
        "signed_at": "2026-01-01",
        "approval_id": "SOFTWARE-TEST-ONLY",
    }
    registry_payload["rights"] = {right: True for right in verify_product_data_gate.RIGHTS}
    registry.write_text(json.dumps(registry_payload), encoding="utf-8")
    receipt = evidence_root / "product_data_receipt.json"
    quality = evidence_root / "product_data_quality_gate.json"
    quality.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "scope": verify_product_data_gate.QUALITY_SCOPE,
                "status": "PASS",
                "product_data_manifest": manifest.relative_to(tmp_path).as_posix(),
                "product_data_manifest_sha256": _hash(manifest),
                "product_data_receipt": receipt.relative_to(tmp_path).as_posix(),
                "product_data_receipt_sha256": _hash(receipt),
                "checks": {
                    "deidentified": True,
                    "dictionary_complete": True,
                    "label_sources_complete": True,
                    "units_and_ranges_pass": True,
                    "stable_person_id": True,
                    "person_level_split_possible": True,
                    "target_population_coverage_reviewed": True,
                    "medical_review_complete": True,
                },
                "approval": {
                    "approved": True,
                    "signed_by": "SOFTWARE-TEST-ONLY",
                    "role": "SOFTWARE-TEST-ONLY",
                    "signed_at": "2026-01-01",
                    "approval_id": "SOFTWARE-TEST-ONLY",
                },
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(verify_product_data_gate, "ROOT", tmp_path)
    monkeypatch.setattr(verify_product_data_gate, "EVIDENCE_DIR", evidence_root)
    monkeypatch.setattr(verify_product_data_gate, "REGISTRY", registry)
    monkeypatch.setattr(verify_product_data_gate, "DATA_MANIFEST", manifest)
    monkeypatch.setattr(verify_product_data_gate, "QUALITY_GATE", quality)
    monkeypatch.setattr(verify_product_data_gate, "RECEIPT", receipt)

    result = verify_product_data_gate.verify()
    assert result["status"] == "PASS", result
    assert result["product_training_allowed"] is True
    assert result["receipt_gate"]["status"] == "PASS"
    assert result["sample_size_gate"]["status"] == "PASS"
