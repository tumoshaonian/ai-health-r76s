from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "engineering_security_test_report.json"
LOG = ROOT / "logs" / "security_tests.log"

REGRESSION_CASES = {
    "empty_file": "tests/test_image_io.py",
    "corrupt_image": "tests/test_image_io.py",
    "oversized_file_and_pixel_limit": "tests/test_image_io.py",
    "pillow_decompression_bomb_exception_path": "tests/test_image_io.py",
    "spoofed_format": "tests/test_api.py",
    "path_traversal": "tests/test_service.py",
    "overlong_filename": "tests/test_api.py",
    "multipage_pdf": "tests/test_pdf_io.py",
    "encrypted_pdf": "tests/test_pdf_io.py",
    "blurry_dark_overexposed": "tests/test_image_quality.py",
    "localized_glare_heuristic": "tests/test_image_quality.py",
    "partial_occlusion_heuristic": "tests/test_image_quality.py",
    "colored_handwritten_markup_heuristic": "tests/test_image_quality.py",
    "rotation_and_perspective_grouping": "tests/test_table_parser.py",
    "duplicate_indicator": "tests/test_indicator_extractor.py",
    "decimal_point_omission": "tests/test_indicator_extractor.py",
    "missing_unit": "tests/test_indicator_extractor.py",
    "unit_conflict": "tests/test_service.py",
    "extreme_value": "tests/test_service.py",
    "ocr_backend_unavailable": "tests/test_service.py",
    "model_missing": "tests/test_paddle_ocr_adapter.py",
    "model_corruption": "tests/test_paddle_ocr_adapter.py",
    "disk_space_or_audit_write_failure": "tests/test_service.py",
    "concurrent_requests": "tests/test_api.py",
    "request_timeout_without_late_persistence": "tests/test_api.py",
    "pre_multipart_request_body_limit": "tests/test_api.py",
    "service_restart": "tests/test_service.py",
    "temporary_file_rollback": "tests/test_service.py",
    "encrypted_task_storage_and_tamper_detection": "tests/test_service.py",
    "task_capability_authorization_and_secret_non_persistence": "tests/test_api.py",
    "offline_key_rotation_and_rollback": "tests/test_key_rotation.py",
    "temporary_task_ttl_cleanup": "tests/test_service.py",
    "log_privacy": "tests/test_privacy_audit.py",
    "unconfirmed_data_bypass": "tests/test_schemas.py",
    "invalid_schema": "tests/test_schemas.py",
    "old_client_schema": "tests/test_api.py",
    "release_gates_fail_closed": "tests/test_release_gates.py",
    "release_package_integrity_and_rollback_mechanics": "tests/test_release_manager.py",
    "evidence_registry_hash_and_scope_guard": "tests/test_evidence_registry.py",
    "onnx_artifact_and_alignment_integrity_guard": "tests/test_onnx_verifier.py",
    "rknn_calibration_authorization_and_integrity_guard": (
        "tests/test_rknn_calibration.py"
    ),
}

UNVERIFIED_CASES = {
    "adversarial_compression_corpus": "Exception path is tested without storing a giant bomb file.",
    "real_world_glare_and_occlusion_acceptance": (
        "Synthetic heuristics lack authorized real-report evidence."
    ),
    "black_ink_handwriting_detection": (
        "Colored markup is guarded; general handwriting needs a validated classifier."
    ),
    "formal_release_rollback": "No accepted product release exists to roll back.",
    "real_report_security_validation": "Authorized real reports are unavailable.",
}


def main() -> int:
    targets = sorted(set(REGRESSION_CASES.values()))
    temporary_root = ROOT / "runtime" / "tmp"
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="security-pytest-", dir=temporary_root
    ) as pytest_temp:
        result = subprocess.run(  # noqa: S603 - fixed local test targets only
            [sys.executable, "-m", "pytest", *targets, "-q", "--basetemp", pytest_temp],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(
        f"exit_code={result.returncode}\n--- stdout ---\n{result.stdout}"
        f"\n--- stderr ---\n{result.stderr}",
        encoding="utf-8",
    )
    passed = result.returncode == 0
    cases = [
        {
            "case": case,
            "status": "PASS_ENGINEERING_REGRESSION" if passed else "FAIL",
            "evidence": evidence,
        }
        for case, evidence in REGRESSION_CASES.items()
    ]
    cases.extend(
        {"case": case, "status": "NOT_VERIFIED", "reason": reason}
        for case, reason in UNVERIFIED_CASES.items()
    )
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "status": (
            "PASS_ENGINEERING_SECURITY_REGRESSION_ONLY"
            if passed
            else "FAIL_ENGINEERING_SECURITY_REGRESSION"
        ),
        "formal_security_review_complete": False,
        "authorized_real_report_evidence_used": False,
        "covered_case_count": len(REGRESSION_CASES) if passed else 0,
        "not_verified_case_count": len(UNVERIFIED_CASES),
        "cases": cases,
        "test_log": LOG.relative_to(ROOT).as_posix(),
        "note": "Engineering regression evidence is not a formal product security approval.",
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    temporary = REPORT.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(REPORT)
    print(json.dumps({"status": payload["status"], "not_verified": len(UNVERIFIED_CASES)}))
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
