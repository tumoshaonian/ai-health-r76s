from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "configs" / "rknn_calibration_manifest.schema.json"
DEFAULT_MANIFEST = ROOT / "data" / "processed" / "rknn_calibration_receipt.json"
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,128}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("json_root_must_be_object")
    return value


def _safe_file(root: Path, value: object) -> Path | None:
    resolved_root = root.resolve()
    candidate = (resolved_root / Path(str(value))).resolve()
    if resolved_root not in candidate.parents or not candidate.is_file():
        return None
    return candidate


def _valid_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def validate_rknn_calibration_manifest(
    manifest_path: Path = DEFAULT_MANIFEST,
    *,
    root: Path = ROOT,
    schema_path: Path = SCHEMA_PATH,
) -> dict[str, Any]:
    errors: list[str] = []
    safe_manifest = _safe_file(root, manifest_path)
    if safe_manifest is None:
        return {
            "valid": False,
            "errors": ["rknn_calibration_manifest_missing_or_unsafe"],
            "formal_product_acceptance_evidence": False,
        }
    try:
        schema = _load_object(schema_path)
        manifest = _load_object(safe_manifest)
    except (OSError, ValueError, json.JSONDecodeError):
        return {
            "valid": False,
            "errors": ["rknn_calibration_manifest_or_schema_invalid"],
            "formal_product_acceptance_evidence": False,
        }
    required = schema.get("required_fields")
    if not isinstance(required, list) or any(field not in manifest for field in required):
        errors.append("rknn_calibration_required_fields_missing")
    if manifest.get("schema_version") != schema.get("schema_version"):
        errors.append("rknn_calibration_schema_unsupported")
    if manifest.get("formal_data_used") is not True:
        errors.append("rknn_calibration_formal_data_not_declared")
    if manifest.get("synthetic") is not False:
        errors.append("rknn_calibration_synthetic_forbidden")
    if manifest.get("product_acceptance_evidence") is not True:
        errors.append("rknn_calibration_not_product_evidence")
    if not str(manifest.get("selection_method", "")).strip():
        errors.append("rknn_calibration_selection_method_missing")

    receipt_path = _safe_file(root, manifest.get("dataset_receipt_path"))
    receipt: dict[str, Any] = {}
    receipt_validation: dict[str, Any] = {"valid": False}
    if receipt_path is None:
        errors.append("rknn_dataset_receipt_missing_or_unsafe")
    else:
        external_root = (root.resolve() / "data" / "external").resolve()
        if external_root not in receipt_path.parents:
            errors.append("rknn_dataset_receipt_outside_external_data")
        expected_receipt_hash = str(manifest.get("dataset_receipt_sha256", ""))
        if (
            not SHA256_PATTERN.fullmatch(expected_receipt_hash)
            or _sha256(receipt_path) != expected_receipt_hash
        ):
            errors.append("rknn_dataset_receipt_hash_mismatch")
        try:
            receipt = _load_object(receipt_path)
            from scripts.validate_dataset_receipt import validate_receipt

            receipt_validation = validate_receipt(receipt_path)
        except (ImportError, OSError, ValueError, json.JSONDecodeError):
            errors.append("rknn_dataset_receipt_validation_failed")
        else:
            if receipt_validation.get("valid") is not True:
                errors.append("rknn_dataset_receipt_invalid")
            if manifest.get("dataset_id") != receipt.get("dataset_id"):
                errors.append("rknn_dataset_id_mismatch")

    onnx_path = _safe_file(root, manifest.get("onnx_path"))
    if onnx_path is None:
        errors.append("rknn_source_onnx_missing_or_unsafe")
    else:
        expected_onnx_hash = str(manifest.get("onnx_sha256", ""))
        if (
            not SHA256_PATTERN.fullmatch(expected_onnx_hash)
            or _sha256(onnx_path) != expected_onnx_hash
        ):
            errors.append("rknn_source_onnx_hash_mismatch")
        allowed_onnx_root = (root.resolve() / "deploy" / "onnx").resolve()
        if allowed_onnx_root not in onnx_path.parents:
            errors.append("rknn_source_onnx_outside_deploy_directory")

    preprocessing = _safe_file(root, manifest.get("preprocessing_config_path"))
    if preprocessing is None:
        errors.append("rknn_preprocessing_config_missing_or_unsafe")
    else:
        expected_preprocessing_hash = str(manifest.get("preprocessing_config_sha256", ""))
        if (
            not SHA256_PATTERN.fullmatch(expected_preprocessing_hash)
            or _sha256(preprocessing) != expected_preprocessing_hash
        ):
            errors.append("rknn_preprocessing_config_hash_mismatch")

    source_splits: dict[str, str] = {}
    if receipt_path is not None and receipt:
        split_path = _safe_file(receipt_path.parent, receipt.get("split_manifest"))
        if split_path is None:
            errors.append("rknn_source_split_manifest_missing")
        else:
            try:
                split_records = _load_object(split_path).get("records", [])
            except (OSError, ValueError, json.JSONDecodeError):
                errors.append("rknn_source_split_manifest_invalid")
            else:
                if not isinstance(split_records, list):
                    errors.append("rknn_source_split_manifest_invalid")
                else:
                    for record in split_records:
                        if isinstance(record, dict):
                            source_splits[str(record.get("report_sha256", ""))] = str(
                                record.get("split", "")
                            )

    samples = manifest.get("samples")
    if not isinstance(samples, list) or not samples:
        samples = []
        errors.append("rknn_calibration_samples_missing")
    sample_count = manifest.get("sample_count")
    approved_minimum = manifest.get("approved_minimum_sample_count")
    if (
        not isinstance(sample_count, int)
        or not isinstance(approved_minimum, int)
        or approved_minimum < 1
        or sample_count != len(samples)
        or sample_count < approved_minimum
    ):
        errors.append("rknn_calibration_sample_count_invalid")
    allowed_extensions = set(schema.get("allowed_sample_extensions", []))
    maximum_sample_bytes = int(schema.get("maximum_sample_bytes", 0))
    calibration_root = (root.resolve() / "data" / "processed" / "rknn_calibration").resolve()
    seen_ids: set[str] = set()
    seen_paths: set[Path] = set()
    for record in samples:
        if not isinstance(record, dict):
            errors.append("rknn_calibration_sample_record_invalid")
            continue
        sample_id = str(record.get("sample_id", ""))
        prefix = f"rknn_sample:{sample_id}:"
        if not SAFE_ID_PATTERN.fullmatch(sample_id) or sample_id in seen_ids:
            errors.append(prefix + "id_invalid_or_duplicate")
        seen_ids.add(sample_id)
        sample_path = _safe_file(root, record.get("path"))
        if sample_path is None:
            errors.append(prefix + "file_missing_or_unsafe")
            continue
        if calibration_root not in sample_path.parents:
            errors.append(prefix + "outside_calibration_directory")
        if sample_path in seen_paths:
            errors.append(prefix + "path_duplicate")
        seen_paths.add(sample_path)
        if sample_path.suffix.lower() not in allowed_extensions:
            errors.append(prefix + "extension_forbidden")
        expected_hash = str(record.get("sha256", ""))
        if (
            maximum_sample_bytes <= 0
            or sample_path.stat().st_size > maximum_sample_bytes
            or not SHA256_PATTERN.fullmatch(expected_hash)
            or _sha256(sample_path) != expected_hash
        ):
            errors.append(prefix + "size_or_hash_invalid")
        source_hash = str(record.get("source_report_sha256", ""))
        if (
            not SHA256_PATTERN.fullmatch(source_hash)
            or source_splits.get(source_hash) != "development"
        ):
            errors.append(prefix + "source_not_in_development_split")

    approvals = manifest.get("approved_by")
    required_roles = set(schema.get("required_approval_roles", []))
    approval_roles: set[str] = set()
    if not isinstance(approvals, list) or not approvals:
        errors.append("rknn_calibration_approvals_missing")
    else:
        required_approval_fields = set(schema.get("required_approval_fields", []))
        for approval in approvals:
            if (
                not isinstance(approval, dict)
                or not required_approval_fields.issubset(approval)
                or not _valid_timestamp(approval.get("approved_at"))
                or any(
                    not isinstance(approval.get(field), str)
                    or not str(approval.get(field)).strip()
                    for field in required_approval_fields - {"approved_at"}
                )
            ):
                errors.append("rknn_calibration_approval_invalid")
                continue
            approval_roles.add(str(approval["role"]))
        if not required_roles.issubset(approval_roles):
            errors.append("rknn_calibration_approval_roles_incomplete")
    return {
        "valid": not errors,
        "errors": sorted(set(errors)),
        "dataset_id": manifest.get("dataset_id"),
        "manifest_sha256": _sha256(safe_manifest),
        "validated_sample_count": len(samples),
        "dataset_receipt_valid": receipt_validation.get("valid") is True,
        "formal_product_acceptance_evidence": False,
        "note": "Calibration validation does not prove RKNN conversion or real-device acceptance.",
    }
