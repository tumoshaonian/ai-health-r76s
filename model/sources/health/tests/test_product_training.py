from __future__ import annotations

from pathlib import Path

from health_model.product_training import train_product_simple_baseline


def test_product_training_does_not_create_checkpoints_when_gate_is_blocked(
    tmp_path: Path,
) -> None:
    result = train_product_simple_baseline(
        tmp_path,
        tmp_path / "missing_manifest.json",
        {
            "status": "BLOCKED",
            "product_training_allowed": False,
            "errors": ["SOFTWARE TEST: rights evidence missing"],
        },
    )

    assert result["status"] == "BLOCKED"
    assert result["training_started"] is False
    assert result["product_model_complete"] is False
    assert not (tmp_path / "checkpoints" / "product_candidates").exists()


def test_claimed_pass_without_machine_validation_cannot_start_training(
    tmp_path: Path,
) -> None:
    result = train_product_simple_baseline(
        tmp_path,
        tmp_path / "missing_manifest.json",
        {
            "status": "PASS",
            "product_training_allowed": True,
            "machine_data_validation": {"status": "FAIL"},
        },
    )

    assert result["status"] == "BLOCKED"
    assert result["training_started"] is False
    assert "机器数据校验" in result["reason"]
    assert not (tmp_path / "checkpoints" / "product_candidates").exists()


def test_claimed_pass_without_sample_size_approval_cannot_start_training(
    tmp_path: Path,
) -> None:
    result = train_product_simple_baseline(
        tmp_path,
        tmp_path / "missing_manifest.json",
        {
            "status": "PASS",
            "product_training_allowed": True,
            "machine_data_validation": {"status": "PASS"},
            "receipt_gate": {"status": "PASS"},
            "sample_size_gate": {"status": "BLOCKED"},
        },
    )

    assert result["status"] == "BLOCKED"
    assert result["training_started"] is False
    assert "样本量" in result["reason"]
    assert not (tmp_path / "checkpoints" / "product_candidates").exists()
