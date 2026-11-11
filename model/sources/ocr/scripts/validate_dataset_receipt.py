from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL_ROOT = (ROOT / "data" / "external").resolve()
QUARANTINE_ROOT = (ROOT / "data" / "quarantine").resolve()
SCHEMA_PATH = ROOT / "configs" / "dataset_receipt.schema.json"
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_file(dataset_root: Path, relative_path: str) -> Path:
    candidate = (dataset_root / relative_path).resolve()
    if dataset_root not in candidate.parents or not candidate.is_file():
        raise ValueError("missing_or_unsafe_listed_file")
    return candidate


def _approval_errors(value: object, field: str, required: list[str]) -> list[str]:
    if not isinstance(value, dict):
        return [f"{field}_invalid"]
    return [f"{field}_{name}_missing" for name in required if not str(value.get(name, "")).strip()]


def validate_receipt(receipt_path: Path) -> dict[str, Any]:
    errors: list[str] = []
    dataset_root = receipt_path.resolve().parent
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"valid": False, "errors": ["receipt_unreadable_or_invalid_json"]}
    if receipt.get("schema_version") != "1.0.0":
        errors.append("unsupported_receipt_schema_version")
    for field in schema["required_fields"]:
        if field not in receipt:
            errors.append(f"missing_{field}")
    identity_text = f"{receipt.get('dataset_id', '')} {receipt.get('provider', '')}".upper()
    excluded_identifiers = schema["permanently_excluded_dataset_identifiers"]
    if any(value.upper() in identity_text for value in excluded_identifiers):
        errors.append("permanently_excluded_dataset_CHARLS")
    if receipt.get("source_classification") not in schema["allowed_source_classifications"]:
        errors.append("unapproved_source_classification")
    if receipt.get("synthetic") is not False:
        errors.append("formal_dataset_must_be_real_not_synthetic")
    if receipt.get("deidentified") is not True:
        errors.append("deidentification_not_confirmed")
    rights = (
        "commercial_product_development_allowed",
        "training_or_finetuning_allowed",
        "validation_allowed",
        "derivative_model_deployment_allowed",
        "model_weight_retention_allowed",
    )
    for field in rights:
        if receipt.get(field) is not True:
            errors.append(f"right_not_granted_{field}")
    if not isinstance(receipt.get("sample_count"), int) or receipt.get("sample_count", 0) < 1:
        errors.append("invalid_sample_count")
    errors.extend(
        _approval_errors(
            receipt.get("legal_or_responsible_approval"),
            "legal_or_responsible_approval",
            schema["approval_required_fields"],
        )
    )
    errors.extend(
        _approval_errors(
            receipt.get("medical_or_business_approval"),
            "medical_or_business_approval",
            schema["approval_required_fields"],
        )
    )
    listed_paths: set[str] = set()
    for category in ("files", "annotation_files"):
        records = receipt.get(category)
        if not isinstance(records, list) or not records:
            errors.append(f"{category}_missing_or_empty")
            continue
        for record in records:
            if not isinstance(record, dict):
                errors.append(f"{category}_record_invalid")
                continue
            relative_path = str(record.get("path", ""))
            expected_hash = str(record.get("sha256", "")).lower()
            if not SHA256_PATTERN.fullmatch(expected_hash):
                errors.append(f"{category}_invalid_sha256")
                continue
            try:
                file_path = _safe_file(dataset_root, relative_path)
            except ValueError as exc:
                errors.append(str(exc))
                continue
            listed_paths.add(file_path.relative_to(dataset_root).as_posix())
            if _sha256(file_path) != expected_hash:
                errors.append(f"hash_mismatch_{relative_path}")
    split_relative = str(receipt.get("split_manifest", ""))
    try:
        split_path = _safe_file(dataset_root, split_relative)
        listed_paths.add(split_path.relative_to(dataset_root).as_posix())
        split_records = json.loads(split_path.read_text(encoding="utf-8"))["records"]
    except (ValueError, OSError, json.JSONDecodeError, KeyError, TypeError):
        errors.append("split_manifest_invalid")
        split_records = []
    entity_splits: dict[str, set[str]] = {}
    source_group_splits: dict[str, set[str]] = {}
    for record in split_records:
        if not isinstance(record, dict) or record.get("split") not in schema["split_values"]:
            errors.append("split_record_invalid")
            continue
        split = str(record["split"])
        entity = str(record.get("entity_pseudonym_hash", ""))
        source_group = str(record.get("source_group_hash", ""))
        report_hash = str(record.get("report_sha256", ""))
        identity_hashes = (entity, source_group, report_hash)
        if not all(SHA256_PATTERN.fullmatch(value) for value in identity_hashes):
            errors.append("split_record_hash_invalid")
            continue
        entity_splits.setdefault(entity, set()).add(split)
        source_group_splits.setdefault(source_group, set()).add(split)
    if any(len(splits) > 1 for splits in entity_splits.values()):
        errors.append("entity_cross_split_leakage")
    if any(len(splits) > 1 for splits in source_group_splits.values()):
        errors.append("source_or_augmentation_cross_split_leakage")
    if receipt.get("independent_validation_frozen") is not True:
        errors.append("independent_validation_not_frozen")
    actual_paths = {
        path.relative_to(dataset_root).as_posix()
        for path in dataset_root.rglob("*")
        if path.is_file() and path.resolve() != receipt_path.resolve()
    }
    unlisted = sorted(actual_paths - listed_paths)
    if unlisted:
        errors.append("unlisted_dataset_files:" + ",".join(unlisted[:10]))
    return {
        "valid": not errors,
        "errors": sorted(set(errors)),
        "dataset_id": receipt.get("dataset_id"),
        "receipt_sha256": _sha256(receipt_path),
    }


def validate_and_quarantine(
    receipt_path: Path,
    *,
    external_root: Path = EXTERNAL_ROOT,
    quarantine_root: Path = QUARANTINE_ROOT,
) -> dict[str, Any]:
    receipt = receipt_path.resolve()
    external = external_root.resolve()
    dataset_root = receipt.parent
    if dataset_root.parent != external:
        raise ValueError("receipt_must_be_directly_under_external_dataset_directory")
    result = validate_receipt(receipt)
    if result["valid"]:
        return result
    quarantine = quarantine_root.resolve()
    quarantine.mkdir(parents=True, exist_ok=True)
    identity = hashlib.sha256(str(dataset_root).encode("utf-8")).hexdigest()[:16]
    target = (quarantine / f"rejected-{identity}").resolve()
    if target.parent != quarantine or target.exists():
        raise RuntimeError("safe_quarantine_target_unavailable")
    os.replace(dataset_root, target)
    result["quarantined_to"] = str(target)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    result = validate_and_quarantine(args.receipt)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
