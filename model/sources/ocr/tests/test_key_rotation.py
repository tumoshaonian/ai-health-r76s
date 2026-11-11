from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw

from health_ocr.key_rotation import KeyRotationError, rotate_task_data_key
from health_ocr.ocr_engine import StaticEngineeringEngine
from health_ocr.schemas import OCRLine
from health_ocr.service import OCRService, ServiceError, key_rotation_lock_path

OLD_KEY = b"\x31" * 32
NEW_KEY = b"\x42" * 32


def _png() -> bytes:
    image = Image.new("RGB", (800, 600), "white")
    draw = ImageDraw.Draw(image)
    for y in range(40, 560, 30):
        draw.line((20, y, 780, y), fill="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _service(tmp_path, key: bytes) -> OCRService:
    return OCRService(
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
        data_key=key,
    )


def test_key_rotation_reencrypts_tasks_and_invalidates_old_key(tmp_path) -> None:
    old_service = _service(tmp_path, OLD_KEY)
    created = old_service.analyze_bytes(
        _png(), original_filename="report.png", declared_content_type="image/png"
    )
    count = rotate_task_data_key(
        tmp_path / "tasks",
        old_key=OLD_KEY,
        new_key=NEW_KEY,
        audit_path=tmp_path / "audit.jsonl",
    )
    assert count == 2
    with pytest.raises(ServiceError, match="task_access_denied"):
        _service(tmp_path, OLD_KEY).get_task(
            created.task_id, task_access_token=created.task_access_token
        )
    loaded = _service(tmp_path, NEW_KEY).get_task(
        created.task_id, task_access_token=created.task_access_token
    )
    assert loaded["task_id"] == created.task_id
    log = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "ocr_task_key_rotation_completed" in log
    assert created.task_access_token not in log


def test_key_rotation_failure_restores_old_root(tmp_path) -> None:
    old_service = _service(tmp_path, OLD_KEY)
    created = old_service.analyze_bytes(
        _png(), original_filename="report.png", declared_content_type="image/png"
    )

    def fail_after_move(phase: str) -> None:
        if phase == "old_root_moved":
            raise OSError("simulated switch failure")

    with pytest.raises(KeyRotationError, match="key_rotation_failed_and_rolled_back"):
        rotate_task_data_key(
            tmp_path / "tasks",
            old_key=OLD_KEY,
            new_key=NEW_KEY,
            audit_path=tmp_path / "audit.jsonl",
            _fault_hook=fail_after_move,
        )
    loaded = _service(tmp_path, OLD_KEY).get_task(
        created.task_id, task_access_token=created.task_access_token
    )
    assert loaded["task_id"] == created.task_id
    assert not key_rotation_lock_path(tmp_path / "tasks").exists()


def test_service_refuses_to_start_during_rotation(tmp_path) -> None:
    task_root = tmp_path / "tasks"
    task_root.mkdir()
    lock = key_rotation_lock_path(task_root)
    lock.write_text("offline rotation", encoding="ascii")
    with pytest.raises(ServiceError, match="task_key_rotation_in_progress") as caught:
        _service(tmp_path, OLD_KEY)
    assert caught.value.retryable is True
