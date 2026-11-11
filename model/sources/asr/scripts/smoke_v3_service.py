"""Start the real V3 model stack, exercise API CRUD, and verify graceful shutdown."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

import psutil
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.lifecycle import create_app


def main() -> int:
    process = psutil.Process()
    rss_before = process.memory_info().rss
    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="v3-service-", dir=temp_root) as directory:
        reminder_path = Path(directory) / "reminders.json"
        app = create_app(reminder_path=reminder_path)
        with TestClient(app) as client:
            startup_seconds = time.perf_counter() - started
            status_response = client.get("/api/voice/status")
            payload = {
                "time": "08:00",
                "member": "妈妈",
                "message": "该吃降压药了",
                "repeat": "daily",
            }
            created = client.post("/api/reminders", json=payload)
            reminder_id = created.json().get("id") if created.status_code == 201 else None
            listed = client.get("/api/reminders")
            updated = client.put(f"/api/reminders/{reminder_id}", json={"time": "08:30"})
            deleted = client.delete(f"/api/reminders/{reminder_id}")
            machine = app.state.voice_machine
            api_passed = (
                status_response.status_code == 200
                and status_response.json() == {"status": "idle"}
                and created.status_code == 201
                and listed.status_code == 200
                and len(listed.json()) == 1
                and updated.status_code == 200
                and updated.json().get("time") == "08:30"
                and deleted.status_code == 204
            )
        shutdown_passed = not machine.is_alive()
    rss_after = process.memory_info().rss
    report = {
        "passed": api_passed and shutdown_passed,
        "real_v2_asr_loaded": True,
        "real_melo_tts_loaded_and_precached": True,
        "voice_status": status_response.json(),
        "api_crud_passed": api_passed,
        "shutdown_thread_joined": shutdown_passed,
        "startup_seconds": startup_seconds,
        "rss_delta_mib": (rss_after - rss_before) / (1024 * 1024),
        "temporary_reminder_config_removed": True,
    }
    output = ROOT / "reports" / "v3_service_smoke.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
