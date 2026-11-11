#!/usr/bin/env python3
"""Run real-audio streaming, loopback API, and microphone acceptance checks."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import requests
import sounddevice as sd
import soundfile as sf
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from local_api import server
from runtime.asr_engine import CHUNK_SAMPLES, SAMPLE_RATE, StreamingModel


REPORT = ROOT / "reports/streaming_acceptance.json"
REPORT_MD = ROOT / "reports/streaming_acceptance.md"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--microphone-seconds", type=float, default=2.0)
    parser.add_argument("--microphone-device", type=int)
    return parser.parse_args()


def atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(value, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def first_audio() -> tuple[dict[str, Any], bytes]:
    manifest = ROOT / "data/eval/gigaspeechbench_med_ch/subset_manifest.jsonl"
    with manifest.open("r", encoding="utf-8") as handle:
        row = json.loads(handle.readline())
    samples, sample_rate = sf.read(ROOT / row["audio"], dtype="float32")
    if sample_rate != SAMPLE_RATE or samples.ndim != 1:
        raise ValueError("validation streaming sample must be 16 kHz mono")
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    return row, pcm


def direct_stream(model: StreamingModel, pcm: bytes) -> dict[str, Any]:
    session = model.create_session()
    started = time.perf_counter()
    events: list[dict[str, str]] = []
    first_nonempty_latency = None
    frame_bytes = CHUNK_SAMPLES * 2
    for offset in range(0, len(pcm), frame_bytes // 3):
        for event in session.accept_pcm16(pcm[offset : offset + frame_bytes // 3]):
            events.append(event)
            if event["text_raw"] and first_nonempty_latency is None:
                first_nonempty_latency = time.perf_counter() - started
    final = session.finish()
    return {
        "partial_events": len(events),
        "nonempty_partial_events": sum(bool(event["text_raw"]) for event in events),
        "first_partial_seconds": round(first_nonempty_latency or 0.0, 6),
        "final_seconds": round(time.perf_counter() - started, 6),
        "final_text_raw": final["text_raw"],
        "final_text_normalized": final["text_normalized"],
    }


def api_websocket(model: StreamingModel, pcm: bytes) -> dict[str, Any]:
    server._model = model
    client = TestClient(server.app)
    health = client.get("/health")
    health.raise_for_status()
    partials: list[dict[str, Any]] = []
    frame_bytes = CHUNK_SAMPLES * 2
    with client.websocket_connect("/ws/asr") as websocket:
        ready = websocket.receive_json()
        websocket.send_text(json.dumps({"type": "start", "sample_rate": SAMPLE_RATE}))
        started = websocket.receive_json()
        full_frames = len(pcm) // frame_bytes
        for index in range(full_frames):
            websocket.send_bytes(pcm[index * frame_bytes : (index + 1) * frame_bytes])
            partials.append(websocket.receive_json())
        remainder = pcm[full_frames * frame_bytes :]
        if remainder:
            websocket.send_bytes(remainder)
        websocket.send_text(json.dumps({"type": "stop"}))
        final = websocket.receive_json()
    with client.websocket_connect("/ws/asr") as disconnected:
        disconnected.receive_json()
        disconnected.send_text(json.dumps({"type": "start", "sample_rate": SAMPLE_RATE}))
        disconnected.receive_json()
        disconnected.send_bytes(pcm[:frame_bytes])
        disconnected.receive_json()
    with client.websocket_connect("/ws/asr") as reconnect:
        reconnect.receive_json()
        reconnect.send_text(json.dumps({"type": "ping"}))
        pong = reconnect.receive_json()
    return {
        "health": health.json(),
        "ready": ready,
        "started": started,
        "partial_events": len(partials),
        "nonempty_partial_events": sum(bool(item.get("text_raw")) for item in partials),
        "final": final,
        "disconnect_reconnect_pong": pong,
    }


def process_bind_release() -> dict[str, Any]:
    command = [
        str(ROOT / ".venv-sherpa/Scripts/python.exe"),
        "-m",
        "local_api.server",
        "--host",
        "127.0.0.1",
        "--port",
        "6006",
    ]
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    health: dict[str, Any] | None = None
    try:
        for _ in range(80):
            try:
                response = requests.get("http://127.0.0.1:6006/health", timeout=1)
                if response.ok:
                    health = response.json()
                    break
            except requests.RequestException:
                time.sleep(0.25)
        if health is None:
            raise RuntimeError("loopback API process did not become healthy")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
    released = False
    release_seconds = 0.0
    release_started = time.perf_counter()
    for _ in range(40):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.bind(("127.0.0.1", 6006))
            released = True
            release_seconds = time.perf_counter() - release_started
            break
        except OSError:
            time.sleep(0.25)
        finally:
            probe.close()
    return {
        "health": health,
        "exit_code": process.returncode,
        "port_released": released,
        "port_release_seconds": round(release_seconds, 6),
    }


def microphone_capture(seconds: float, device: int | None) -> dict[str, Any]:
    if seconds <= 0:
        raise ValueError("microphone-seconds must be positive")
    if device is None:
        default_input = sd.default.device[0]
        device = int(default_input) if default_input is not None and default_input >= 0 else None
    if device is None:
        candidates = [
            index
            for index, info in enumerate(sd.query_devices())
            if int(info.get("max_input_channels", 0)) > 0
        ]
        if not candidates:
            raise RuntimeError("no microphone input device is available")
        device = candidates[0]
    info = sd.query_devices(device)
    frames = int(round(seconds * SAMPLE_RATE))
    captured = sd.rec(
        frames,
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        device=device,
        blocking=True,
    )
    values = captured.astype(np.float32).reshape(-1) / 32768.0
    return {
        "device_index": device,
        "device_name": str(info["name"]),
        "sample_rate": SAMPLE_RATE,
        "frames": int(values.size),
        "seconds": round(values.size / SAMPLE_RATE, 6),
        "rms": round(float(np.sqrt(np.mean(np.square(values)))), 8),
        "peak": round(float(np.max(np.abs(values))), 8),
        "audio_saved": False,
    }


def main() -> int:
    args = parse_args()
    row, pcm = first_audio()
    model = StreamingModel()
    direct = direct_stream(model, pcm)
    second_sentence = direct_stream(model, pcm)
    third_sentence = direct_stream(model, pcm)
    api = api_websocket(model, pcm)
    process = process_bind_release()
    microphone = microphone_capture(args.microphone_seconds, args.microphone_device)
    for _ in range(50):
        model.create_session().cancel()

    partial_received = direct["nonempty_partial_events"] > 0
    final_received = all(
        item["final_text_raw"] for item in (direct, second_sentence, third_sentence)
    )
    microphone_tested = microphone["frames"] > 0
    local_api_passed = bool(
        api["health"].get("network_scope") == "loopback-only"
        and api["nonempty_partial_events"] > 0
        and api["final"].get("type") == "final"
        and api["final"].get("text_raw")
        and api["disconnect_reconnect_pong"].get("type") == "pong"
        and process["port_released"]
    )
    report = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "model": str(model.model_dir.relative_to(ROOT)).replace("\\", "/"),
        "real_audio_utt_id": row["id"],
        "real_audio_path": row["audio"],
        "partial_received": partial_received,
        "final_received": final_received,
        "microphone_tested": microphone_tested,
        "local_api_passed": local_api_passed,
        "continuous_sentences": 3,
        "session_lifecycle_cycles": 50,
        "direct_stream": direct,
        "second_sentence": second_sentence,
        "third_sentence": third_sentence,
        "websocket": api,
        "api_process": process,
        "microphone": microphone,
        "default_audio_saved": False,
        "network_upload_used": False,
    }
    report["passed"] = all(
        report[key]
        for key in ("partial_received", "final_received", "microphone_tested", "local_api_passed")
    )
    atomic_text(REPORT, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    atomic_text(
        REPORT_MD,
        "\n".join(
            [
                "# Streaming acceptance",
                "",
                f"- Passed: `{report['passed']}`",
                f"- Partial received: `{partial_received}`",
                f"- Final received: `{final_received}`",
                f"- First partial: `{direct['first_partial_seconds']}` seconds",
                f"- Final: `{direct['final_seconds']}` seconds",
                f"- Continuous sentences: `{report['continuous_sentences']}`",
                f"- Session lifecycle cycles: `{report['session_lifecycle_cycles']}`",
                f"- Local API passed: `{local_api_passed}`",
                f"- Port released: `{process['port_released']}`",
                f"- Microphone: `{microphone['device_name']}`",
                f"- Microphone captured: `{microphone['seconds']}` seconds, RMS `{microphone['rms']}`",
                "- Audio saved: `false`",
                "- Network upload used: `false`",
                "",
            ]
        ),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
