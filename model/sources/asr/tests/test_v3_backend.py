from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.lifecycle import create_app
from backend.reminder_store import ReminderStore
from backend.storage import Storage


class FakeMachine:
    def __init__(self):
        self.stop = threading.Event()
        self.thread = None
        self.reloads = 0

    def attach_thread(self, thread):
        self.thread = thread

    def run(self):
        self.stop.wait()

    def shutdown(self):
        self.stop.set()

    def is_alive(self):
        return self.thread is not None and self.thread.is_alive()

    def status(self):
        return {"status": "idle"}

    def reload_reminders(self):
        self.reloads += 1


def factory(path):
    return FakeMachine()


def test_voice_status_and_reminder_crud(tmp_path):
    app = create_app(factory, tmp_path / "reminders.json")
    with TestClient(app) as client:
        assert client.get("/api/voice/status").json() == {"status": "idle"}
        payload = {"time": "08:00", "member": "妈妈", "message": "该吃药了", "repeat": "daily"}
        created = client.post("/api/reminders", json=payload)
        assert created.status_code == 201
        reminder_id = created.json()["id"]
        assert reminder_id.startswith("rem_") and len(reminder_id) == 12
        assert client.get("/api/reminders").json()[0]["member"] == "妈妈"
        assert client.put(f"/api/reminders/{reminder_id}", json={"time": "09:00"}).json()["time"] == "09:00"
        assert client.put("/api/reminders/rem_deadbeef", json={"time": "09:00"}).status_code == 404
        assert client.delete(f"/api/reminders/{reminder_id}").status_code == 204
        assert client.delete("/api/reminders/rem_deadbeef").status_code == 404
        assert client.post("/api/reminders", json={**payload, "time": "29:99"}).status_code == 422


def test_reminder_store_concurrent_mutations_do_not_lose_records(tmp_path):
    store = ReminderStore(tmp_path / "reminders.json")

    def add(index):
        store.mutate(lambda records: records.append({"id": f"rem_{index:08x}"}))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(add, range(40)))
    assert len(store.load()) == 40


def test_wal_storage_contract(tmp_path):
    path = tmp_path / "healthbox.db"
    storage = Storage(path)
    record = {
        "member": "妈妈",
        "measured_on": "2026-08-10",
        "metric": "blood_pressure",
        "value": 120.0,
        "value_secondary": 80.0,
        "unit": "mmHg",
        "source": "voice",
        "source_text": "妈妈血压120/80",
        "confidence": 0.94,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    assert storage.save(record)
    assert storage.list_records()[0]["source"] == "voice"
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    with pytest.raises(ValueError):
        storage.save({**record, "metric": "heart_rate"})


def test_optional_device_token_protects_health_api(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTHBOX_API_TOKEN", "test-device-token")
    app = create_app(factory, tmp_path / "reminders.json")
    with TestClient(app) as client:
        assert client.get("/api/voice/status").status_code == 401
        response = client.get(
            "/api/voice/status",
            headers={"Authorization": "Bearer test-device-token"},
        )
        assert response.status_code == 200
