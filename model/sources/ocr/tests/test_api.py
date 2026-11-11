from __future__ import annotations

import asyncio
import io
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw

from health_ocr.api import configured_request_timeout_seconds, create_app
from health_ocr.ocr_engine import StaticEngineeringEngine
from health_ocr.schemas import OCRLine
from health_ocr.service import OCRService

TOKEN = "a-secure-local-test-token-123456"  # noqa: S105 - non-secret test fixture


def test_runtime_request_timeout_is_bounded_and_configurable(monkeypatch) -> None:
    monkeypatch.setenv("HEALTH_OCR_REQUEST_TIMEOUT_SECONDS", "180")
    assert configured_request_timeout_seconds() == 180.0
    monkeypatch.setenv("HEALTH_OCR_REQUEST_TIMEOUT_SECONDS", "601")
    with pytest.raises(RuntimeError, match="between 1 and 600"):
        configured_request_timeout_seconds()


def png_bytes() -> bytes:
    image = Image.new("RGB", (800, 600), "white")
    draw = ImageDraw.Draw(image)
    for y in range(40, 560, 30):
        draw.line((20, y, 780, y), fill="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def client(tmp_path) -> TestClient:
    service = OCRService(
        StaticEngineeringEngine(
            pages={
                1: [
                    OCRLine(
                        text="尿酸 420 umol/L 参考范围 200-430",
                        confidence=0.98,
                        source_page=1,
                        source_box=[20, 40, 500, 80],
                    )
                ]
            }
        ),
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    return TestClient(create_app(service, local_token=TOKEN))


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_security_headers_and_protected_openapi(tmp_path) -> None:
    runtime = client(tmp_path)
    response = runtime.get("/health")
    assert response.status_code == 200
    assert response.json()["encrypted_task_storage"] is True
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "object-src 'none'" in response.headers["content-security-policy"]
    assert runtime.get("/openapi.json").status_code == 401
    assert runtime.get("/openapi.json", headers=auth()).status_code == 200


def test_ocr_routes_require_bearer_token(tmp_path) -> None:
    runtime = client(tmp_path)
    response = runtime.post(
        "/ocr/analyze", files={"file": ("report.png", png_bytes(), "image/png")}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "invalid_local_token"


def test_analyze_confirm_get_delete_flow(tmp_path) -> None:
    runtime = client(tmp_path)
    analyzed = runtime.post(
        "/ocr/analyze",
        files={"file": ("report.png", png_bytes(), "image/png")},
        headers=auth(),
    )
    assert analyzed.status_code == 200, analyzed.text
    result = analyzed.json()
    assert result["confirmed"] is False
    task_id = result["task_id"]
    task_headers = {**auth(), "X-OCR-Task-Token": result["task_access_token"]}
    confirmed = runtime.post(
        "/ocr/confirm",
        params={"task_id": task_id},
        headers=task_headers,
        json={
            "schema_version": "1.0.0",
            "confirmations": [
                {
                    "indicator_index": 0,
                    "standard_name": "uric_acid",
                    "corrected_value": 420,
                    "corrected_unit": "umol/L",
                    "modification_source": "user",
                }
            ],
            "excluded_indicator_indexes": [],
            "confirm_all_listed": True,
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "confirmed"
    assert runtime.get(f"/ocr/task/{task_id}", headers=task_headers).json()["status"] == "confirmed"
    assert runtime.delete(f"/ocr/task/{task_id}", headers=task_headers).status_code == 204
    assert runtime.get(f"/ocr/task/{task_id}", headers=task_headers).status_code == 404


def test_task_routes_require_matching_task_capability(tmp_path) -> None:
    runtime = client(tmp_path)
    analyzed = runtime.post(
        "/ocr/analyze",
        files={"file": ("report.png", png_bytes(), "image/png")},
        headers=auth(),
    )
    payload = analyzed.json()
    task_path = f"/ocr/task/{payload['task_id']}"
    assert runtime.get(task_path, headers=auth()).status_code == 422
    wrong_headers = {**auth(), "X-OCR-Task-Token": "x" * 43}
    denied = runtime.get(task_path, headers=wrong_headers)
    assert denied.status_code == 404
    assert denied.json()["error_code"] == "task_access_denied"
    correct_headers = {
        **auth(),
        "X-OCR-Task-Token": payload["task_access_token"],
    }
    loaded = runtime.get(task_path, headers=correct_headers)
    assert loaded.status_code == 200
    assert "task_access_token" not in loaded.json()


def test_health_model_handoff_requires_confirmation_and_stays_engineering_only(
    tmp_path,
) -> None:
    service = OCRService(
        StaticEngineeringEngine(pages={1: []}),
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    runtime = TestClient(create_app(service, local_token=TOKEN))
    analyzed = runtime.post(
        "/ocr/analyze",
        files={"file": ("report.png", png_bytes(), "image/png")},
        headers=auth(),
    ).json()
    task_id = analyzed["task_id"]
    task_headers = {
        **auth(),
        "X-OCR-Task-Token": analyzed["task_access_token"],
    }
    endpoint = f"/ocr/task/{task_id}/prepare-health-model-input"
    blocked = runtime.post(endpoint, headers=task_headers)
    assert blocked.status_code == 422
    assert blocked.json()["error_code"] == "task_not_confirmed"
    confirmed = runtime.post(
        "/ocr/confirm",
        params={"task_id": task_id},
        headers=task_headers,
        json={
            "schema_version": "1.0.0",
            "confirmations": [
                {
                    "indicator_index": None,
                    "standard_name": "fasting_glucose",
                    "corrected_value": 110,
                    "corrected_unit": "mg/dL",
                    "modification_source": "user",
                }
            ],
            "excluded_indicator_indexes": [],
            "confirm_all_listed": True,
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    handoff = runtime.post(endpoint, headers=task_headers)
    assert handoff.status_code == 200, handoff.text
    payload = handoff.json()
    assert payload["values"] == {"glucose": 110.0}
    assert payload["confirmed"] is True
    assert payload["missing_values_are_omitted_not_zero"] is True
    assert payload["health_model_product_schema_approved"] is False
    assert payload["medical_unit_conversion_approved"] is False
    assert payload["clinical_diagnosis"] is False
    events = [
        json.loads(line)
        for line in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    metadata_values = [
        value
        for event in events
        for key, value in event.items()
        if key != "timestamp"
    ]
    assert "ocr_health_model_handoff_prepared" in {
        event["event_code"] for event in events
    }
    assert all(value not in {110, 110.0, "110"} for value in metadata_values)


def test_spoofed_file_and_content_type_fail_closed(tmp_path) -> None:
    runtime = client(tmp_path)
    spoofed = runtime.post(
        "/ocr/analyze",
        files={"file": ("report.png", b"not an image", "image/png")},
        headers=auth(),
    )
    assert spoofed.status_code == 415
    mismatch = runtime.post(
        "/ocr/analyze",
        files={"file": ("report.pdf", png_bytes(), "application/pdf")},
        headers=auth(),
    )
    assert mismatch.status_code == 422


def test_untrusted_host_is_rejected(tmp_path) -> None:
    runtime = client(tmp_path)
    response = runtime.get("/health", headers={"Host": "attacker.invalid"})
    assert response.status_code == 400
    assert response.headers["x-content-type-options"] == "nosniff"


def test_request_body_limit_runs_before_multipart_parsing(tmp_path) -> None:
    runtime = client(tmp_path)
    maximum = 30_000_000
    response = runtime.post(
        "/ocr/analyze",
        content=b"x",
        headers={**auth(), "Content-Length": str(maximum + 1)},
    )
    assert response.status_code == 413
    assert response.json()["error_code"] == "request_body_too_large"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_timeout_cancels_late_persistence(tmp_path) -> None:
    class SlowEngine(StaticEngineeringEngine):
        def recognize(self, image, *, page_number):
            time.sleep(0.1)
            return super().recognize(image, page_number=page_number)

    task_root = tmp_path / "tasks"
    service = OCRService(
        SlowEngine(pages={1: []}),
        task_root=task_root,
        audit_path=tmp_path / "audit.jsonl",
    )
    runtime = TestClient(
        create_app(service, local_token=TOKEN, request_timeout_seconds=0.02)
    )
    response = runtime.post(
        "/ocr/analyze",
        files={"file": ("report.png", png_bytes(), "image/png")},
        headers=auth(),
    )
    assert response.status_code == 503
    assert response.json()["error_code"] == "ocr_request_timeout"
    time.sleep(0.15)
    assert list(task_root.iterdir()) == []


def test_overlong_filename_fails_closed(tmp_path) -> None:
    runtime = client(tmp_path)
    response = runtime.post(
        "/ocr/analyze",
        files={"file": (f"{'a' * 256}.png", png_bytes(), "image/png")},
        headers=auth(),
    )
    assert response.status_code == 422
    assert response.json()["error_code"] == "filename_too_long"


def test_old_client_schema_is_rejected(tmp_path) -> None:
    runtime = client(tmp_path)
    analyzed = runtime.post(
        "/ocr/analyze",
        files={"file": ("report.png", png_bytes(), "image/png")},
        headers=auth(),
    )
    response = runtime.post(
        "/ocr/confirm",
        params={"task_id": analyzed.json()["task_id"]},
        headers={
            **auth(),
            "X-OCR-Task-Token": analyzed.json()["task_access_token"],
        },
        json={
            "schema_version": "0.9.0",
            "confirmations": [
                {
                    "indicator_index": 0,
                    "standard_name": "uric_acid",
                    "corrected_value": 420,
                    "corrected_unit": "umol/L",
                    "modification_source": "user",
                }
            ],
            "confirm_all_listed": True,
        },
    )
    assert response.status_code == 422
    assert response.json()["error_code"] == "invalid_request_schema"


def test_concurrency_limit_serializes_ocr_work(tmp_path) -> None:
    class TrackingEngine(StaticEngineeringEngine):
        def __init__(self):
            super().__init__(pages={1: []})
            self.active = 0
            self.maximum_active = 0
            self.lock = threading.Lock()

        def recognize(self, image, *, page_number):
            with self.lock:
                self.active += 1
                self.maximum_active = max(self.maximum_active, self.active)
            try:
                time.sleep(0.05)
                return super().recognize(image, page_number=page_number)
            finally:
                with self.lock:
                    self.active -= 1

    engine = TrackingEngine()
    service = OCRService(
        engine,
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    app = create_app(service, local_token=TOKEN, maximum_concurrency=1)

    async def issue_requests() -> list[int]:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as async_client:
            async def post_one() -> int:
                response = await async_client.post(
                    "/ocr/analyze",
                    files={"file": ("report.png", png_bytes(), "image/png")},
                    headers=auth(),
                )
                return response.status_code

            return await asyncio.gather(post_one(), post_one())

    assert asyncio.run(issue_requests()) == [200, 200]
    assert engine.maximum_active == 1
