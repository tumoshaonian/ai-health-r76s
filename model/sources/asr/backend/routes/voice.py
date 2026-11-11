from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse


router = APIRouter()


@router.get("/api/voice/status")
def get_voice_status(request: Request):
    machine = getattr(request.app.state, "voice_machine", None)
    if machine is None or not machine.is_alive():
        return JSONResponse(
            {"status": "error", "message": "语音状态机线程未运行"}, status_code=500
        )
    return machine.status()
