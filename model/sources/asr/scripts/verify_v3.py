"""Fail-closed V3 verifier: software and external product gates are separate."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv-sherpa" / "Scripts" / "python.exe"
REQUIRED = (
    "V3_PRODUCTION_LOOP.md",
    "V3_USER_GUIDE.md",
    "THIRD_PARTY_NOTICES.md",
    "third_party/X-ASR-LICENSE",
    "third_party/SHERPA-ONNX-LICENSE",
    "third_party/MELOTTS-LICENSE",
    "voicebox/state_machine.py",
    "voicebox/button.py",
    "voicebox/confirm.py",
    "voicebox/reminder.py",
    "voicebox/led.py",
    "tts/melo.py",
    "backend/server.py",
    "backend/lifecycle.py",
    "backend/models.py",
    "backend/storage.py",
    "backend/routes/voice.py",
    "backend/routes/reminders.py",
    "config/reminders.json",
    "scripts/start_box.sh",
    "scripts/preflight_rk3566.py",
    "scripts/manual_v3_acceptance.py",
)


def run(command: list[str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout, check=False,
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def json_gate(relative: str, requirements: dict[str, Any]) -> dict[str, Any]:
    path = ROOT / relative
    if not path.is_file():
        return {"passed": False, "reason": f"missing {relative}"}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"passed": False, "reason": f"invalid {relative}: {exc}"}
    failures = {key: expected for key, expected in requirements.items() if value.get(key) != expected}
    return {"passed": not failures, "failures": failures, "evidence": relative}


def check_tts_assets() -> dict[str, Any]:
    directory = ROOT / "models" / "sherpa" / "vits-melo-tts-zh_en"
    manifest_path = directory / "model_manifest.json"
    if not manifest_path.is_file():
        return {"passed": False, "reason": "official MeloTTS manifest/assets not installed"}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for item in manifest.get("files", []):
            path = directory / item["name"]
            if not path.is_file() or sha256(path) != item["sha256"].lower():
                return {"passed": False, "reason": f"TTS hash mismatch: {item['name']}"}
        if not manifest.get("files"):
            return {"passed": False, "reason": "empty TTS manifest"}
    except Exception as exc:
        return {"passed": False, "reason": f"invalid TTS manifest: {exc}"}
        smoke = json.loads((ROOT / "reports" / "v3_tts_smoke.json").read_text(encoding="utf-8"))
        if smoke.get("passed") is not True or smoke.get("audio_playback_tested") is not True:
            return {"passed": False, "reason": "real TTS synthesis/playback smoke is missing"}
    return {"passed": True, "manifest": str(manifest_path.relative_to(ROOT)), "license": manifest.get("license")}


def main() -> int:
    missing = [relative for relative in REQUIRED if not (ROOT / relative).is_file()]
    tests = run([str(PYTHON), "-m", "pytest", "-q", "--basetemp", str(ROOT / ".tmp" / "pytest-v3-verifier")])
    dependencies = run([str(PYTHON), "-m", "pip", "check"])
    result = {
        "passed": False,
        "software": {
            "required_files": {"passed": not missing, "missing": missing},
            "pytest": {"passed": tests.returncode == 0, "output": tests.stdout.strip()},
            "pip_check": {"passed": dependencies.returncode == 0, "output": (dependencies.stdout + dependencies.stderr).strip()},
            "software_pipeline": json_gate("reports/v3_software_pipeline_smoke.json", {"passed": True, "runs": 10, "confirm_runs": 6, "deny_runs": 2, "timeout_runs": 2}),
            "production_service": json_gate("reports/v3_service_smoke.json", {"passed": True, "api_crud_passed": True, "shutdown_thread_joined": True}),
        },
        "product_gates": {
            "melo_tts_assets_and_playback": check_tts_assets(),
            "rk3566_target": json_gate("reports/v3_rk3566_acceptance.json", {"passed": True}),
            "manual_voice_chain": json_gate("reports/v3_manual_voice_acceptance.json", {"passed": True, "runs": 10, "confirm_runs": 2, "deny_runs": 2, "timeout_runs": 2}),
            "physical_reminders": json_gate("reports/v3_physical_reminder_acceptance.json", {"passed": True, "plays": 5, "conflict_plays": 1}),
            "commercial_license": json_gate("reports/v3_commercial_license_review.json", {"passed": True}),
        },
    }
    result["software_passed"] = all(item["passed"] for item in result["software"].values())
    result["product_gates_passed"] = all(item["passed"] for item in result["product_gates"].values())
    result["passed"] = result["software_passed"] and result["product_gates_passed"]
    output = ROOT / "reports" / "v3_verification.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
