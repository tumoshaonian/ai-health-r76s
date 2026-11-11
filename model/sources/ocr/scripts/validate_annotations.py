from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from health_ocr.privacy import detect_sensitive_categories
from health_ocr.validators import load_indicator_dictionary, validate_confirmed_value

if __package__:
    from scripts.validate_dataset_receipt import validate_receipt
else:
    from validate_dataset_receipt import validate_receipt

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "configs" / "annotation_manifest.schema.json"
REPORT_PATH = ROOT / "reports" / "annotation_quality.json"
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_file(root: Path, relative_path: object) -> Path:
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("missing_path")
    candidate = (root / relative_path).resolve()
    if root not in candidate.parents or not candidate.is_file():
        raise ValueError("missing_or_unsafe_file")
    return candidate


def _valid_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("json_root_must_be_object")
    return value


def _validate_annotation_file(
    payload: dict[str, Any],
    *,
    expected_report_hash: str,
    expected_annotation_version: str,
) -> tuple[list[str], int, int]:
    errors: list[str] = []
    line_count = 0
    indicator_count = 0
    definitions, _ = load_indicator_dictionary()
    if payload.get("schema_version") != "1.0.0":
        errors.append("unsupported_annotation_file_schema")
    if payload.get("report_sha256") != expected_report_hash:
        errors.append("annotation_report_hash_mismatch")
    if payload.get("annotation_version") != expected_annotation_version:
        errors.append("annotation_version_mismatch")
    metadata = payload.get("report_metadata")
    required_metadata = {
        "report_date",
        "report_type",
        "image_quality",
        "occluded",
        "manual_alteration",
        "uncertain",
    }
    if not isinstance(metadata, dict) or not required_metadata.issubset(metadata):
        errors.append("report_metadata_incomplete")
    pages = payload.get("pages")
    if not isinstance(pages, list) or not pages:
        return [*errors, "pages_missing_or_empty"], line_count, indicator_count
    seen_pages: set[int] = set()
    for page in pages:
        if not isinstance(page, dict):
            errors.append("page_record_invalid")
            continue
        page_number = page.get("page_number")
        if not isinstance(page_number, int) or page_number < 1 or page_number in seen_pages:
            errors.append("page_number_invalid_or_duplicate")
            continue
        seen_pages.add(page_number)
        lines = page.get("lines")
        if not isinstance(lines, list):
            errors.append("page_lines_invalid")
            continue
        seen_line_numbers: set[int] = set()
        for line in lines:
            line_count += 1
            if not isinstance(line, dict):
                errors.append("line_record_invalid")
                continue
            line_number = line.get("line_number")
            if (
                not isinstance(line_number, int)
                or line_number < 1
                or line_number in seen_line_numbers
            ):
                errors.append("line_number_invalid_or_duplicate")
            else:
                seen_line_numbers.add(line_number)
            box = line.get("bbox")
            if (
                not isinstance(box, list)
                or len(box) not in {4, 8}
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    for value in box
                )
            ):
                errors.append("text_box_invalid")
            transcription = line.get("transcription")
            if not isinstance(transcription, str) or not transcription.strip():
                errors.append("transcription_missing")
            elif detect_sensitive_categories(transcription):
                errors.append("direct_identifier_detected_in_deidentified_truth")
            if line.get("truth_source") not in {
                "human_transcription",
                "human_verified_initial_draft",
            }:
                errors.append("unreviewed_ocr_truth_forbidden")
            if not isinstance(line.get("table_row"), int) or not isinstance(
                line.get("table_column"), int
            ):
                errors.append("table_relation_missing")
            indicators = line.get("indicators", [])
            if not isinstance(indicators, list):
                errors.append("indicator_list_invalid")
                continue
            for indicator in indicators:
                indicator_count += 1
                if not isinstance(indicator, dict):
                    errors.append("indicator_record_invalid")
                    continue
                definition = definitions.get(str(indicator.get("standard_name", "")))
                if definition is None:
                    errors.append("unsupported_indicator_name")
                    continue
                value = indicator.get("value")
                unit = indicator.get("unit")
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    errors.append("indicator_value_invalid")
                elif not isinstance(unit, str):
                    errors.append("indicator_unit_invalid")
                else:
                    errors.extend(validate_confirmed_value(definition, float(value), unit))
                if "reference_range" not in indicator:
                    errors.append("reference_range_field_missing")
                if indicator.get("high_low_flag") not in {
                    "low",
                    "normal",
                    "high",
                    "not_provided",
                    "uncertain",
                }:
                    errors.append("high_low_flag_invalid")
                for field in (
                    "decimal_point_verified",
                    "negative_sign_verified",
                    "unit_verified",
                    "reference_range_verified",
                ):
                    if indicator.get(field) is not True:
                        errors.append(f"{field}_required")
                if not isinstance(indicator.get("uncertain"), bool):
                    errors.append("indicator_uncertainty_missing")
    return errors, line_count, indicator_count


def validate_annotation_manifest(receipt_path: Path, manifest_path: Path) -> dict[str, Any]:
    receipt_result = validate_receipt(receipt_path)
    if not receipt_result["valid"]:
        return {
            "valid": False,
            "errors": ["dataset_receipt_invalid"],
            "receipt_errors": receipt_result["errors"],
            "report_count": 0,
            "line_count": 0,
            "indicator_count": 0,
        }
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    dataset_root = receipt_path.resolve().parent
    receipt = _load_json(receipt_path)
    errors: list[str] = []
    try:
        manifest = _load_json(manifest_path)
    except (OSError, ValueError, json.JSONDecodeError):
        return {
            "valid": False,
            "errors": ["annotation_manifest_unreadable_or_invalid"],
            "report_count": 0,
            "line_count": 0,
            "indicator_count": 0,
        }
    for field in schema["required_manifest_fields"]:
        if field not in manifest:
            errors.append(f"missing_manifest_field:{field}")
    if manifest.get("schema_version") != schema["schema_version"]:
        errors.append("unsupported_annotation_manifest_schema")
    if manifest.get("dataset_id") != receipt.get("dataset_id"):
        errors.append("annotation_dataset_id_mismatch")
    annotation_version = manifest.get("annotation_version")
    if not isinstance(annotation_version, str) or not annotation_version.strip():
        errors.append("annotation_version_invalid")
        annotation_version = ""
    listed_annotations = {
        str(item.get("path")): str(item.get("sha256", "")).lower()
        for item in receipt.get("annotation_files", [])
        if isinstance(item, dict)
    }
    try:
        manifest_relative = manifest_path.resolve().relative_to(dataset_root).as_posix()
    except ValueError:
        errors.append("annotation_manifest_outside_dataset_root")
        manifest_relative = ""
    if listed_annotations.get(manifest_relative) != _sha256(manifest_path):
        errors.append("annotation_manifest_not_hash_bound_by_receipt")
    review_policy = manifest.get("review_policy")
    policy_mode = review_policy.get("mode") if isinstance(review_policy, dict) else None
    if policy_mode not in schema["review_policy_modes"]:
        errors.append("review_policy_invalid")
    if policy_mode == "approved_sampling":
        sample_rate = review_policy.get("sample_rate")
        approval = review_policy.get("approval")
        if (
            isinstance(sample_rate, bool)
            or not isinstance(sample_rate, (int, float))
            or not 0 < sample_rate <= 1
        ):
            errors.append("sampling_rate_invalid")
        if not isinstance(review_policy.get("sampling_seed"), int):
            errors.append("sampling_seed_missing")
        required_approval = {"name", "role", "approved_at", "evidence_reference"}
        if not isinstance(approval, dict) or not required_approval.issubset(approval):
            errors.append("sampling_review_approval_incomplete")
    split_manifest = _load_json(_safe_file(dataset_root, receipt["split_manifest"]))
    split_by_report = {
        str(item["report_sha256"]): item
        for item in split_manifest.get("records", [])
        if isinstance(item, dict) and "report_sha256" in item
    }
    receipt_reports = {
        str(item["path"]): str(item["sha256"]).lower()
        for item in receipt["files"]
        if isinstance(item, dict) and "path" in item and "sha256" in item
    }
    records = manifest.get("records")
    if not isinstance(records, list) or not records:
        records = []
        errors.append("annotation_records_missing_or_empty")
    seen_reports: set[str] = set()
    line_count = 0
    indicator_count = 0
    reviewed_count = 0
    for index, record in enumerate(records):
        prefix = f"record_{index}:"
        record_errors: list[str] = []
        if not isinstance(record, dict):
            errors.append(prefix + "record_invalid")
            continue
        for field in schema["required_record_fields"]:
            if field not in record:
                record_errors.append(f"missing_field:{field}")
        report_path = str(record.get("report_path", ""))
        report_hash = str(record.get("report_sha256", "")).lower()
        if report_path in seen_reports:
            record_errors.append("duplicate_report")
        seen_reports.add(report_path)
        if receipt_reports.get(report_path) != report_hash:
            record_errors.append("report_not_hash_bound_by_receipt")
        try:
            report_file = _safe_file(dataset_root, report_path)
            if _sha256(report_file) != report_hash:
                record_errors.append("report_hash_mismatch")
        except ValueError as exc:
            record_errors.append(str(exc))
        annotation_path = str(record.get("annotation_path", ""))
        annotation_hash = str(record.get("annotation_sha256", "")).lower()
        if (
            not SHA256_PATTERN.fullmatch(annotation_hash)
            or listed_annotations.get(annotation_path) != annotation_hash
        ):
            record_errors.append("annotation_not_hash_bound_by_receipt")
        try:
            annotation_file = _safe_file(dataset_root, annotation_path)
            if _sha256(annotation_file) != annotation_hash:
                record_errors.append("annotation_hash_mismatch")
            annotation_payload = _load_json(annotation_file)
            nested_errors, nested_lines, nested_indicators = _validate_annotation_file(
                annotation_payload,
                expected_report_hash=report_hash,
                expected_annotation_version=annotation_version,
            )
            record_errors.extend(nested_errors)
            line_count += nested_lines
            indicator_count += nested_indicators
        except (OSError, ValueError, json.JSONDecodeError):
            record_errors.append("annotation_file_unreadable_or_invalid")
        split_record = split_by_report.get(report_hash)
        if not split_record:
            record_errors.append("report_missing_from_split_manifest")
        else:
            for field in ("split", "entity_pseudonym_hash", "source_group_hash"):
                if record.get(field) != split_record.get(field):
                    record_errors.append(f"split_binding_mismatch:{field}")
        for field in ("entity_pseudonym_hash", "source_group_hash"):
            if not SHA256_PATTERN.fullmatch(str(record.get(field, ""))):
                record_errors.append(f"invalid_hash:{field}")
        annotator = record.get("annotator_id")
        reviewer = record.get("reviewer_id")
        if not isinstance(annotator, str) or not SAFE_ID_PATTERN.fullmatch(annotator):
            record_errors.append("annotator_id_invalid")
        selected = policy_mode == "dual_review_all" or record.get("selected_for_review") is True
        if selected:
            reviewed_count += 1
            if not isinstance(reviewer, str) or not SAFE_ID_PATTERN.fullmatch(reviewer):
                record_errors.append("reviewer_id_invalid")
            if reviewer == annotator:
                record_errors.append("annotator_reviewer_must_differ")
            if not _valid_timestamp(record.get("reviewed_at")):
                record_errors.append("reviewed_at_invalid")
        if not _valid_timestamp(record.get("annotated_at")):
            record_errors.append("annotated_at_invalid")
        if record.get("conflict_state") not in schema["conflict_states"]:
            record_errors.append("conflict_state_invalid_or_unresolved")
        elif record.get("conflict_state") == "resolved" and not str(
            record.get("conflict_resolution_evidence", "")
        ).strip():
            record_errors.append("conflict_resolution_evidence_missing")
        if record.get("split") == "independent_validation":
            if record.get("independent_truth_sealed") is not True:
                record_errors.append("independent_truth_not_sealed")
            if record.get("used_for_tuning") is not False:
                record_errors.append("independent_truth_used_for_tuning")
        elif record.get("used_for_tuning") not in {True, False}:
            record_errors.append("used_for_tuning_flag_missing")
        errors.extend(prefix + value for value in record_errors)
    if seen_reports != set(receipt_reports):
        errors.append("annotation_report_coverage_incomplete")
    if len(records) != receipt.get("sample_count"):
        errors.append("annotation_record_count_mismatch")
    if policy_mode == "approved_sampling" and isinstance(review_policy, dict):
        sample_rate = review_policy.get("sample_rate")
        if isinstance(sample_rate, (int, float)) and not isinstance(sample_rate, bool):
            if reviewed_count < math.ceil(len(records) * float(sample_rate)):
                errors.append("approved_review_sample_not_met")
    return {
        "valid": not errors,
        "errors": sorted(set(errors)),
        "dataset_id": receipt.get("dataset_id"),
        "receipt_sha256": _sha256(receipt_path),
        "annotation_manifest_sha256": _sha256(manifest_path),
        "report_count": len(records),
        "line_count": line_count,
        "indicator_count": indicator_count,
        "formal_annotation_quality_evidence": bool(not errors),
        "note": "No transcription text or health value is copied into this report.",
    }


def discover_annotation_gate_inputs() -> tuple[Path | None, Path | None, list[str]]:
    external_root = ROOT / "data" / "external"
    receipts = sorted(external_root.glob("*/receipt.json"))
    if not receipts:
        return None, None, ["no_authorized_dataset_receipt"]
    if len(receipts) != 1:
        return None, None, ["multiple_dataset_receipts_require_explicit_validation"]
    receipt_path = receipts[0]
    try:
        receipt = _load_json(receipt_path)
    except (OSError, ValueError, json.JSONDecodeError):
        return receipt_path, None, ["dataset_receipt_unreadable"]
    candidates = []
    for record in receipt.get("annotation_files", []):
        if not isinstance(record, dict):
            continue
        relative = str(record.get("path", ""))
        if Path(relative).name == "annotation_manifest.json":
            candidates.append((receipt_path.parent / relative).resolve())
    if len(candidates) != 1:
        return receipt_path, None, ["exactly_one_annotation_manifest_required"]
    return receipt_path, candidates[0], []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("receipt", type=Path, nargs="?")
    parser.add_argument("annotation_manifest", type=Path, nargs="?")
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args()
    if (args.receipt is None) != (args.annotation_manifest is None):
        result = {
            "valid": False,
            "errors": ["receipt_and_annotation_manifest_must_be_provided_together"],
            "report_count": 0,
            "line_count": 0,
            "indicator_count": 0,
            "formal_annotation_quality_evidence": False,
        }
    elif args.receipt is None:
        receipt_path, manifest_path, discovery_errors = discover_annotation_gate_inputs()
        if discovery_errors:
            result = {
                "valid": False,
                "errors": discovery_errors,
                "report_count": 0,
                "line_count": 0,
                "indicator_count": 0,
                "formal_annotation_quality_evidence": False,
                "note": "No annotation text or health value is copied into this report.",
            }
        else:
            assert receipt_path is not None and manifest_path is not None
            result = validate_annotation_manifest(receipt_path, manifest_path)
    else:
        assert args.annotation_manifest is not None
        result = validate_annotation_manifest(args.receipt, args.annotation_manifest)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.report.with_suffix(args.report.suffix + ".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.report)
    print(
        json.dumps(
            {
                "status": "PASS" if result["valid"] else "BLOCKED",
                "error_count": len(result["errors"]),
                "report": str(args.report),
            },
            ensure_ascii=False,
        )
    )
    return 0 if result["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
