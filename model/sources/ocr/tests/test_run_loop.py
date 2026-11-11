from __future__ import annotations

import json

from scripts.run_loop import validate_state_invariants, verify_previous_manifest
from scripts.scan_privacy_logs import scan_logs


def test_loop_rejects_training_without_product_data() -> None:
    state = {
        "statuses": {
            "real_product_data_ready": "BLOCKED",
            "formal_training_started": True,
            "formal_training_complete": False,
            "product_complete": False,
        }
    }
    assert "formal_training_started_without_product_data" in validate_state_invariants(state)


def test_loop_rejects_false_product_completion() -> None:
    state = {
        "statuses": {
            "real_product_data_ready": "PASS",
            "product_complete": True,
            "final_product_acceptance": "BLOCKED",
            "product_onnx_complete": False,
            "product_rknn_complete": False,
            "rk3568_validation_complete": False,
        }
    }
    assert len(validate_state_invariants(state)) == 4


def test_loop_rejects_impossible_deployment_state_transitions() -> None:
    state = {
        "statuses": {
            "real_product_data_ready": "BLOCKED",
            "formal_training_started": False,
            "formal_training_complete": False,
            "development_test_complete": False,
            "independent_validation_complete": False,
            "product_onnx_complete": True,
            "product_rknn_complete": False,
            "rk3568_validation_complete": False,
            "final_product_acceptance": "BLOCKED",
            "product_complete": False,
        }
    }
    errors = validate_state_invariants(state)
    assert "product_onnx_invariant_failed:real_product_data_ready" in errors
    assert "product_onnx_invariant_failed:formal_training_complete" in errors

    state["statuses"].update(
        {
            "product_onnx_complete": False,
            "product_rknn_complete": True,
            "rk3568_validation_complete": True,
            "final_product_acceptance": "PASS",
        }
    )
    errors = validate_state_invariants(state)
    assert "product_rknn_without_product_onnx" in errors
    assert "rk3568_validation_without_product_rknn" not in errors


def test_manifest_is_checked_against_current_files() -> None:
    result = verify_previous_manifest()
    assert result["status"] in {"PASS", "DRIFT_DETECTED"}
    assert isinstance(result["changed"], list)


def test_privacy_scan_does_not_copy_sensitive_text_into_report(tmp_path) -> None:
    (tmp_path / "app.log").write_text("姓名：测试人物\n", encoding="utf-8")
    result = scan_logs(tmp_path)
    serialized = json.dumps(result, ensure_ascii=False)
    assert result["status"] == "FAIL"
    assert result["finding_count"] == 1
    assert "测试人物" not in serialized


def test_privacy_scan_detects_health_values_without_copying_them(tmp_path) -> None:
    (tmp_path / "app.log").write_text("lab result 6.8 mmol/L\n", encoding="utf-8")
    result = scan_logs(tmp_path)
    serialized = json.dumps(result, ensure_ascii=False)
    assert result["status"] == "FAIL"
    assert result["findings"][0]["categories"] == ["health_value_pattern"]
    assert "6.8" not in serialized


def test_privacy_scan_ignores_test_progress_percentage(tmp_path) -> None:
    (tmp_path / "test.log").write_text("tests passed [100%]\n", encoding="utf-8")
    result = scan_logs(tmp_path)
    assert result["status"] == "PASS"
    assert result["finding_count"] == 0
