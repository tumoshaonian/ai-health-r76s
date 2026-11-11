from __future__ import annotations

import asyncio
import hmac
import os
import threading
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.middleware.trustedhost import TrustedHostMiddleware

from health_ocr import __version__
from health_ocr.image_io import FileSafetyError
from health_ocr.ocr_engine import PaddleOCREngine, UnavailableOCREngine
from health_ocr.schemas import (
    API_VERSION,
    ConfirmationRequest,
    ConfirmedDocument,
    ErrorEnvelope,
    HealthModelInput,
    OCRAnalyzeResponse,
    OCRDocumentResult,
)
from health_ocr.service import OCRService, ServiceError
from health_ocr.validators import load_indicator_dictionary

ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = ROOT / "web"
AUTH_SCHEME = HTTPBearer(auto_error=False)
MODEL_BASE = ROOT / "models" / "official_pretrained" / "paddlex_cache" / "official_models"
PLACEHOLDER_TOKEN = "replace-with-a-random-local-token"  # noqa: S105
PLACEHOLDER_DATA_KEY = "replace-with-base64url-32-byte-random-key"  # noqa: S105


class SecurityHeadersMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                        (b"cross-origin-resource-policy", b"same-origin"),
                        (b"cache-control", b"no-store"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; script-src 'self'; style-src 'self'; "
                            b"img-src 'self' blob:; connect-src 'self'; object-src 'none'; "
                            b"base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
                        ),
                    ]
                )
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


class RequestBodyTooLarge(RuntimeError):
    pass


class RequestBodyLimitMiddleware:
    def __init__(self, app: Any, *, maximum_body_bytes: int) -> None:
        self.app = app
        self.maximum_body_bytes = maximum_body_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                response = error_response(
                    "invalid_content_length",
                    "请求长度字段无效。",
                    http_status=400,
                )
                await response(scope, receive, send)
                return
            if declared_length < 0 or declared_length > self.maximum_body_bytes:
                response = error_response(
                    "request_body_too_large",
                    "请求体超过本地安全上限。",
                    http_status=413,
                )
                await response(scope, receive, send)
                return
        received = 0

        async def limited_receive() -> dict[str, Any]:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.maximum_body_bytes:
                    raise RequestBodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except RequestBodyTooLarge:
            response = error_response(
                "request_body_too_large",
                "请求体超过本地安全上限。",
                http_status=413,
            )
            await response(scope, receive, send)

def error_response(
    code: str,
    message: str,
    *,
    http_status: int,
    retryable: bool = False,
) -> JSONResponse:
    payload = ErrorEnvelope(error_code=code, message=message, retryable=retryable)
    return JSONResponse(status_code=http_status, content=payload.model_dump(mode="json"))


def create_app(
    service: OCRService | None = None,
    *,
    local_token: str | None = None,
    maximum_concurrency: int = 2,
    request_timeout_seconds: float = 30.0,
) -> FastAPI:
    runtime_service = service or OCRService(UnavailableOCREngine())
    configured_token = (
        local_token if local_token is not None else os.getenv("HEALTH_OCR_LOCAL_TOKEN")
    )
    semaphore = asyncio.Semaphore(maximum_concurrency)
    app = FastAPI(
        title="Family Health Examination Report OCR",
        version=API_VERSION,
        debug=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        RequestBodyLimitMiddleware,
        maximum_body_bytes=runtime_service.config.maximum_bytes + 64 * 1024,
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "testserver"],
    )
    app.add_middleware(SecurityHeadersMiddleware)

    async def require_local_token(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(AUTH_SCHEME)],
    ) -> None:
        if not configured_token or len(configured_token) < 24:
            raise HTTPException(status_code=503, detail="local_auth_not_configured")
        if (
            credentials is None
            or credentials.scheme.lower() != "bearer"
            or not hmac.compare_digest(credentials.credentials, configured_token)
        ):
            raise HTTPException(status_code=401, detail="invalid_local_token")

    protected = [Depends(require_local_token)]

    @app.exception_handler(ServiceError)
    async def handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
        del request
        status_code = 404 if exc.code in {"task_not_found", "task_access_denied"} else 422
        if exc.retryable:
            status_code = 503
        return error_response(
            exc.code,
            "请求无法安全完成，请检查输入或转人工处理。",
            http_status=status_code,
            retryable=exc.retryable,
        )

    @app.exception_handler(FileSafetyError)
    async def handle_file_error(request: Request, exc: FileSafetyError) -> JSONResponse:
        del request
        return error_response(
            exc.code,
            "文件未通过安全检查或不在支持范围内。",
            http_status=415,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        del request, exc
        return error_response(
            "invalid_request_schema",
            "请求结构或字段不符合当前 API Schema。",
            http_status=422,
        )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok_engineering",
            "api_version": API_VERSION,
            "module_version": __version__,
            "bind_scope": "local_only",
            "encrypted_task_storage": True,
            "persistent_data_key_configured": (
                runtime_service.persistent_data_key_configured
            ),
            "product_complete": False,
        }

    @app.get("/model/info")
    async def model_info() -> dict[str, Any]:
        definitions, dictionary_hash = load_indicator_dictionary()
        return {
            "api_version": API_VERSION,
            "ocr_engine": runtime_service.engine.name,
            "ocr_engine_version": runtime_service.engine.version,
            "synthetic_engineering_only": runtime_service.engine.synthetic_engineering_only,
            "supported_indicator_names": sorted(definitions),
            "indicator_dictionary_sha256": dictionary_hash,
            "confirmation_required": True,
            "encrypted_task_storage": True,
            "persistent_data_key_configured": (
                runtime_service.persistent_data_key_configured
            ),
            "clinical_diagnosis": False,
            "product_complete": False,
        }

    @app.get("/openapi.json", dependencies=protected, include_in_schema=False)
    async def protected_openapi() -> JSONResponse:
        return JSONResponse(app.openapi())

    @app.get("/", include_in_schema=False)
    async def web_index() -> Response:
        return Response(
            (WEB_ROOT / "index.html").read_bytes(), media_type="text/html; charset=utf-8"
        )

    @app.get("/app.js", include_in_schema=False)
    async def web_script() -> Response:
        return Response(
            (WEB_ROOT / "app.js").read_bytes(), media_type="text/javascript; charset=utf-8"
        )

    @app.get("/style.css", include_in_schema=False)
    async def web_style() -> Response:
        return Response((WEB_ROOT / "style.css").read_bytes(), media_type="text/css; charset=utf-8")

    @app.post(
        "/ocr/analyze", dependencies=protected, response_model=OCRAnalyzeResponse
    )
    async def analyze(file: Annotated[UploadFile, File(...)]) -> dict[str, Any]:
        maximum = runtime_service.config.maximum_bytes
        try:
            data = await file.read(maximum + 1)
        finally:
            await file.close()
        cancel_event = threading.Event()
        async with semaphore:
            try:
                result = await asyncio.wait_for(
                    asyncio.to_thread(
                        runtime_service.analyze_bytes,
                        data,
                        original_filename=file.filename,
                        declared_content_type=file.content_type,
                        cancel_event=cancel_event,
                    ),
                    timeout=request_timeout_seconds,
                )
            except TimeoutError as exc:
                cancel_event.set()
                raise ServiceError("ocr_request_timeout", retryable=True) from exc
        return result.model_dump(mode="json")

    @app.post("/ocr/confirm", dependencies=protected, response_model=ConfirmedDocument)
    async def confirm(
        task_id: str,
        body: ConfirmationRequest,
        task_access_token: Annotated[
            str,
            Header(
                alias="X-OCR-Task-Token",
                min_length=43,
                max_length=43,
                pattern=r"^[A-Za-z0-9_-]{43}$",
            ),
        ],
    ) -> dict[str, Any]:
        result = await asyncio.to_thread(
            runtime_service.confirm,
            task_id,
            body,
            task_access_token=task_access_token,
        )
        return result.model_dump(mode="json")

    @app.get(
        "/ocr/task/{task_id}",
        dependencies=protected,
        response_model=OCRDocumentResult | ConfirmedDocument,
    )
    async def get_task(
        task_id: str,
        task_access_token: Annotated[
            str,
            Header(
                alias="X-OCR-Task-Token",
                min_length=43,
                max_length=43,
                pattern=r"^[A-Za-z0-9_-]{43}$",
            ),
        ],
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            runtime_service.get_task,
            task_id,
            task_access_token=task_access_token,
        )

    @app.delete(
        "/ocr/task/{task_id}",
        dependencies=protected,
        status_code=status.HTTP_204_NO_CONTENT,
    )
    async def delete_task(
        task_id: str,
        task_access_token: Annotated[
            str,
            Header(
                alias="X-OCR-Task-Token",
                min_length=43,
                max_length=43,
                pattern=r"^[A-Za-z0-9_-]{43}$",
            ),
        ],
    ) -> Response:
        await asyncio.to_thread(
            runtime_service.delete_task,
            task_id,
            task_access_token=task_access_token,
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post(
        "/ocr/task/{task_id}/prepare-health-model-input",
        dependencies=protected,
        response_model=HealthModelInput,
    )
    async def prepare_health_model_input(
        task_id: str,
        task_access_token: Annotated[
            str,
            Header(
                alias="X-OCR-Task-Token",
                min_length=43,
                max_length=43,
                pattern=r"^[A-Za-z0-9_-]{43}$",
            ),
        ],
    ) -> dict[str, Any]:
        result = await asyncio.to_thread(
            runtime_service.prepare_health_model_input,
            task_id,
            task_access_token=task_access_token,
        )
        return result.model_dump(mode="json")

    return app


app = create_app()


def configured_request_timeout_seconds() -> float:
    """Return the bounded OCR request timeout configured for this runtime."""
    raw_value = os.getenv("HEALTH_OCR_REQUEST_TIMEOUT_SECONDS", "30")
    try:
        timeout = float(raw_value)
    except ValueError as exc:
        raise RuntimeError(
            "HEALTH_OCR_REQUEST_TIMEOUT_SECONDS must be a number"
        ) from exc
    if not 1.0 <= timeout <= 600.0:
        raise RuntimeError(
            "HEALTH_OCR_REQUEST_TIMEOUT_SECONDS must be between 1 and 600 seconds"
        )
    return timeout


def main() -> None:
    host = os.getenv("HEALTH_OCR_BIND_HOST", "127.0.0.1")
    if host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("production entrypoint only permits local binding")
    token = os.getenv("HEALTH_OCR_LOCAL_TOKEN", "")
    if len(token) < 24 or token == PLACEHOLDER_TOKEN:
        raise RuntimeError("HEALTH_OCR_LOCAL_TOKEN is not securely configured")
    encoded_data_key = os.getenv("HEALTH_OCR_DATA_KEY", "")
    if not encoded_data_key or encoded_data_key == PLACEHOLDER_DATA_KEY:
        raise RuntimeError("HEALTH_OCR_DATA_KEY is not securely configured")
    engine = PaddleOCREngine(
        detection_model_dir=MODEL_BASE / "PP-OCRv5_mobile_det",
        recognition_model_dir=MODEL_BASE / "PP-OCRv5_mobile_rec",
        cache_dir=ROOT / "models" / "official_pretrained" / "paddlex_cache",
    )
    service = OCRService(engine)
    if not service.persistent_data_key_configured:
        raise RuntimeError("HEALTH_OCR_DATA_KEY is not securely configured")
    runtime_app = create_app(
        service=service,
        local_token=token,
        request_timeout_seconds=configured_request_timeout_seconds(),
    )
    port = int(os.getenv("HEALTH_OCR_BIND_PORT", "8765"))
    uvicorn.run(runtime_app, host=host, port=port, reload=False, access_log=False)


if __name__ == "__main__":
    main()
