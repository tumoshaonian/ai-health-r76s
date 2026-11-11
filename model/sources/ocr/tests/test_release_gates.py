from __future__ import annotations

from health_ocr.release_gates import final_acceptance_errors, onnx_gate_errors, rknn_gate_errors


def test_product_export_and_acceptance_are_fail_closed() -> None:
    onnx_errors = onnx_gate_errors()
    assert "product_model_not_frozen" in onnx_errors
    assert "pre_onnx_evidence_registry_invalid" in onnx_errors
    assert "authorized_real_rknn_calibration_receipt_missing" in rknn_gate_errors()
    errors = final_acceptance_errors()
    assert "rk3568_real_device_report_missing" in errors
    assert "pre_release_evidence_registry_invalid" in errors
    assert errors
