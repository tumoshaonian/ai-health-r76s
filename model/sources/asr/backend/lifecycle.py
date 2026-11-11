"""FastAPI construction and voice worker lifecycle."""

from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.reminder_store import ReminderStore
from backend.routes.reminders import router as reminders_router
from backend.routes.voice import router as voice_router
from backend.storage import Storage


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REMINDERS = ROOT / "config" / "reminders.json"
DEFAULT_TTS_MODEL = ROOT / "models" / "sherpa" / "vits-melo-tts-zh_en"


def _build_production_machine(reminder_path: Path):
    from runtime.asr_engine import DEFAULT_MODEL, MEASUREMENT_ENDPOINT, StreamingModel
    from tts.melo import TTS
    from voicebox.audio import MicrophoneSpeechInput
    from voicebox.button import KeyboardButton
    from voicebox.led import MockLED
    from voicebox.state_machine import TTS_PHRASES, VoiceStateMachine

    model = StreamingModel(DEFAULT_MODEL, "cpu", endpoint_profile=MEASUREMENT_ENDPOINT)
    tts_model = Path(os.environ.get("HEALTHBOX_TTS_MODEL_DIR", str(DEFAULT_TTS_MODEL)))
    tts = TTS(tts_model)
    tts.precache(tuple(TTS_PHRASES.values()))
    storage = Storage()
    return VoiceStateMachine(
        speech_input=MicrophoneSpeechInput(model),
        storage_callback=storage.save,
        button=KeyboardButton(),
        led=MockLED(),
        tts=tts,
        reminder_path=reminder_path,
    )


def create_app(
    machine_factory: Callable[[Path], object] | None = None,
    reminder_path: Path | None = None,
) -> FastAPI:
    path = Path(reminder_path or DEFAULT_REMINDERS)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        machine = (machine_factory or _build_production_machine)(path)
        app.state.voice_machine = machine
        thread = threading.Thread(target=machine.run, name="voice-state-machine", daemon=True)
        machine.attach_thread(thread)
        app.state.voice_thread = thread
        thread.start()
        try:
            yield
        finally:
            machine.shutdown()
            thread.join(timeout=5.0)

    app = FastAPI(title="家庭健康盒子", version="3.0", lifespan=lifespan)
    app.state.voice_machine = None
    app.state.reminder_store = ReminderStore(path)
    app.include_router(voice_router)
    app.include_router(reminders_router)

    token = os.environ.get("HEALTHBOX_API_TOKEN", "").strip()
    if token:
        @app.middleware("http")
        async def require_device_token(request: Request, call_next):
            if request.url.path.startswith("/api/"):
                supplied = request.headers.get("authorization", "")
                if supplied != f"Bearer {token}":
                    return JSONResponse({"detail": "未授权设备"}, status_code=401)
            return await call_next(request)

    return app
