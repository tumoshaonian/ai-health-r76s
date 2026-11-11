from __future__ import annotations

import hashlib
import json
from pathlib import Path

import scripts.validate_annotations as annotation_validator
from scripts.validate_annotations import validate_annotation_manifest


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _authorized_unit_test_fixture(
    root: Path,
    *,
    truth_source: str = "human_verified_initial_draft",
    reviewer_id: str = "reviewer-fixture",
    split: str = "development",
    independent_truth_sealed: bool = False,
    used_for_tuning: bool = True,
) -> tuple[Path, Path]:
    root.mkdir()
    report = root / "report.png"
    report.write_bytes(b"UNIT_TEST_ONLY_NOT_A_REAL_REPORT")
    report_hash = _hash(report)
    entity_hash = hashlib.sha256(b"unit-test-entity").hexdigest()
    source_group_hash = hashlib.sha256(b"unit-test-source-group").hexdigest()
    annotation = root / "annotation.json"
    _write_json(
        annotation,
        {
            "schema_version": "1.0.0",
            "annotation_version": "unit-test-v1",
            "report_sha256": report_hash,
            "report_metadata": {
                "report_date": "2026-01-01",
                "report_type": "laboratory_table",
                "image_quality": "unit_test_fixture",
                "occluded": False,
                "manual_alteration": False,
                "uncertain": False,
            },
            "pages": [
                {
                    "page_number": 1,
                    "lines": [
                        {
                            "line_number": 1,
                            "bbox": [10, 10, 200, 40],
                            "transcription": "空腹血糖",
                            "truth_source": truth_source,
                            "table_row": 1,
                            "table_column": 1,
                            "indicators": [
                                {
                                    "standard_name": "fasting_glucose",
                                    "value": 6.8,
                                    "unit": "mmol/L",
                                    "reference_range": "3.9-6.1",
                                    "high_low_flag": "high",
                                    "decimal_point_verified": True,
                                    "negative_sign_verified": True,
                                    "unit_verified": True,
                                    "reference_range_verified": True,
                                    "uncertain": False,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
    )
    split_manifest = root / "split.json"
    _write_json(
        split_manifest,
        {
            "records": [
                {
                    "report_sha256": report_hash,
                    "entity_pseudonym_hash": entity_hash,
                    "source_group_hash": source_group_hash,
                    "split": split,
                }
            ]
        },
    )
    manifest = root / "annotation_manifest.json"
    _write_json(
        manifest,
        {
            "schema_version": "1.0.0",
            "dataset_id": "UNIT-TEST-ONLY-NOT-AUTHORIZATION",
            "annotation_version": "unit-test-v1",
            "review_policy": {"mode": "dual_review_all"},
            "records": [
                {
                    "report_path": report.name,
                    "report_sha256": report_hash,
                    "annotation_path": annotation.name,
                    "annotation_sha256": _hash(annotation),
                    "split": split,
                    "entity_pseudonym_hash": entity_hash,
                    "source_group_hash": source_group_hash,
                    "annotator_id": "annotator-fixture",
                    "annotated_at": "2026-01-02T00:00:00+00:00",
                    "reviewer_id": reviewer_id,
                    "reviewed_at": "2026-01-03T00:00:00+00:00",
                    "conflict_state": "no_conflict",
                    "independent_truth_sealed": independent_truth_sealed,
                    "used_for_tuning": used_for_tuning,
                }
            ],
        },
    )
    receipt = root / "receipt.json"
    approval = {
        "name": "UNIT_TEST_ONLY",
        "role": "fixture",
        "approved_at": "2026-01-01T00:00:00+00:00",
        "evidence_reference": "UNIT_TEST_ONLY_NOT_AUTHORIZATION",
    }
    _write_json(
        receipt,
        {
            "schema_version": "1.0.0",
            "dataset_id": "UNIT-TEST-ONLY-NOT-AUTHORIZATION",
            "provider": "UNIT_TEST_ONLY",
            "report_types": ["laboratory_table"],
            "institution_scope": ["UNIT_TEST_ONLY"],
            "date_range": {"start": "2026-01-01", "end": "2026-01-01"},
            "sample_count": 1,
            "files": [{"path": report.name, "sha256": report_hash}],
            "annotation_files": [
                {"path": annotation.name, "sha256": _hash(annotation)},
                {"path": manifest.name, "sha256": _hash(manifest)},
            ],
            "deidentified": True,
            "synthetic": False,
            "source_classification": "direct_authorized_provider",
            "commercial_product_development_allowed": True,
            "training_or_finetuning_allowed": True,
            "validation_allowed": True,
            "derivative_model_deployment_allowed": True,
            "model_weight_retention_allowed": True,
            "data_retention_and_deletion": "UNIT_TEST_ONLY",
            "geographic_and_purpose_restrictions": "UNIT_TEST_ONLY",
            "legal_or_responsible_approval": approval,
            "medical_or_business_approval": approval,
            "split_manifest": split_manifest.name,
            "independent_validation_frozen": True,
        },
    )
    return receipt, manifest


def test_valid_human_verified_hash_bound_annotation_fixture_passes(tmp_path: Path) -> None:
    receipt, manifest = _authorized_unit_test_fixture(tmp_path / "dataset")
    result = validate_annotation_manifest(receipt, manifest)
    assert result["valid"] is True
    assert result["formal_annotation_quality_evidence"] is True
    assert result["report_count"] == 1
    assert result["indicator_count"] == 1
    serialized = json.dumps(result, ensure_ascii=False)
    assert "空腹血糖" not in serialized
    assert "6.8" not in serialized


def test_unreviewed_ocr_truth_and_same_reviewer_fail_closed(tmp_path: Path) -> None:
    receipt, manifest = _authorized_unit_test_fixture(
        tmp_path / "dataset",
        truth_source="ocr_unreviewed",
        reviewer_id="annotator-fixture",
    )
    result = validate_annotation_manifest(receipt, manifest)
    assert result["valid"] is False
    assert any("unreviewed_ocr_truth_forbidden" in error for error in result["errors"])
    assert any("annotator_reviewer_must_differ" in error for error in result["errors"])


def test_independent_truth_must_be_sealed_and_never_used_for_tuning(tmp_path: Path) -> None:
    receipt, manifest = _authorized_unit_test_fixture(
        tmp_path / "dataset",
        split="independent_validation",
        independent_truth_sealed=False,
        used_for_tuning=True,
    )
    result = validate_annotation_manifest(receipt, manifest)
    assert result["valid"] is False
    assert any("independent_truth_not_sealed" in error for error in result["errors"])
    assert any("independent_truth_used_for_tuning" in error for error in result["errors"])


def test_invalid_dataset_receipt_blocks_annotation_validation(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    receipt = dataset / "receipt.json"
    manifest = dataset / "annotation_manifest.json"
    _write_json(receipt, {"schema_version": "1.0.0", "dataset_id": "CHARLS"})
    _write_json(manifest, {"schema_version": "1.0.0"})
    result = validate_annotation_manifest(receipt, manifest)
    assert result["valid"] is False
    assert result["errors"] == ["dataset_receipt_invalid"]
    assert "permanently_excluded_dataset_CHARLS" in result["receipt_errors"]


def test_discovery_reports_missing_authorized_receipt_without_creating_data(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "data" / "external").mkdir(parents=True)
    monkeypatch.setattr(annotation_validator, "ROOT", tmp_path)
    receipt, manifest, errors = annotation_validator.discover_annotation_gate_inputs()
    assert receipt is None
    assert manifest is None
    assert errors == ["no_authorized_dataset_receipt"]
