from __future__ import annotations

from pathlib import Path

import pytest

from scripts.convert_onnx_to_rknn import ALLOWED_OUTPUT, PRODUCT_OUTPUT, safe_output_path
from scripts.test_rknn_device import REPORT_ROOT, safe_report_path


def test_rknn_output_must_stay_in_deploy_directory() -> None:
    valid = ALLOWED_OUTPUT / "software_test.rknn"
    assert safe_output_path(str(valid)) == valid.resolve()
    product = PRODUCT_OUTPUT / "run" / "ht.rknn"
    assert safe_output_path(str(product), product=True) == product.resolve()
    with pytest.raises(ValueError):
        safe_output_path(str(product))


def test_rknn_output_rejects_wrong_location_or_suffix(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        safe_output_path(str(tmp_path / "outside.rknn"))
    with pytest.raises(ValueError):
        safe_output_path(str(ALLOWED_OUTPUT / "not_a_model.txt"))


def test_rk3568_device_report_must_stay_in_evidence_directory(tmp_path: Path) -> None:
    assert (
        safe_report_path(str(REPORT_ROOT / "run" / "ht.json"))
        == (REPORT_ROOT / "run" / "ht.json").resolve()
    )
    with pytest.raises(ValueError):
        safe_report_path(str(tmp_path / "ht.json"))
    with pytest.raises(ValueError):
        safe_report_path(str(REPORT_ROOT / "run" / "ht.txt"))
