from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from health_ocr.release_manager import (
    ReleaseError,
    activate_release,
    rollback_release,
    verify_release_package,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_package(root: Path, release_id: str) -> Path:
    directory = root / release_id
    directory.mkdir(parents=True)
    artifact_roles = (
        "onnx_model",
        "rknn_model",
        "preprocessing_config",
        "indicator_dictionary",
        "dependency_lock",
    )
    evidence_roles = (
        "development_test_report",
        "independent_validation_report",
        "privacy_report",
        "security_report",
        "onnx_alignment_report",
        "rknn_conversion_report",
        "rk3568_report",
        "stability_report",
        "final_acceptance_report",
    )

    def records(roles: tuple[str, ...], folder: str) -> list[dict[str, object]]:
        result = []
        for role in roles:
            path = directory / folder / f"{role}.unit-test"
            path.parent.mkdir(exist_ok=True)
            path.write_text(
                f"UNIT_TEST_ONLY_NOT_A_PRODUCT_RELEASE:{release_id}:{role}\n",
                encoding="utf-8",
            )
            result.append(
                {
                    "role": role,
                    "path": path.relative_to(directory).as_posix(),
                    "size_bytes": path.stat().st_size,
                    "sha256": _sha256(path),
                }
            )
        return result

    approvals = {
        role: {
            "name": "UNIT_TEST_ONLY",
            "role": role,
            "approved_at": "2026-01-01T00:00:00+00:00",
            "evidence_reference": "UNIT_TEST_ONLY_NOT_AN_APPROVAL",
        }
        for role in ("medical", "product", "privacy", "security", "technical")
    }
    placeholder_hash = hashlib.sha256(b"UNIT_TEST_ONLY").hexdigest()
    manifest = {
        "schema_version": "1.0.0",
        "release_id": release_id,
        "release_status": "APPROVED_PRODUCT_RELEASE",
        "created_at": "2026-01-01T00:00:00+00:00",
        "artifacts": records(artifact_roles, "artifacts"),
        "versions": {
            "ocr_schema_version": "1.0.0",
            "api_version": "1.0.0",
            "preprocessing_version": "UNIT_TEST_ONLY",
            "postprocessing_version": "UNIT_TEST_ONLY",
            "dependency_lock_sha256": placeholder_hash,
        },
        "data_evidence": {
            "dataset_receipt_sha256": placeholder_hash,
            "annotation_manifest_sha256": placeholder_hash,
            "product_candidate_sha256": placeholder_hash,
            "independent_validation_dataset_sha256": placeholder_hash,
        },
        "acceptance_evidence": records(evidence_roles, "evidence"),
        "known_limitations": ["UNIT_TEST_ONLY_NOT_A_REAL_LIMITATION_RECORD"],
        "rollback_target_release_id": None,
        "approvals": approvals,
    }
    (directory / "release_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return directory


def test_structural_release_verifier_binds_every_file_and_reports_no_acceptance(
    tmp_path: Path,
) -> None:
    release = _write_package(tmp_path / "releases", "unit-test-release-v1")
    result = verify_release_package(release)
    assert result["structurally_valid"] is True
    assert result["product_acceptance_evidence"] is False
    assert len(result["manifest_sha256"]) == 64


def test_release_verifier_rejects_tampering_and_unlisted_files(tmp_path: Path) -> None:
    release = _write_package(tmp_path / "releases", "unit-test-release-v1")
    artifact = release / "artifacts" / "onnx_model.unit-test"
    artifact.write_text("TAMPERED\n", encoding="utf-8")
    result = verify_release_package(release)
    assert result["structurally_valid"] is False
    assert any("size_mismatch" in error or "hash_mismatch" in error for error in result["errors"])
    (release / "unlisted.bin").write_bytes(b"UNIT_TEST_ONLY")
    result = verify_release_package(release)
    assert "release_contains_unlisted_or_missing_files" in result["errors"]


def test_actual_activation_is_blocked_by_current_final_acceptance_gates(
    tmp_path: Path,
) -> None:
    releases = tmp_path / "releases"
    _write_package(releases, "unit-test-release-v1")
    pointer = tmp_path / "active_release.json"
    with pytest.raises(ReleaseError, match="final_acceptance_gates_blocked") as caught:
        activate_release(
            "unit-test-release-v1",
            releases_root=releases,
            active_pointer=pointer,
        )
    assert caught.value.reasons
    assert pointer.exists() is False


def test_atomic_rollback_mechanics_only_accept_previous_hash_valid_release(
    tmp_path: Path,
) -> None:
    releases = tmp_path / "releases"
    first = _write_package(releases, "unit-test-release-v1")
    second = _write_package(releases, "unit-test-release-v2")
    pointer = tmp_path / "active_release.json"
    pointer.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "release_id": second.name,
                "manifest_sha256": _sha256(second / "release_manifest.json"),
                "previous_release_id": first.name,
            }
        ),
        encoding="utf-8",
    )
    rolled_back = rollback_release(
        first.name,
        releases_root=releases,
        active_pointer=pointer,
    )
    assert rolled_back["release_id"] == first.name
    assert rolled_back["previous_release_id"] == second.name
    with pytest.raises(ReleaseError, match="rollback_target_is_not_previous"):
        rollback_release(
            "unit-test-release-v1",
            releases_root=releases,
            active_pointer=pointer,
        )


def test_rollback_without_active_release_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(ReleaseError, match="no_active_release_to_roll_back"):
        rollback_release(
            "unit-test-release-v1",
            releases_root=tmp_path / "releases",
            active_pointer=tmp_path / "missing-pointer.json",
        )
