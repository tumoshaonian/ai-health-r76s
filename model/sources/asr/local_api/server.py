"""FastAPI loopback server for local streaming ASR."""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from runtime.asr_engine import DEFAULT_MODEL, SAMPLE_RATE, StreamingModel


ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT / "reports/local_api.log"
app = FastAPI(title="Family Health Local ASR", version="2.0.0")
_model: StreamingModel | None = None
_model_lock = asyncio.Lock()


async def get_model() -> StreamingModel:
    global _model
    if _model is None:
        async with _model_lock:
            if _model is None:
                _model = await asyncio.to_thread(StreamingModel, DEFAULT_MODEL, "cpu")
    return _model


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "family-health-local-asr",
        "sample_rate": SAMPLE_RATE,
        "model_loaded": _model is not None,
        "network_scope": "loopback-only",
    }


@app.websocket("/ws/asr")
async def websocket_asr(websocket: WebSocket) -> None:
    await websocket.accept()
    session = None
    try:
        await websocket.send_json(
            {"type": "ready", "sample_rate": SAMPLE_RATE, "encoding": "pcm_s16le"}
        )
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            payload = message.get("bytes")
            if payload is not None:
                if session is None:
                    model = await get_model()
                    session = model.create_session()
                events = await asyncio.to_thread(session.accept_pcm16, payload)
                for event in events:
                    await websocket.send_json(event)
                continue
            text = message.get("text")
            if text is None:
                continue
            import json

            command = json.loads(text)
            event_type = command.get("type")
            if event_type == "start":
                if int(command.get("sample_rate", SAMPLE_RATE)) != SAMPLE_RATE:
                    await websocket.send_json(
                        {"type": "error", "message": "only 16000 Hz PCM is supported"}
                    )
                    continue
                model = await get_model()
                session = model.create_session()
                await websocket.send_json({"type": "started"})
            elif event_type == "stop":
                if session is None:
                    await websocket.send_json({"type": "error", "message": "session not started"})
                else:
                    await websocket.send_json(await asyncio.to_thread(session.finish))
                    session = None
            elif event_type == "cancel":
                if session is not None:
                    await websocket.send_json(session.cancel())
                    session = None
                else:
                    await websocket.send_json(
                        {"type": "cancelled", "text_raw": "", "text_normalized": ""}
                    )
            elif event_type == "ping":
                await websocket.send_json({"type": "pong"})
            else:
                await websocket.send_json({"type": "error", "message": "unknown command"})
    except (WebSocketDisconnect, RuntimeError):
        logging.exception("ASR websocket disconnected or failed")
    except Exception as exc:  # send a structured failure when the socket is still open
        logging.exception("ASR websocket error")
        try:
            await websocket.send_json({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        except Exception:
            pass
    finally:
        if session is not None:
            session.cancel()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=6006)
    args = parser.parse_args()
    if args.host != "127.0.0.1":
        raise SystemExit("local API may only bind to 127.0.0.1")
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
