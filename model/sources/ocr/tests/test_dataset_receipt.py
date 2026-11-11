from __future__ import annotations

import hashlib
import json
from pathlib import Path

from scripts.validate_dataset_receipt import validate_and_quarantine, validate_receipt


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_charls_is_permanently_rejected_and_quarantined(tmp_path: Path) -> None:
    external = tmp_path / "external"
    dataset = external / "forbidden"
    quarantine = tmp_path / "quarantine"
    dataset.mkdir(parents=True)
    receipt = dataset / "receipt.json"
    receipt.write_text(
        json.dumps({"schema_version": "1.0.0", "dataset_id": "CHARLS"}),
        encoding="utf-8",
    )
    result = validate_and_quarantine(
        receipt,
        external_root=external,
        quarantine_root=quarantine,
    )
    assert result["valid"] is False
    assert "permanently_excluded_dataset_CHARLS" in result["errors"]
    assert not dataset.exists()
    assert Path(result["quarantined_to"]).is_dir()


def test_missing_commercial_rights_fail_closed(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    report = dataset / "report.png"
    report.write_bytes(b"not-real-test-fixture")
    split = dataset / "split.json"
    split.write_text(json.dumps({"records": []}), encoding="utf-8")
    receipt = dataset / "receipt.json"
    receipt.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "dataset_id": "authorized-example",
                "provider": "fixture-provider",
                "report_types": ["laboratory"],
                "institution_scope": ["fixture-institution"],
                "date_range": {"start": "2025-01-01", "end": "2025-01-02"},
                "sample_count": 1,
                "files": [{"path": "report.png", "sha256": _hash(report.read_bytes())}],
                "annotation_files": [],
                "deidentified": True,
                "synthetic": False,
                "source_classification": "direct_authorized_provider",
                "commercial_product_development_allowed": False,
                "training_or_finetuning_allowed": True,
                "validation_allowed": True,
                "derivative_model_deployment_allowed": True,
                "model_weight_retention_allowed": True,
                "data_retention_and_deletion": "fixture",
                "geographic_and_purpose_restrictions": "fixture",
                "legal_or_responsible_approval": {},
                "medical_or_business_approval": {},
                "split_manifest": "split.json",
                "independent_validation_frozen": True,
            }
        ),
        encoding="utf-8",
    )
    result = validate_receipt(receipt)
    assert result["valid"] is False
    assert "right_not_granted_commercial_product_development_allowed" in result["errors"]
    assert "annotation_files_missing_or_empty" in result["errors"]
