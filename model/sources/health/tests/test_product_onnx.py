from pathlib import Path

from health_model.product_onnx import export_selected_product_onnx


def test_product_onnx_export_is_blocked_before_formal_selection(tmp_path: Path) -> None:
    result = export_selected_product_onnx(
        tmp_path,
        tmp_path / "missing-product-data-manifest.json",
        {
            "status": "BLOCKED",
            "formal_model_selection_complete": False,
            "product_model_complete": False,
            "errors": ["SOFTWARE TEST: formal selection absent"],
        },
    )

    assert result["status"] == "BLOCKED"
    assert result["product_onnx_candidate_complete"] is False
    assert result["product_model_complete"] is False
    assert not (tmp_path / "deploy" / "product_candidates").exists()
    assert not (tmp_path / "artifacts" / "product_onnx_staging").exists()
