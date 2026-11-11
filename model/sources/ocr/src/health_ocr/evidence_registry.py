from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "configs" / "evidence_registry.schema.json"
CONTRACT_PATH = ROOT / "configs" / "product_acceptance_contract.json"
REGISTRY_PATH = ROOT / "state" / "evidence_registry.json"
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,128}$")

POST_ONNX_EVIDENCE = {
    "onnx_alignment",
    "rknn_conversion",
    "rk3568_hardware_validation",
    "release_manifest",
    "rollback_test",
}
POST_RELEASE_EVIDENCE = {"release_manifest", "rollback_test"}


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


def _valid_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def acceptance_evidence_keys(
    *, contract_path: Path = CONTRACT_PATH, stage: str
) -> set[str]:
    contract = _load_object(contract_path)
    required = set(contract.get("required_evidence", []))
    if stage == "pre_onnx":
        return required - POST_ONNX_EVIDENCE
    if stage == "pre_release":
        return required - POST_RELEASE_EVIDENCE
    if stage == "complete":
        return required
    raise ValueError("unsupported_evidence_stage")


def validate_evidence_registry(
    required_keys: Iterable[str],
    *,
    root: Path = ROOT,
    registry_path: Path = REGISTRY_PATH,
    schema_path: Path = SCHEMA_PATH,
    contract_path: Path = CONTRACT_PATH,
) -> dict[str, Any]:
    errors: list[str] = []
    try:
        schema = _load_object(schema_path)
        registry = _load_object(registry_path)
    except (OSError, ValueError, json.JSONDecodeError):
        return {
            "structurally_valid": False,
            "errors": ["evidence_registry_missing_or_invalid"],
            "validated_entry_count": 0,
            "formal_product_acceptance_evidence": False,
        }
    for field in schema["required_registry_fields"]:
        if field not in registry:
            errors.append(f"missing_registry_field:{field}")
    if registry.get("schema_version") != schema["schema_version"]:
        errors.append("evidence_registry_schema_unsupported")
    candidate_id = registry.get("candidate_id")
    if not isinstance(candidate_id, str) or not SAFE_ID_PATTERN.fullmatch(candidate_id):
        errors.append("evidence_candidate_id_invalid")
    if not SHA256_PATTERN.fullmatch(str(registry.get("candidate_sha256", ""))):
        errors.append("evidence_candidate_sha256_invalid")
    if not _valid_timestamp(registry.get("candidate_frozen_at")):
        errors.append("evidence_candidate_frozen_at_invalid")
    entries = registry.get("entries")
    if not isinstance(entries, dict):
        entries = {}
        errors.append("evidence_entries_invalid")
    required = set(required_keys)
    try:
        allowed_evidence = set(_load_object(contract_path).get("required_evidence", []))
    except (OSError, ValueError, json.JSONDecodeError):
        errors.append("acceptance_contract_missing_or_invalid")
        allowed_evidence = set()
    unknown = set(entries) - allowed_evidence
    if unknown:
        errors.append("unknown_evidence_keys")
    forbidden_prefixes = tuple(schema["forbidden_evidence_path_prefixes"])
    data_dependent = set(schema["data_dependent_evidence_keys"])
    validated = 0
    resolved_root = root.resolve()
    for key in sorted(required):
        prefix = f"evidence:{key}:"
        entry = entries.get(key)
        if not isinstance(entry, dict):
            errors.append(prefix + "missing")
            continue
        for field in schema["required_entry_fields"]:
            if field not in entry:
                errors.append(prefix + f"missing_field:{field}")
        relative = str(entry.get("path", "")).replace("\\", "/")
        expected_hash = str(entry.get("sha256", "")).lower()
        if any(relative.startswith(value) for value in forbidden_prefixes):
            errors.append(prefix + "forbidden_evidence_path")
        candidate = (resolved_root / relative).resolve()
        safe_file = resolved_root in candidate.parents and candidate.is_file()
        if not safe_file:
            errors.append(prefix + "file_missing_or_unsafe")
        elif not SHA256_PATTERN.fullmatch(expected_hash):
            errors.append(prefix + "sha256_invalid")
        elif _sha256(candidate) != expected_hash:
            errors.append(prefix + "hash_mismatch")
        if entry.get("status") != schema["required_entry_status"]:
            errors.append(prefix + "status_not_pass")
        if entry.get("formal_product_evidence") is not True:
            errors.append(prefix + "not_formal_product_evidence")
        scope = str(entry.get("scope", "")).lower()
        if not scope or "synthetic" in scope or "engineering_only" in scope:
            errors.append(prefix + "scope_not_formal")
        approvals = entry.get("approved_by")
        if not isinstance(approvals, list) or not approvals:
            errors.append(prefix + "approval_missing")
        else:
            required_fields = set(schema["required_approval_fields"])
            for approval in approvals:
                if (
                    not isinstance(approval, dict)
                    or not required_fields.issubset(approval)
                    or not _valid_timestamp(approval.get("approved_at"))
                    or any(
                        not isinstance(approval.get(field), str)
                        or not str(approval.get(field)).strip()
                        for field in required_fields - {"approved_at"}
                    )
                ):
                    errors.append(prefix + "approval_invalid")
                    break
        if key in data_dependent and safe_file and candidate.suffix == ".json":
            try:
                payload = _load_object(candidate)
            except (OSError, ValueError, json.JSONDecodeError):
                errors.append(prefix + "data_evidence_json_invalid")
            else:
                if payload.get("formal_data_used") is False:
                    errors.append(prefix + "formal_data_not_used")
                if payload.get("product_acceptance_evidence") is False:
                    errors.append(prefix + "explicitly_not_product_evidence")
        validated += 1
    return {
        "structurally_valid": not errors,
        "errors": sorted(set(errors)),
        "candidate_id": candidate_id,
        "registry_sha256": _sha256(registry_path),
        "required_entry_count": len(required),
        "validated_entry_count": validated,
        "formal_product_acceptance_evidence": False,
        "note": "Hash binding and structure do not independently authenticate approvals.",
    }
