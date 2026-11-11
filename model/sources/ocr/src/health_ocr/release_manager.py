from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from health_ocr.release_gates import final_acceptance_errors

ROOT = Path(__file__).resolve().parents[2]
RELEASES_ROOT = (ROOT / "deploy" / "releases").resolve()
ACTIVE_POINTER = ROOT / "deploy" / "active_release.json"
SCHEMA_PATH = ROOT / "configs" / "release_manifest.schema.json"
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
RELEASE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,79}$")


class ReleaseError(RuntimeError):
    def __init__(self, code: str, *, reasons: list[str] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.reasons = reasons or []


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _timestamp_valid(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _safe_release_file(release_dir: Path, relative: object) -> Path:
    if not isinstance(relative, str) or not relative:
        raise ValueError("release_file_path_missing")
    candidate = (release_dir / relative).resolve()
    if release_dir not in candidate.parents or not candidate.is_file():
        raise ValueError("release_file_missing_or_unsafe")
    return candidate


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("json_root_must_be_object")
    return value


def verify_release_package(release_dir: Path) -> dict[str, Any]:
    directory = release_dir.resolve()
    errors: list[str] = []
    manifest_path = directory / "release_manifest.json"
    try:
        schema = _load_object(SCHEMA_PATH)
        manifest = _load_object(manifest_path)
    except (OSError, ValueError, json.JSONDecodeError):
        return {
            "structurally_valid": False,
            "errors": ["release_manifest_unreadable_or_invalid"],
            "release_id": None,
            "manifest_sha256": None,
            "product_acceptance_evidence": False,
        }
    for field in schema["required_fields"]:
        if field not in manifest:
            errors.append(f"missing_manifest_field:{field}")
    release_id = manifest.get("release_id")
    if not isinstance(release_id, str) or not RELEASE_ID_PATTERN.fullmatch(release_id):
        errors.append("release_id_invalid")
    if directory.name != release_id:
        errors.append("release_directory_name_mismatch")
    if manifest.get("schema_version") != schema["schema_version"]:
        errors.append("release_manifest_schema_unsupported")
    if manifest.get("release_status") != schema["release_status"]:
        errors.append("release_status_not_approved")
    if not _timestamp_valid(manifest.get("created_at")):
        errors.append("release_created_at_invalid")
    listed_paths: set[str] = {"release_manifest.json"}

    def validate_records(value: object, required_roles: set[str], prefix: str) -> None:
        if not isinstance(value, list):
            errors.append(f"{prefix}_records_invalid")
            return
        seen_roles: set[str] = set()
        for index, record in enumerate(value):
            if not isinstance(record, dict):
                errors.append(f"{prefix}_{index}:record_invalid")
                continue
            role = str(record.get("role", ""))
            relative = record.get("path")
            expected_hash = str(record.get("sha256", "")).lower()
            expected_size = record.get("size_bytes")
            if not role or role in seen_roles:
                errors.append(f"{prefix}_{index}:role_missing_or_duplicate")
            seen_roles.add(role)
            if not SHA256_PATTERN.fullmatch(expected_hash):
                errors.append(f"{prefix}_{index}:sha256_invalid")
            if not isinstance(expected_size, int) or expected_size < 1:
                errors.append(f"{prefix}_{index}:size_invalid")
            try:
                file_path = _safe_release_file(directory, relative)
                normalized = file_path.relative_to(directory).as_posix()
                if normalized in listed_paths:
                    errors.append(f"{prefix}_{index}:path_duplicate")
                listed_paths.add(normalized)
                if isinstance(expected_size, int) and file_path.stat().st_size != expected_size:
                    errors.append(f"{prefix}_{index}:size_mismatch")
                if SHA256_PATTERN.fullmatch(expected_hash) and _sha256(file_path) != expected_hash:
                    errors.append(f"{prefix}_{index}:hash_mismatch")
            except ValueError as exc:
                errors.append(f"{prefix}_{index}:{exc}")
        missing_roles = required_roles - seen_roles
        errors.extend(f"{prefix}_role_missing:{role}" for role in sorted(missing_roles))

    validate_records(
        manifest.get("artifacts"), set(schema["required_artifact_roles"]), "artifact"
    )
    validate_records(
        manifest.get("acceptance_evidence"),
        set(schema["required_acceptance_evidence_roles"]),
        "evidence",
    )
    versions = manifest.get("versions")
    required_versions = {
        "ocr_schema_version",
        "api_version",
        "preprocessing_version",
        "postprocessing_version",
        "dependency_lock_sha256",
    }
    if not isinstance(versions, dict) or not required_versions.issubset(versions):
        errors.append("release_versions_incomplete")
    elif not SHA256_PATTERN.fullmatch(str(versions["dependency_lock_sha256"])):
        errors.append("dependency_lock_version_hash_invalid")
    data_evidence = manifest.get("data_evidence")
    required_data = {
        "dataset_receipt_sha256",
        "annotation_manifest_sha256",
        "product_candidate_sha256",
        "independent_validation_dataset_sha256",
    }
    if not isinstance(data_evidence, dict) or not required_data.issubset(data_evidence):
        errors.append("release_data_evidence_incomplete")
    elif any(
        not SHA256_PATTERN.fullmatch(str(data_evidence[field])) for field in required_data
    ):
        errors.append("release_data_evidence_hash_invalid")
    limitations = manifest.get("known_limitations")
    if not isinstance(limitations, list) or not limitations or any(
        not isinstance(item, str) or not item.strip() for item in limitations
    ):
        errors.append("known_limitations_missing")
    rollback_target = manifest.get("rollback_target_release_id")
    if rollback_target is not None and (
        not isinstance(rollback_target, str)
        or not RELEASE_ID_PATTERN.fullmatch(rollback_target)
        or rollback_target == release_id
    ):
        errors.append("rollback_target_release_id_invalid")
    approvals = manifest.get("approvals")
    required_roles = set(schema["required_approval_roles"])
    required_approval_fields = set(schema["approval_required_fields"])
    if not isinstance(approvals, dict) or not required_roles.issubset(approvals):
        errors.append("release_approvals_incomplete")
    else:
        for role in required_roles:
            approval = approvals[role]
            if not isinstance(approval, dict) or not required_approval_fields.issubset(
                approval
            ):
                errors.append(f"release_approval_invalid:{role}")
            elif approval.get("role") != role or not _timestamp_valid(
                approval.get("approved_at")
            ):
                errors.append(f"release_approval_invalid:{role}")
    actual_paths = {
        path.relative_to(directory).as_posix()
        for path in directory.rglob("*")
        if path.is_file()
    }
    if actual_paths != listed_paths:
        errors.append("release_contains_unlisted_or_missing_files")
    return {
        "structurally_valid": not errors,
        "errors": sorted(set(errors)),
        "release_id": release_id,
        "manifest_sha256": _sha256(manifest_path),
        "product_acceptance_evidence": False,
        "note": "Structural verification cannot authenticate approvals or replace final gates.",
    }


def _release_directory(release_id: str, *, releases_root: Path = RELEASES_ROOT) -> Path:
    if not RELEASE_ID_PATTERN.fullmatch(release_id):
        raise ReleaseError("release_id_invalid")
    root = releases_root.resolve()
    directory = (root / release_id).resolve()
    if directory.parent != root:
        raise ReleaseError("release_path_invalid")
    return directory


def _atomic_pointer(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def activate_release(
    release_id: str,
    *,
    releases_root: Path = RELEASES_ROOT,
    active_pointer: Path = ACTIVE_POINTER,
) -> dict[str, Any]:
    gate_errors = final_acceptance_errors()
    if gate_errors:
        raise ReleaseError("final_acceptance_gates_blocked", reasons=gate_errors)
    directory = _release_directory(release_id, releases_root=releases_root)
    verification = verify_release_package(directory)
    if not verification["structurally_valid"]:
        raise ReleaseError("release_package_invalid", reasons=verification["errors"])
    previous_release_id = None
    if active_pointer.is_file():
        try:
            current = _load_object(active_pointer)
            previous_release_id = current.get("release_id")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise ReleaseError("active_release_pointer_corrupt") from exc
    pointer = {
        "schema_version": "1.0.0",
        "release_id": release_id,
        "manifest_sha256": verification["manifest_sha256"],
        "previous_release_id": previous_release_id,
    }
    _atomic_pointer(active_pointer, pointer)
    return pointer


def rollback_release(
    target_release_id: str,
    *,
    releases_root: Path = RELEASES_ROOT,
    active_pointer: Path = ACTIVE_POINTER,
) -> dict[str, Any]:
    if not active_pointer.is_file():
        raise ReleaseError("no_active_release_to_roll_back")
    try:
        current = _load_object(active_pointer)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ReleaseError("active_release_pointer_corrupt") from exc
    current_release_id = current.get("release_id")
    if current.get("previous_release_id") != target_release_id:
        raise ReleaseError("rollback_target_is_not_previous_active_release")
    current_directory = _release_directory(
        str(current_release_id), releases_root=releases_root
    )
    current_verification = verify_release_package(current_directory)
    target_directory = _release_directory(target_release_id, releases_root=releases_root)
    target_verification = verify_release_package(target_directory)
    if not current_verification["structurally_valid"]:
        raise ReleaseError("current_release_package_invalid")
    if not target_verification["structurally_valid"]:
        raise ReleaseError("rollback_target_package_invalid")
    pointer = {
        "schema_version": "1.0.0",
        "release_id": target_release_id,
        "manifest_sha256": target_verification["manifest_sha256"],
        "previous_release_id": current_release_id,
    }
    _atomic_pointer(active_pointer, pointer)
    return pointer
