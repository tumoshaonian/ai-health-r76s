from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "state" / "loop_state.json"
MANIFEST_PATH = ROOT / "state" / "file_manifest.json"
LOCK_PATH = ROOT / "runtime" / "loop.lock"
PROGRESS_PATH = ROOT / "state" / "progress.jsonl"
RUN_REPORT = ROOT / "reports" / "latest_loop_run.json"
LOG_ROOT = ROOT / "logs" / "loop"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_state_invariants(state: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    statuses = state.get("statuses", {})
    if statuses.get("real_product_data_ready") != "PASS":
        if statuses.get("formal_training_started") is not False:
            errors.append("formal_training_started_without_product_data")
        if statuses.get("formal_training_complete") is not False:
            errors.append("formal_training_complete_without_product_data")
    if statuses.get("product_complete") is True:
        required = {
            "final_product_acceptance": "PASS",
            "product_onnx_complete": True,
            "product_rknn_complete": True,
            "rk3568_validation_complete": True,
        }
        errors.extend(
            f"product_complete_invariant_failed:{name}"
            for name, expected in required.items()
            if statuses.get(name) != expected
        )
    if statuses.get("product_onnx_complete") is True:
        prerequisites = {
            "real_product_data_ready": "PASS",
            "formal_training_complete": True,
            "development_test_complete": True,
            "independent_validation_complete": True,
        }
        errors.extend(
            f"product_onnx_invariant_failed:{name}"
            for name, expected in prerequisites.items()
            if statuses.get(name) != expected
        )
    if (
        statuses.get("product_rknn_complete") is True
        and statuses.get("product_onnx_complete") is not True
    ):
        errors.append("product_rknn_without_product_onnx")
    if (
        statuses.get("rk3568_validation_complete") is True
        and statuses.get("product_rknn_complete") is not True
    ):
        errors.append("rk3568_validation_without_product_rknn")
    if (
        statuses.get("final_product_acceptance") == "PASS"
        and statuses.get("rk3568_validation_complete") is not True
    ):
        errors.append("final_acceptance_without_rk3568_validation")
    return errors


def verify_previous_manifest() -> dict[str, object]:
    if not MANIFEST_PATH.is_file():
        return {"status": "MISSING", "changed": [], "missing": []}
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    changed: list[str] = []
    missing: list[str] = []
    for record in manifest.get("files", []):
        relative = str(record["path"])
        path = ROOT / relative
        if not path.is_file():
            missing.append(relative)
        elif _sha256(path) != record["sha256"]:
            changed.append(relative)
    return {
        "status": "PASS" if not changed and not missing else "DRIFT_DETECTED",
        "changed": changed,
        "missing": missing,
    }


def _run_step(
    name: str, arguments: list[str], *, accepted_exit_codes: set[int] | None = None
) -> dict[str, object]:
    if not arguments or Path(arguments[0]).resolve() != Path(sys.executable).resolve():
        raise ValueError("loop commands must use the active virtual-environment interpreter")
    started = datetime.now(UTC)
    result = subprocess.run(  # noqa: S603 - arguments come from the fixed internal step list
        arguments,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    log_path = LOG_ROOT / f"{name}.log"
    log_path.write_text(
        f"exit_code={result.returncode}\n--- stdout ---\n{result.stdout}"
        f"\n--- stderr ---\n{result.stderr}",
        encoding="utf-8",
    )
    accepted = accepted_exit_codes or {0}
    payload: dict[str, object] = {
        "name": name,
        "exit_code": result.returncode,
        "status": "PASS" if result.returncode in accepted else "FAIL",
        "duration_seconds": (datetime.now(UTC) - started).total_seconds(),
        "log": log_path.relative_to(ROOT).as_posix(),
    }
    if name == "pytest":
        match = re.search(r"(\d+) passed", result.stdout)
        if match:
            payload["passed_tests"] = int(match.group(1))
    return payload


def _atomic_json(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def main() -> int:
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        print(json.dumps({"status": "BLOCKED", "reason": "another_loop_run_is_active"}))
        return 3
    os.write(descriptor, str(os.getpid()).encode("ascii"))
    os.close(descriptor)
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        invariant_errors = validate_state_invariants(state)
        manifest_check = verify_previous_manifest()
        if invariant_errors:
            payload = {
                "status": "FAIL_STATE_INVARIANT",
                "generated_at": datetime.now(UTC).isoformat(),
                "errors": invariant_errors,
                "manifest_check": manifest_check,
            }
            _atomic_json(RUN_REPORT, payload)
            return 2
        python = sys.executable
        steps = [
            _run_step("pip_check", [python, "-m", "pip", "check"]),
            _run_step("environment", [python, "scripts/check_environment.py"]),
            _run_step("ruff", [python, "-m", "ruff", "check", "."]),
            _run_step("pytest", [python, "-m", "pytest"]),
            _run_step("engineering_security", [python, "scripts/run_security_tests.py"]),
            _run_step("engineering_baseline_scope", [python, "scripts/run_baseline.py"]),
            _run_step("engineering_extraction", [python, "scripts/evaluate_extraction.py"]),
            _run_step("license_metadata", [python, "scripts/audit_licenses.py"]),
            _run_step("privacy_log_scan", [python, "scripts/scan_privacy_logs.py"]),
            _run_step(
                "formal_annotation_gate_expected_blocked",
                [python, "scripts/validate_annotations.py"],
                accepted_exit_codes={2},
            ),
            _run_step(
                "formal_evidence_registry_expected_blocked",
                [python, "scripts/validate_evidence_registry.py", "--stage", "pre_onnx"],
                accepted_exit_codes={2},
            ),
            _run_step(
                "formal_training_gate_expected_blocked",
                [python, "scripts/train_or_finetune.py"],
                accepted_exit_codes={2},
            ),
            _run_step(
                "formal_onnx_verification_expected_blocked",
                [python, "scripts/verify_onnx.py"],
                accepted_exit_codes={2},
            ),
            _run_step(
                "formal_rknn_calibration_expected_blocked",
                [python, "scripts/validate_rknn_calibration.py"],
                accepted_exit_codes={2},
            ),
            _run_step(
                "formal_release_gates_expected_blocked",
                [python, "scripts/check_release_gates.py"],
                accepted_exit_codes={2},
            ),
        ]
        failed = [step["name"] for step in steps if step["status"] != "PASS"]
        status = "PASS_ENGINEERING_CHECKS" if not failed else "FAIL_ENGINEERING_CHECKS"
        payload = {
            "schema_version": "1.0.0",
            "generated_at": datetime.now(UTC).isoformat(),
            "status": status,
            "state_invariants": "PASS",
            "manifest_check_before_run": manifest_check,
            "steps": steps,
            "failed_steps": failed,
            "formal_product_gates_unchanged": True,
        }
        _atomic_json(RUN_REPORT, payload)
        progress = {
            "timestamp": payload["generated_at"],
            "status": status,
            "report": RUN_REPORT.relative_to(ROOT).as_posix(),
        }
        with PROGRESS_PATH.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(progress, ensure_ascii=False) + "\n")
        if not failed:
            state["updated_at"] = datetime.now(UTC).isoformat()
            state["last_completed_step"] = "resumable_engineering_quality_loop"
            state["next_step"] = "formal_data_acquisition_or_remaining_engineering_audit"
            state.setdefault("engineering_checks", {})["latest_loop"] = {
                "status": status,
                "report": RUN_REPORT.relative_to(ROOT).as_posix(),
            }
            pytest_step = next(step for step in steps if step["name"] == "pytest")
            passed_tests = pytest_step.get("passed_tests", "unknown")
            state.setdefault("evidence", {})["automated_tests"] = (
                f"{passed_tests} passed; Ruff passed; pip check passed; environment PASS"
            )
            state["evidence"]["engineering_security"] = (
                "reports/engineering_security_test_report.json"
            )
            state["evidence"]["annotation_quality_gate"] = (
                "reports/annotation_quality.json"
            )
            state["evidence"]["annotation_contract"] = (
                "configs/annotation_manifest.schema.json"
            )
            state["evidence"]["official_model_integrity"] = (
                "models/official_pretrained/manifest.json"
            )
            state["evidence"]["release_manifest_contract"] = (
                "configs/release_manifest.schema.json"
            )
            state["evidence"]["formal_evidence_registry_gate"] = (
                "reports/evidence_registry_validation.json"
            )
            state["evidence"]["evidence_registry_contract"] = (
                "configs/evidence_registry.schema.json"
            )
            state["evidence"]["onnx_alignment_gate"] = "reports/onnx_alignment.json"
            state["evidence"]["onnx_alignment_contract"] = (
                "configs/onnx_alignment_contract.schema.json"
            )
            state["evidence"]["rknn_calibration_gate"] = (
                "reports/rknn_calibration_validation.json"
            )
            state["evidence"]["rknn_calibration_contract"] = (
                "configs/rknn_calibration_manifest.schema.json"
            )
            state["evidence"]["privacy_log_scan"] = "reports/privacy_log_scan.json"
            state["evidence"]["latest_loop"] = "reports/latest_loop_run.json"
            _atomic_json(STATE_PATH, state)
            _run_step("file_manifest", [python, "scripts/update_file_manifest.py"])
        print(json.dumps({"status": status, "failed_steps": failed}))
        return 0 if not failed else 2
    finally:
        LOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
