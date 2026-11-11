from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")

from health_model import formal_mlp
from health_model.formal_mlp import P2MLPConfig, train_formal_p2_mlp
from health_model.model_selection import SELECTION_SCOPE
from health_model.nhanes import LABELS
from health_model.product_training import registered_input_snapshot


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _frame(prefix: str, splits: list[str]) -> pd.DataFrame:
    size = len(splits)
    return pd.DataFrame(
        {
            "person_id": [f"SOFTWARE-P2-{prefix}-{index}" for index in range(size)],
            "split": splits,
            "source_center": [f"software-p2-{prefix}-center"] * size,
            "region": ["software-test-region"] * size,
            "measurement_date": ["2026-01-01"] * size,
            "age": [30 + index for index in range(size)],
            "gender": ["female" if index % 2 else "male" for index in range(size)],
            "label_ht": [index % 2 for index in range(size)],
            "label_dm": [(index + 1) % 2 for index in range(size)],
            "label_heart": [index % 2 for index in range(size)],
            "label_stroke": [(index + 1) % 2 for index in range(size)],
            "label_source_ht": ["diagnosis"] * size,
            "label_source_dm": ["measurement"] * size,
            "label_source_heart": ["diagnosis"] * size,
            "label_source_stroke": ["diagnosis"] * size,
        }
    )


def _write_data_manifest(root: Path) -> Path:
    external = root / "data" / "external"
    external.mkdir(parents=True)
    development = external / "p2_development.csv"
    independent = external / "p2_independent.csv"
    _frame(
        "dev",
        ["train"] * 4 + ["validation"] * 4 + ["test"] * 4,
    ).to_csv(development, index=False)
    _frame("independent", ["external_center"] * 4).to_csv(independent, index=False)
    payload = {
        "schema_version": "1.0.0",
        "software_test_fixture": True,
        "datasets": [
            {
                "path": development.relative_to(root).as_posix(),
                "sha256": _sha256(development),
                "role": "development",
                "column_units": {"age": "year"},
            },
            {
                "path": independent.relative_to(root).as_posix(),
                "sha256": _sha256(independent),
                "role": "independent_validation",
                "column_units": {"age": "year"},
            },
        ],
    }
    path = root / "p2_product_data_manifest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_approval(root: Path, permit_p2: bool = True) -> Path:
    policy = {
        "primary_metric": "pr_auc",
        "minimum_paired_improvement_lower_bound": 0.01,
        "minimum_brier_reduction": 0.005,
        "minimum_ece_reduction": 0.005,
        "maximum_sensitivity_drop": 0.05,
        "maximum_specificity_drop": 0.05,
        "maximum_subgroup_sensitivity_drop": 0.05,
        "maximum_missingness_roc_auc_drop": 0.05,
    }
    waiver = root / "docs" / "compliance" / "p1_waiver_software_test.json"
    waiver.parent.mkdir(parents=True, exist_ok=True)
    waiver.write_text(
        json.dumps(
            {
                "phase": "P1",
                "decision": "WAIVED",
                "approved": True,
                "reason": "SOFTWARE TEST ONLY",
                "signed_by": "SOFTWARE-TEST-ONLY",
                "role": "SOFTWARE-TEST-ONLY",
                "signed_at": "2026-01-01",
                "approval_id": "SOFTWARE-TEST-ONLY",
                "no_fabricated_data_or_evidence": True,
            }
        ),
        encoding="utf-8",
    )
    payload = {
        "schema_version": "1.0.0",
        "scope": SELECTION_SCOPE,
        "approved": True,
        "permitted_phases": ["BASELINE", "P2"] if permit_p2 else ["BASELINE"],
        "real_wearable_data_available": False,
        "phase_prerequisites": {
            "P2": {
                "p1_status": "WAIVED",
                "evidence_path": waiver.relative_to(root).as_posix(),
                "evidence_sha256": _sha256(waiver),
            }
        },
        "task_policies": {task: policy for task in LABELS},
        "signed_by": "SOFTWARE-TEST-ONLY",
        "role": "SOFTWARE-TEST-ONLY",
        "signed_at": "2026-01-01",
        "approval_id": "SOFTWARE-TEST-ONLY",
        "no_fabricated_data_authorization_or_metrics": True,
    }
    path = root / "model_selection_approval.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _candidate(root: Path, data_manifest: Path) -> tuple[Path, dict, dict[str, object]]:
    path = (
        root
        / "checkpoints"
        / "product_candidates"
        / "simple_baseline"
        / "software-test"
        / "run_manifest.json"
    )
    path.parent.mkdir(parents=True)
    path.write_text("SOFTWARE TEST CANDIDATE BINDING\n", encoding="utf-8")
    result = {
        "status": "PASS",
        "candidate_ready_for_formal_selection": True,
        "product_data_gate_rechecked": True,
        "candidate_only": True,
        "formal_model_selection_complete": False,
        "product_model_complete": False,
        "manifest": path.relative_to(root).as_posix(),
        "manifest_sha256": _sha256(path),
        "input_snapshot": registered_input_snapshot(root, data_manifest),
        "independent_validation_splits": ["external_center"],
        "errors": [],
    }
    gate = {
        "status": "PASS",
        "product_training_allowed": True,
        "machine_data_validation": {"status": "PASS"},
        "software_test_fixture": True,
    }
    return path, gate, result


def _fast_ci(*_args, **_kwargs) -> dict[str, list[float]]:
    return {
        name: [0.0, 1.0]
        for name in ["roc_auc", "pr_auc", "f1", "balanced_accuracy", "brier", "ece"]
    }


def _setup_training(tmp_path: Path, monkeypatch):
    data_manifest = _write_data_manifest(tmp_path)
    approval = _write_approval(tmp_path)
    candidate_path, gate, candidate_result = _candidate(tmp_path, data_manifest)
    monkeypatch.setattr(formal_mlp, "validate_product_candidate", lambda *_args: candidate_result)
    monkeypatch.setattr(formal_mlp, "bootstrap_intervals", _fast_ci)
    config = P2MLPConfig(
        max_epochs=2,
        patience=2,
        batch_size=4,
        learning_rate=1e-3,
        weight_decay=0.0,
        hidden_sizes=(4, 2),
        seed=42,
    )
    return data_manifest, approval, candidate_path, gate, config


def test_p2_training_is_blocked_before_product_gate(tmp_path: Path) -> None:
    result = train_formal_p2_mlp(
        tmp_path,
        tmp_path / "missing-data-manifest.json",
        None,
        {
            "status": "BLOCKED",
            "product_training_allowed": False,
            "errors": ["SOFTWARE TEST: rights missing"],
        },
        tmp_path / "missing-approval.json",
        P2MLPConfig(max_epochs=1, patience=1),
    )
    assert result["status"] == "BLOCKED"
    assert result["training_started"] is False
    assert result["product_model_complete"] is False
    assert not (tmp_path / "artifacts" / "product_training_staging").exists()


def test_p2_training_requires_explicit_phase_approval(tmp_path: Path, monkeypatch) -> None:
    data_manifest = _write_data_manifest(tmp_path)
    approval = _write_approval(tmp_path, permit_p2=False)
    candidate_path, gate, candidate_result = _candidate(tmp_path, data_manifest)
    monkeypatch.setattr(formal_mlp, "validate_product_candidate", lambda *_args: candidate_result)
    result = train_formal_p2_mlp(
        tmp_path,
        data_manifest,
        candidate_path,
        gate,
        approval,
        P2MLPConfig(max_epochs=1, patience=1),
    )
    assert result["status"] == "BLOCKED"
    assert "未获批准" in result["reason"]
    assert not (tmp_path / "artifacts" / "product_training_staging").exists()


def test_p2_rejects_missing_p1_completion_or_signed_waiver(tmp_path: Path, monkeypatch) -> None:
    data_manifest = _write_data_manifest(tmp_path)
    approval = _write_approval(tmp_path)
    approval_payload = json.loads(approval.read_text(encoding="utf-8"))
    approval_payload["phase_prerequisites"] = {}
    approval.write_text(json.dumps(approval_payload), encoding="utf-8")
    candidate_path, gate, candidate_result = _candidate(tmp_path, data_manifest)
    monkeypatch.setattr(formal_mlp, "validate_product_candidate", lambda *_args: candidate_result)
    result = train_formal_p2_mlp(
        tmp_path,
        data_manifest,
        candidate_path,
        gate,
        approval,
        P2MLPConfig(max_epochs=1, patience=1),
    )
    assert result["status"] == "BLOCKED"
    assert "P1 前置实验顺序" in result["reason"]
    assert not (tmp_path / "artifacts" / "product_training_staging").exists()


def test_p2_epoch_checkpoint_and_resume_are_complete(tmp_path: Path, monkeypatch) -> None:
    data_manifest, approval, candidate_path, gate, config = _setup_training(tmp_path, monkeypatch)
    interrupted = train_formal_p2_mlp(
        tmp_path,
        data_manifest,
        candidate_path,
        gate,
        approval,
        config,
        stop_after_epoch=1,
    )
    assert interrupted["status"] == "INTERRUPTED"
    assert interrupted["training_started"] is True
    assert interrupted["product_model_complete"] is False
    resume_root = tmp_path / interrupted["resume_dir"]
    epoch_checkpoint = resume_root / "ht" / "epoch_0001.pt"
    state = torch.load(epoch_checkpoint, map_location="cpu", weights_only=False)
    assert {
        "model_state",
        "optimizer_state",
        "scheduler_state",
        "config",
        "seed",
        "features",
        "run_binding",
        "torch_rng_state",
    }.issubset(state)
    assert not (tmp_path / "checkpoints" / "product_candidates" / "formal_selection").exists()

    completed = train_formal_p2_mlp(
        tmp_path,
        data_manifest,
        candidate_path,
        gate,
        approval,
        config,
        resume_dir=Path(interrupted["resume_dir"]),
    )
    assert completed["status"] == "P2_MLP_EXPERIMENT_CANDIDATE_COMPLETE"
    assert completed["candidate_only"] is True
    assert completed["formal_model_selection_complete"] is False
    assert completed["product_model_complete"] is False
    assert set(completed["tasks"]) == set(LABELS)
    final_manifest = tmp_path / completed["run_manifest"]
    assert final_manifest.is_file()
    assert not resume_root.exists()
    for task, item in completed["tasks"].items():
        checkpoint = tmp_path / item["checkpoint"]
        assert checkpoint.is_file(), task
        assert _sha256(checkpoint) == item["checkpoint_sha256"]
        assert item["epoch_checkpoints"] == 2


def test_p2_resume_rejects_changed_training_config(tmp_path: Path, monkeypatch) -> None:
    data_manifest, approval, candidate_path, gate, config = _setup_training(tmp_path, monkeypatch)
    interrupted = train_formal_p2_mlp(
        tmp_path,
        data_manifest,
        candidate_path,
        gate,
        approval,
        config,
        stop_after_epoch=1,
    )
    changed = P2MLPConfig(
        max_epochs=3,
        patience=2,
        batch_size=4,
        hidden_sizes=(4, 2),
        weight_decay=0.0,
    )
    result = train_formal_p2_mlp(
        tmp_path,
        data_manifest,
        candidate_path,
        gate,
        approval,
        changed,
        resume_dir=Path(interrupted["resume_dir"]),
    )
    assert result["status"] == "BLOCKED"
    assert "已变化" in result["reason"]


def test_p2_preprocessing_rejects_nan_or_inf_parameters() -> None:
    frame = pd.DataFrame({"age": [30.0, np.inf], "gender": [1.0, 2.0]})
    with pytest.raises(FloatingPointError, match="Inf"):
        formal_mlp._fit_preprocessing(frame)
