from __future__ import annotations

import hashlib
import json
from pathlib import Path

from health_model.product_data_receipt import (
    EVIDENCE_REGISTRY_PATH,
    RECEIPT_CONTRACT,
    RECEIPT_PATH,
    verify_product_data_receipt,
)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture(root: Path) -> tuple[Path, Path, Path, Path]:
    evidence_root = root / "docs" / "compliance" / "data_rights_evidence"
    data_root = root / "data" / "external"
    evidence_root.mkdir(parents=True)
    data_root.mkdir(parents=True)
    development = data_root / "development.csv"
    independent = data_root / "independent.csv"
    development.write_text("person_id\nSOFTWARE-TEST-DEV\n", encoding="utf-8")
    independent.write_text("person_id\nSOFTWARE-TEST-IND\n", encoding="utf-8")
    manifest = evidence_root / "product_data_manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "datasets": [
                    {
                        "path": development.relative_to(root).as_posix(),
                        "sha256": _hash(development),
                        "role": "development",
                    },
                    {
                        "path": independent.relative_to(root).as_posix(),
                        "sha256": _hash(independent),
                        "role": "independent_validation",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    rights = evidence_root / "rights_contract.md"
    dictionary = evidence_root / "supplier_data_dictionary.md"
    labels = evidence_root / "supplier_label_definition.md"
    deidentification = evidence_root / "deidentification_review.md"
    for path in [rights, dictionary, labels, deidentification]:
        path.write_text("SOFTWARE TEST ONLY\n", encoding="utf-8")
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
                        "covers_dataset_ids": ["software-dev-v1", "software-independent-v1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    support = {
        "data_dictionary": {
            "path": dictionary.relative_to(root).as_posix(),
            "sha256": _hash(dictionary),
        },
        "label_definition": {
            "path": labels.relative_to(root).as_posix(),
            "sha256": _hash(labels),
        },
        "deidentification_record": {
            "path": deidentification.relative_to(root).as_posix(),
            "sha256": _hash(deidentification),
        },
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
                        "dataset_id": "software-dev-v1",
                        "dataset_version": "v1",
                        "path": development.relative_to(root).as_posix(),
                        "sha256": _hash(development),
                        "role": "development",
                        "source_organization": "SOFTWARE-TEST-ONLY",
                        "acquisition_route": "hospital_or_exam_center",
                        "source_period_start": "2025-01-01",
                        "source_period_end": "2025-12-31",
                        "rights_evidence_ids": ["SOFTWARE-TEST-RIGHTS"],
                        **support,
                    },
                    {
                        "dataset_id": "software-independent-v1",
                        "dataset_version": "v1",
                        "path": independent.relative_to(root).as_posix(),
                        "sha256": _hash(independent),
                        "role": "independent_validation",
                        "source_organization": "SOFTWARE-TEST-ONLY-2",
                        "acquisition_route": "commercial_license",
                        "source_period_start": "2024-01-01",
                        "source_period_end": "2024-12-31",
                        "rights_evidence_ids": ["SOFTWARE-TEST-RIGHTS"],
                        **support,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return manifest, registry, receipt, rights


def test_receipt_binds_each_dataset_to_current_rights_evidence(tmp_path: Path) -> None:
    manifest, registry, receipt, _rights = _fixture(tmp_path)
    verified = verify_product_data_receipt(
        tmp_path,
        manifest,
        registry,
        receipt,
        RECEIPT_CONTRACT,
    )
    assert verified["status"] == "PASS", verified
    assert verified["product_data_analysis_allowed"] is True
    assert verified["product_training_allowed"] is False
    assert verified["contains_raw_values"] is False


def test_receipt_rejects_rights_evidence_tampering(tmp_path: Path) -> None:
    manifest, registry, receipt, rights = _fixture(tmp_path)
    rights.write_text("TAMPERED SOFTWARE TEST\n", encoding="utf-8")
    verified = verify_product_data_receipt(tmp_path, manifest, registry, receipt)
    assert verified["status"] == "BLOCKED"
    assert any("hash 不匹配" in error for error in verified["errors"])


def test_receipt_rejects_evidence_that_does_not_cover_dataset(tmp_path: Path) -> None:
    manifest, registry, receipt, _rights = _fixture(tmp_path)
    payload = json.loads(registry.read_text(encoding="utf-8"))
    payload["documents"][0]["covers_dataset_ids"] = ["software-dev-v1"]
    registry.write_text(json.dumps(payload), encoding="utf-8")
    verified = verify_product_data_receipt(tmp_path, manifest, registry, receipt)
    assert verified["status"] == "BLOCKED"
    assert any("未明确覆盖该数据集" in error for error in verified["errors"])
