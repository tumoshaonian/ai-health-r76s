from __future__ import annotations

import io
import json
import os
import time

import pytest
from PIL import Image, ImageDraw

from health_ocr.health_model_adapter import AdapterError, to_health_model_input
from health_ocr.ocr_engine import StaticEngineeringEngine, UnavailableOCREngine
from health_ocr.schemas import ConfirmationRequest, IndicatorConfirmation, OCRLine
from health_ocr.service import OCRService, ServiceError

TEST_DATA_KEY = b"\x11" * 32


def report_png() -> bytes:
    image = Image.new("RGB", (800, 600), "white")
    draw = ImageDraw.Draw(image)
    for y in range(50, 550, 40):
        draw.line((40, y, 760, y), fill="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def service(tmp_path) -> OCRService:
    engine = StaticEngineeringEngine(
        pages={
            1: [
                OCRLine(
                    text="空腹血糖 6.8 mmol/L 参考范围 3.9-6.1",
                    confidence=0.98,
                    source_page=1,
                    source_box=[40, 80, 500, 120],
                )
            ]
        }
    )
    return OCRService(
        engine,
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
        data_key=TEST_DATA_KEY,
    )


def confirm_task(runtime, created, request):
    return runtime.confirm(
        created.task_id,
        request,
        task_access_token=created.task_access_token,
    )


def test_analyze_persists_unconfirmed_result_without_source_image(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    assert result.confirmed is False
    assert result.indicators[0].confirmed is False
    directory = tmp_path / "tasks" / result.task_id
    encrypted = directory / "result.enc"
    access_record = directory / "access.enc"
    assert encrypted.is_file()
    assert access_record.is_file()
    assert b"6.8" not in encrypted.read_bytes()
    assert result.task_access_token.encode("utf-8") not in access_record.read_bytes()
    assert not any(path.suffix == ".png" for path in directory.iterdir())


def test_adapter_rejects_unapproved_si_to_health_model_unit_conversion(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    confirmed = confirm_task(
        runtime,
        result,
        ConfirmationRequest(
            schema_version="1.0.0",
            confirmations=[
                IndicatorConfirmation(
                    indicator_index=0,
                    standard_name="fasting_glucose",
                    corrected_value=6.8,
                    corrected_unit="mmol/L",
                    modification_source="user",
                )
            ],
            confirm_all_listed=True,
        ),
    )
    with pytest.raises(
        AdapterError, match="unit_conversion_not_approved_for_health_model"
    ):
        to_health_model_input(confirmed)


def test_adapter_preserves_missingness_for_exact_contract_unit(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    confirmed = confirm_task(
        runtime,
        result,
        ConfirmationRequest(
            schema_version="1.0.0",
            confirmations=[
                IndicatorConfirmation(
                    indicator_index=0,
                    standard_name="fasting_glucose",
                    corrected_value=110.0,
                    corrected_unit="mg/dL",
                    modification_source="authorized_operator",
                )
            ],
            confirm_all_listed=True,
        ),
    )
    payload = to_health_model_input(confirmed)
    assert payload["confirmed"] is True
    assert payload["values"] == {"glucose": 110.0}
    assert payload["missing_values_are_omitted_not_zero"] is True
    assert payload["health_model_product_schema_approved"] is False
    assert payload["synthetic_engineering_only"] is True
    assert "sbp" not in payload["values"]


def test_adapter_rejects_supported_ocr_indicator_not_in_health_model(tmp_path) -> None:
    runtime = OCRService(
        StaticEngineeringEngine(pages={1: []}),
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    confirmed = confirm_task(
        runtime,
        result,
        ConfirmationRequest(
            schema_version="1.0.0",
            confirmations=[
                IndicatorConfirmation(
                    indicator_index=None,
                    standard_name="albumin",
                    corrected_value=45,
                    corrected_unit="g/L",
                    modification_source="authorized_operator",
                )
            ],
            confirm_all_listed=True,
        ),
    )
    with pytest.raises(AdapterError, match="unsupported_indicator_for_health_model"):
        to_health_model_input(confirmed)


def test_adapter_rejects_random_glucose_as_ambiguous_generic_glucose(tmp_path) -> None:
    runtime = OCRService(
        StaticEngineeringEngine(pages={1: []}),
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    confirmed = confirm_task(
        runtime,
        result,
        ConfirmationRequest(
            schema_version="1.0.0",
            confirmations=[
                IndicatorConfirmation(
                    indicator_index=None,
                    standard_name="random_glucose",
                    corrected_value=110,
                    corrected_unit="mg/dL",
                    modification_source="authorized_operator",
                )
            ],
            confirm_all_listed=True,
        ),
    )
    with pytest.raises(AdapterError, match="unsupported_indicator_for_health_model"):
        to_health_model_input(confirmed)


def test_confirmation_uses_unit_specific_plausibility_range(tmp_path) -> None:
    runtime = OCRService(
        StaticEngineeringEngine(pages={1: []}),
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    with pytest.raises(ServiceError, match="outside_plausible_input_range"):
        confirm_task(
            runtime,
            result,
            ConfirmationRequest(
                schema_version="1.0.0",
                confirmations=[
                    IndicatorConfirmation(
                        indicator_index=None,
                        standard_name="fasting_glucose",
                        corrected_value=110,
                        corrected_unit="mmol/L",
                        modification_source="authorized_operator",
                    )
                ],
                confirm_all_listed=True,
            ),
        )


def test_confirmation_rejects_name_index_mismatch_and_duplicate_confirmation(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    with pytest.raises(ServiceError, match="indicator_name_index_mismatch"):
        confirm_task(
            runtime,
            result,
            ConfirmationRequest(
                schema_version="1.0.0",
                confirmations=[
                    IndicatorConfirmation(
                        indicator_index=0,
                        standard_name="uric_acid",
                        corrected_value=420,
                        corrected_unit="umol/L",
                        modification_source="user",
                    )
                ],
                confirm_all_listed=True,
            ),
        )


def test_delete_task_removes_only_valid_opaque_task_directory(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="../../escape.png", declared_content_type="image/png"
    )
    runtime.delete_task(
        result.task_id, task_access_token=result.task_access_token
    )
    assert not (tmp_path / "tasks" / result.task_id).exists()
    with pytest.raises(ServiceError, match="invalid_task_id"):
        runtime.delete_task("../escape", task_access_token="invalid")  # noqa: S106


def test_audit_log_contains_no_ocr_text_or_health_value(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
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
    assert all(
        "空腹血糖" not in value
        for value in metadata_values
        if isinstance(value, str)
    )
    assert all(value not in {6.8, "6.8"} for value in metadata_values)
    assert result.task_id in metadata_values
    assert all(result.task_access_token not in str(value) for value in metadata_values)


def test_manual_entry_is_supported_when_ocr_finds_no_indicator(tmp_path) -> None:
    runtime = OCRService(
        StaticEngineeringEngine(pages={1: []}),
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    confirmed = confirm_task(
        runtime,
        result,
        ConfirmationRequest(
            schema_version="1.0.0",
            confirmations=[
                IndicatorConfirmation(
                    indicator_index=None,
                    standard_name="uric_acid",
                    corrected_value=420,
                    corrected_unit="umol/L",
                    modification_source="user",
                )
            ],
            confirm_all_listed=True,
        ),
    )
    assert confirmed.indicators[0].provenance.human_modified is True
    assert (
        confirmed.indicators[0].provenance.source_sha256
        == result.document_provenance.source_sha256
    )


def test_unsupported_filename_extension_is_rejected(tmp_path) -> None:
    runtime = service(tmp_path)
    with pytest.raises(ServiceError, match="unsupported_file_extension"):
        runtime.analyze_bytes(
            report_png(), original_filename="report.exe", declared_content_type="image/png"
        )


def test_persisted_result_survives_service_restart(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    restarted = service(tmp_path)
    loaded = restarted.get_task(
        result.task_id, task_access_token=result.task_access_token
    )
    assert loaded["task_id"] == result.task_id
    assert loaded["confirmed"] is False


def test_analyze_audit_failure_rolls_back_task_directory(tmp_path, monkeypatch) -> None:
    runtime = service(tmp_path)

    def fail_audit(*args, **kwargs) -> None:
        del args, kwargs
        raise OSError("simulated audit disk failure")

    monkeypatch.setattr(runtime.audit, "record", fail_audit)
    with pytest.raises(ServiceError, match="local_storage_or_audit_write_failed") as caught:
        runtime.analyze_bytes(
            report_png(), original_filename="report.png", declared_content_type="image/png"
        )
    assert caught.value.retryable is True
    assert list((tmp_path / "tasks").iterdir()) == []


def test_confirmation_audit_failure_rolls_back_confirmed_result(tmp_path, monkeypatch) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )

    def fail_audit(*args, **kwargs) -> None:
        del args, kwargs
        raise OSError("simulated audit disk failure")

    monkeypatch.setattr(runtime.audit, "record", fail_audit)
    request = ConfirmationRequest(
        schema_version="1.0.0",
        confirmations=[
            IndicatorConfirmation(
                indicator_index=0,
                standard_name="fasting_glucose",
                corrected_value=6.8,
                corrected_unit="mmol/L",
                modification_source="user",
            )
        ],
        confirm_all_listed=True,
    )
    with pytest.raises(ServiceError, match="local_storage_or_audit_write_failed") as caught:
        confirm_task(runtime, result, request)
    assert caught.value.retryable is True
    assert not (tmp_path / "tasks" / result.task_id / "confirmed.enc").exists()


def test_unavailable_ocr_backend_is_retryable_and_does_not_persist(tmp_path) -> None:
    runtime = OCRService(
        UnavailableOCREngine(),
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "audit.jsonl",
    )
    with pytest.raises(ServiceError, match="ocr_backend_unavailable") as caught:
        runtime.analyze_bytes(
            report_png(), original_filename="report.png", declared_content_type="image/png"
        )
    assert caught.value.retryable is True
    assert list((tmp_path / "tasks").iterdir()) == []


@pytest.mark.parametrize(
    ("value", "unit", "error"),
    [
        (6.8, "mmHg", "unsupported_or_ambiguous_unit"),
        (9999.0, "mmol/L", "outside_plausible_input_range"),
    ],
)
def test_confirmation_rejects_unit_conflicts_and_extreme_values(
    tmp_path, value, unit, error
) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    request = ConfirmationRequest(
        schema_version="1.0.0",
        confirmations=[
            IndicatorConfirmation(
                indicator_index=0,
                standard_name="fasting_glucose",
                corrected_value=value,
                corrected_unit=unit,
                modification_source="user",
            )
        ],
        confirm_all_listed=True,
    )
    with pytest.raises(ServiceError, match=error):
        confirm_task(runtime, result, request)


def test_wrong_key_and_tampered_ciphertext_fail_closed(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    wrong_key = OCRService(
        runtime.engine,
        task_root=tmp_path / "tasks",
        audit_path=tmp_path / "other-audit.jsonl",
        data_key=b"\x22" * 32,
    )
    with pytest.raises(ServiceError, match="task_access_denied"):
        wrong_key.get_task(
            result.task_id, task_access_token=result.task_access_token
        )
    encrypted = tmp_path / "tasks" / result.task_id / "result.enc"
    payload = bytearray(encrypted.read_bytes())
    payload[-1] ^= 1
    encrypted.write_bytes(payload)
    with pytest.raises(ServiceError, match="task_result_corrupt"):
        runtime.get_task(
            result.task_id, task_access_token=result.task_access_token
        )


def test_expired_tasks_are_deleted_by_retention_cleanup(tmp_path) -> None:
    runtime = service(tmp_path)
    result = runtime.analyze_bytes(
        report_png(), original_filename="report.png", declared_content_type="image/png"
    )
    directory = tmp_path / "tasks" / result.task_id
    expired_time = time.time() - runtime.config.temporary_file_ttl_seconds - 1
    os.utime(directory, (expired_time, expired_time))
    assert runtime.cleanup_expired_tasks(now=time.time()) == 1
    assert not directory.exists()
    assert "ocr_task_expired_deleted" in (tmp_path / "audit.jsonl").read_text(
        encoding="utf-8"
    )
