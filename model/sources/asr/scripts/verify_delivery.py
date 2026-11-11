"""Verify the V2 lightweight Windows software delivery and report external gates."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv-sherpa" / "Scripts" / "python.exe"
FORBIDDEN = {"torch", "torchaudio", "funasr", "modelscope"}
REQUIRED = (
    "README.md",
    "USER_GUIDE.md",
    "API.md",
    "GOAL.md",
    "EVALS.md",
    "LOOP_STATE.md",
    "runtime/asr_engine.py",
    "extraction/extractor.py",
    "storage/database.py",
    "desktop/app.py",
    "scripts/setup_windows.bat",
    "scripts/start_desktop.bat",
    "scripts/start_api.bat",
    "requirements/requirements-runtime.txt",
    "requirements/requirements-runtime.lock.txt",
    "models/sherpa/model_manifest.json",
    "reports/sherpa_model_audit.md",
    "reports/sherpa_smoke_test.json",
    "reports/sherpa_med_ch_evaluation.json",
    "reports/streaming_acceptance.json",
    "reports/extraction_evaluation.json",
    "reports/desktop_ui_smoke.json",
    "reports/end_to_end_public_audio.json",
    "data/eval/family_health_prompts.jsonl",
)


def fail(message: str) -> None:
    raise RuntimeError(message)


def check_file(relative: str) -> Path:
    path = ROOT / relative
    if not path.is_file() or path.stat().st_size == 0:
        fail(f"Missing or empty file: {relative}")
    return path


def load_json(relative: str) -> dict[str, Any]:
    path = check_file(relative)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"Invalid JSON {relative}: {exc}")
    if not isinstance(value, dict):
        fail(f"Expected JSON object: {relative}")
    return value


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def run(command: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def check_environment() -> dict[str, Any]:
    check_file(".venv-sherpa/Scripts/python.exe")
    identity = run(
        [
            str(PYTHON),
            "-c",
            "import json,sys; print(json.dumps({'executable':sys.executable,'version':sys.version,'venv':sys.prefix!=sys.base_prefix}))",
        ]
    )
    if identity.returncode:
        fail(f"Sherpa environment is not runnable: {identity.stderr.strip()}")
    details = json.loads(identity.stdout)
    if not details["venv"] or "3.12" not in details["version"]:
        fail(f"Sherpa environment must be an isolated Python 3.12 venv: {details}")
    dependency_check = run([str(PYTHON), "-m", "pip", "check"])
    if dependency_check.returncode:
        fail(f"pip check failed: {dependency_check.stdout} {dependency_check.stderr}")
    packages_result = run([str(PYTHON), "-m", "pip", "list", "--format", "json"])
    packages = {item["name"].lower() for item in json.loads(packages_result.stdout)}
    forbidden = sorted(
        name for name in packages if name in FORBIDDEN or "cuda" in name or name.endswith("-gpu")
    )
    if forbidden:
        fail(f"Heavy/GPU packages found in .venv-sherpa: {forbidden}")
    return {**details, "package_count": len(packages), "forbidden_packages": forbidden}


def check_model() -> dict[str, Any]:
    manifest = load_json("models/sherpa/model_manifest.json")
    model_dir = ROOT / str(manifest["model_dir"])
    total = 0
    for item in manifest.get("files", []):
        path = model_dir / str(item["name"])
        check_file(path.relative_to(ROOT).as_posix())
        if path.stat().st_size != int(item["bytes"]):
            fail(f"Model size mismatch: {item['name']}")
        if sha256(path) != str(item["sha256"]).upper():
            fail(f"Model SHA256 mismatch: {item['name']}")
        total += path.stat().st_size
    if len(manifest.get("files", [])) < 5 or total != int(manifest["runtime_files_bytes"]):
        fail("Model manifest is incomplete")
    smoke = load_json("reports/sherpa_smoke_test.json")
    if smoke.get("passed") is not True or not smoke.get("final_text"):
        fail("Sherpa real-audio smoke test failed")
    return {
        "model_name": manifest["model_name"],
        "runtime_files_mib": manifest["runtime_files_mib"],
        "archive_retained": manifest["archive_retained"],
        "smoke_rtf": smoke["rtf"],
    }


def check_evaluations() -> dict[str, Any]:
    med = load_json("reports/sherpa_med_ch_evaluation.json")
    if (
        med.get("passed") is not True
        or int(med.get("samples", 0)) < 60
        or int(med.get("failures", -1)) != 0
        or int(med.get("empty_results", -1)) != 0
        or float(med.get("p95_rtf", 99)) >= 0.8
        or float(med.get("rss_after_evaluation_mb", 9999)) >= 2048
    ):
        fail("MED-CH evaluation does not meet the software preflight threshold")
    extraction = load_json("reports/extraction_evaluation.json")
    if (
        extraction.get("passed") is not True
        or float(extraction.get("accuracy", 0)) < 0.9
        or int(extraction.get("chat_false_positives", -1)) != 0
    ):
        fail("Health extraction evaluation failed")
    e2e = load_json("reports/end_to_end_public_audio.json")
    if (
        e2e.get("software_pipeline_passed") is not True
        or int(e2e.get("public_audio_nonempty", 0)) < 10
        or e2e.get("temporary_databases_removed") is not True
    ):
        fail("Public-audio/software confirmation pipeline failed")
    return {
        "med_ch_samples": med["samples"],
        "med_ch_cer": med["cer"],
        "med_ch_p95_rtf": med["p95_rtf"],
        "med_ch_rss_mb": med["rss_after_evaluation_mb"],
        "entity_recall": med.get("entity_recall"),
        "extraction_accuracy": extraction["accuracy"],
        "real_household_audio_pending": e2e.get("field_recording_pending", True),
    }


def check_runtime_and_ui() -> dict[str, Any]:
    streaming = load_json("reports/streaming_acceptance.json")
    required_true = ("passed", "partial_received", "final_received", "microphone_tested", "local_api_passed")
    if any(streaming.get(key) is not True for key in required_true):
        fail("Streaming acceptance failed")
    if (
        int(streaming.get("continuous_sentences", 0)) < 3
        or int(streaming.get("session_lifecycle_cycles", 0)) < 50
        or streaming.get("default_audio_saved") is not False
        or streaming.get("network_upload_used") is not False
    ):
        fail("Streaming lifecycle or privacy evidence is incomplete")
    ui = load_json("reports/desktop_ui_smoke.json")
    if ui.get("passed") is not True or ui.get("real_database_written") is not False:
        fail("Desktop confirmation UI smoke test failed")
    for relative in ("scripts/start_desktop.bat", "scripts/start_api.bat"):
        content = check_file(relative).read_text(encoding="utf-8").lower()
        if ".venv-sherpa" not in content or "models\\best" in content:
            fail(f"Launcher still points at the legacy runtime: {relative}")
    return {
        "continuous_sentences": streaming["continuous_sentences"],
        "session_lifecycle_cycles": streaming["session_lifecycle_cycles"],
        "microphone_device": streaming["microphone"]["device_name"],
        "ui_passed": ui["passed"],
    }


def check_tests_and_cleanup() -> dict[str, Any]:
    tests = run([str(PYTHON), "-m", "pytest", "-q"], timeout=300)
    if tests.returncode:
        fail(f"pytest failed:\n{tests.stdout}\n{tests.stderr}")
    forbidden_suffixes = (".tar.bz2", ".tar.gz", ".part", ".download")
    leftovers = [
        path.relative_to(ROOT).as_posix()
        for base in (ROOT / "models" / "sherpa", ROOT / "data" / "eval")
        for path in base.rglob("*")
        if path.is_file() and path.name.lower().endswith(forbidden_suffixes)
    ]
    leftovers.extend(
        path.relative_to(ROOT).as_posix()
        for path in ROOT.rglob(".source_tmp")
        if path.exists()
    )
    if leftovers:
        fail(f"Temporary archives/downloads remain: {leftovers}")
    retired_legacy_paths = [
        ROOT / ".venv-train",
        ROOT / ".venv-runtime",
        ROOT / "models" / "best",
        ROOT / "models" / "checkpoints",
        ROOT / "models" / "export",
        ROOT / "models" / "source",
    ]
    legacy_removed = {
        path.relative_to(ROOT).as_posix(): not path.exists()
        for path in retired_legacy_paths
    }
    if not all(legacy_removed.values()):
        fail(f"Retired FunASR artifacts still occupy the V2 delivery: {legacy_removed}")
    return {
        "pytest": tests.stdout.strip(),
        "temporary_archive_leftovers": leftovers,
        "retired_funasr_artifacts_removed": legacy_removed,
    }


def main() -> int:
    for relative in REQUIRED:
        check_file(relative)
    result = {
        "passed": False,
        "environment": check_environment(),
        "model": check_model(),
        "evaluations": check_evaluations(),
        "runtime_ui": check_runtime_and_ui(),
        "tests_cleanup": check_tests_and_cleanup(),
        "external_gates": {
            "three_participants_60_real_recordings": "pending human collection",
            "linux_x86_64_4gb_device": "pending target hardware",
            "thchs30_re_evaluation": "source audio and retired FunASR artifacts are not included",
            "gigaspeechbench_commercial_license": "human legal review required",
        },
    }
    result["passed"] = True
    json_path = ROOT / "reports" / "v2_delivery_verification.json"
    md_path = ROOT / "reports" / "v2_delivery_verification.md"
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(
        "\n".join(
            [
                "# V2 delivery verification",
                "",
                "- Windows software delivery: `passed`",
                f"- Tests: `{result['tests_cleanup']['pytest']}`",
                f"- MED-CH CER / P95 RTF: `{result['evaluations']['med_ch_cer']}` / `{result['evaluations']['med_ch_p95_rtf']}`",
                f"- Runtime model size: `{result['model']['runtime_files_mib']}` MiB",
                "- Temporary model/data archives left: `0`",
                "- Retired FunASR model/environments excluded: `true`",
                "",
                "## External gates",
                "",
                "- Three participants / 60 real household recordings: pending human collection.",
                "- x86_64 Linux 4 GB target device: pending hardware.",
                "- THCHS-30 rerun: source audio and retired FunASR artifacts are not included.",
                "- GigaSpeechBench commercial use: license review required.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[FAIL] {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
