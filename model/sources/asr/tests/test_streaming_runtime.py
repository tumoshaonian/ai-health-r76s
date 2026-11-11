from __future__ import annotations

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from local_api import server
from runtime.asr_engine import CHUNK_SAMPLES, StreamingSession, extract_text, normalize_text


class FakeOwner:
    def generate(self, samples: np.ndarray, cache: dict, is_final: bool) -> str:
        cache["calls"] = cache.get("calls", 0) + 1
        return "终" if is_final else "片"


class FakeModel:
    def create_session(self) -> StreamingSession:
        return StreamingSession(owner=FakeOwner())


def pcm(samples: int) -> bytes:
    return np.zeros(samples, dtype="<i2").tobytes()


def test_text_helpers() -> None:
    assert normalize_text(" 家 庭　健康 ") == "家庭健康"
    assert extract_text([{"text": "你好 "}]) == "你好"
    assert extract_text({"value": "完成"}) == "完成"
    assert extract_text(None) == ""


def test_streaming_session_partial_final_and_cancel() -> None:
    session = StreamingSession(owner=FakeOwner())
    events = session.accept_pcm16(pcm(CHUNK_SAMPLES))
    assert events == [{"type": "partial", "text_raw": "片", "text_normalized": "片"}]
    assert session.finish() == {
        "type": "final",
        "text_raw": "片终",
        "text_normalized": "片终",
    }
    with pytest.raises(RuntimeError):
        session.accept_pcm16(pcm(1))

    cancelled = StreamingSession(owner=FakeOwner())
    assert cancelled.cancel()["type"] == "cancelled"
    with pytest.raises(RuntimeError):
        cancelled.finish()


def test_streaming_session_rejects_odd_pcm() -> None:
    with pytest.raises(ValueError, match="even"):
        StreamingSession(owner=FakeOwner()).accept_pcm16(b"\x00")


def test_health_and_websocket_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "_model", FakeModel())
    client = TestClient(server.app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["network_scope"] == "loopback-only"

    with client.websocket_connect("/ws/asr") as websocket:
        assert websocket.receive_json()["type"] == "ready"
        websocket.send_text(json.dumps({"type": "start", "sample_rate": 16000}))
        assert websocket.receive_json()["type"] == "started"
        websocket.send_bytes(pcm(CHUNK_SAMPLES))
        assert websocket.receive_json()["type"] == "partial"
        websocket.send_text(json.dumps({"type": "stop"}))
        result = websocket.receive_json()
        assert result["type"] == "final"
        assert result["text_raw"] == "片终"


def test_websocket_rejects_wrong_sample_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "_model", FakeModel())
    with TestClient(server.app).websocket_connect("/ws/asr") as websocket:
        websocket.receive_json()
        websocket.send_text(json.dumps({"type": "start", "sample_rate": 8000}))
        assert websocket.receive_json() == {
            "type": "error",
            "message": "only 16000 Hz PCM is supported",
        }
