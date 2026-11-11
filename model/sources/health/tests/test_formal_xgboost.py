from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from health_model import formal_mlp, formal_xgboost
from health_model.formal_mlp import P2MLPConfig, train_formal_p2_mlp
from health_model.formal_xgboost import P1XGBoostConfig, train_formal_p1_xgboost
from health_model.model_selection import SELECTION_SCOPE
from health_model.nhanes import LABELS
from health_model.product_training import registered_input_snapshot


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _frame(prefix: str, splits: list[str]) -> pd.DataFrame:
    size = len(splits)
    return pd.DataFrame(
        {
            "person_id": [f"SOFTWARE-P1-{prefix}-{index}" for index in range(size)],
            "split": splits,
            "source_center": [f"software-p1-{prefix}-center"] * size,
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
    development = external / "p1_development.csv"
    independent = external / "p1_independent.csv"
    _frame("dev", ["train"] * 4 + ["validation"] * 4 + ["test"] * 4).to_csv(
        development, index=False
    )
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
    path = root / "p1_product_data_manifest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_approval(root: Path) -> Path:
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
    payload = {
        "schema_version": "1.0.0",
        "scope": SELECTION_SCOPE,
        "approved": True,
        "permitted_phases": ["BASELINE", "P1", "P2"],
        "real_wearable_data_available": False,
        "phase_prerequisites": {},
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


def _candidate(root: Path, data_manifest: Path) -> tuple[Path, dict, dict]:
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


def _setup(tmp_path: Path, monkeypatch):
    data_manifest = _write_data_manifest(tmp_path)
    approval = _write_approval(tmp_path)
    candidate_path, gate, candidate_result = _candidate(tmp_path, data_manifest)
    monkeypatch.setattr(
        formal_xgboost, "validate_product_candidate", lambda *_args: candidate_result
    )
    monkeypatch.setattr(formal_xgboost, "bootstrap_intervals", _fast_ci)
    config = P1XGBoostConfig(
        max_rounds=2,
        patience=2,
        max_depth=1,
        learning_rate=0.1,
        min_child_weight=0.0,
        subsample=1.0,
        colsample_bytree=1.0,
        nthread=1,
    )
    return data_manifest, approval, candidate_path, gate, candidate_result, config


def test_p1_training_is_blocked_before_product_gate(tmp_path: Path) -> None:
    result = train_formal_p1_xgboost(
        tmp_path,
        tmp_path / "missing.json",
        None,
        {"status": "BLOCKED", "product_training_allowed": False, "errors": ["TEST"]},
        tmp_path / "missing-approval.json",
        P1XGBoostConfig(max_rounds=1, patience=1),
    )
    assert result["status"] == "BLOCKED"
    assert result["training_started"] is False
    assert result["product_model_complete"] is False
    assert not (tmp_path / "artifacts" / "product_training_staging").exists()


def test_p1_round_checkpoint_and_resume_are_complete(tmp_path: Path, monkeypatch) -> None:
    data, approval, candidate, gate, _, config = _setup(tmp_path, monkeypatch)
    interrupted = train_formal_p1_xgboost(
        tmp_path,
        data,
        candidate,
        gate,
        approval,
        config,
        stop_after_round=1,
    )
    assert interrupted["status"] == "INTERRUPTED"
    resume_root = tmp_path / interrupted["resume_dir"]
    state = json.loads((resume_root / "ht" / "state.json").read_text(encoding="utf-8"))
    assert {
        "booster_params",
        "config",
        "seed",
        "features",
        "run_binding",
        "last_model_sha256",
    }.issubset(state)
    assert _sha256(resume_root / "ht" / "last.ubj") == state["last_model_sha256"]

    completed = train_formal_p1_xgboost(
        tmp_path,
        data,
        candidate,
        gate,
        approval,
        config,
        resume_dir=Path(interrupted["resume_dir"]),
    )
    assert completed["status"] == "P1_XGBOOST_EXPERIMENT_CANDIDATE_COMPLETE"
    assert completed["candidate_only"] is True
    assert completed["formal_model_selection_complete"] is False
    assert completed["product_model_complete"] is False
    assert not resume_root.exists()
    for item in completed["tasks"].values():
        assert item["round_checkpoints"] == 2
        assert _sha256(tmp_path / item["checkpoint"]) == item["checkpoint_sha256"]
        assert _sha256(tmp_path / item["calibration"]) == item["calibration_sha256"]


def test_p1_resume_rejects_tampered_last_booster(tmp_path: Path, monkeypatch) -> None:
    data, approval, candidate, gate, _, config = _setup(tmp_path, monkeypatch)
    interrupted = train_formal_p1_xgboost(
        tmp_path,
        data,
        candidate,
        gate,
        approval,
        config,
        stop_after_round=1,
    )
    last_model = tmp_path / interrupted["resume_dir"] / "ht" / "last.ubj"
    last_model.write_bytes(last_model.read_bytes() + b"TAMPERED")
    result = train_formal_p1_xgboost(
        tmp_path,
        data,
        candidate,
        gate,
        approval,
        config,
        resume_dir=Path(interrupted["resume_dir"]),
    )
    assert result["status"] == "BLOCKED"
    assert "SHA256" in result["reason"] or any("SHA256" in error for error in result["errors"])


def test_completed_p1_manifest_unlocks_p2_in_sequence(tmp_path: Path, monkeypatch) -> None:
    data, approval, candidate, gate, candidate_result, _ = _setup(tmp_path, monkeypatch)
    p1 = train_formal_p1_xgboost(
        tmp_path,
        data,
        candidate,
        gate,
        approval,
        P1XGBoostConfig(
            max_rounds=1,
            patience=1,
            max_depth=1,
            learning_rate=0.1,
            min_child_weight=0.0,
            subsample=1.0,
            colsample_bytree=1.0,
            nthread=1,
        ),
    )
    assert p1["status"] == "P1_XGBOOST_EXPERIMENT_CANDIDATE_COMPLETE"
    p1_manifest = tmp_path / p1["run_manifest"]
    approval_payload = json.loads(approval.read_text(encoding="utf-8"))
    approval_payload["phase_prerequisites"] = {
        "P2": {
            "p1_status": "COMPLETED",
            "evidence_path": p1_manifest.relative_to(tmp_path).as_posix(),
            "evidence_sha256": _sha256(p1_manifest),
        }
    }
    approval.write_text(json.dumps(approval_payload), encoding="utf-8")
    monkeypatch.setattr(formal_mlp, "validate_product_candidate", lambda *_args: candidate_result)
    monkeypatch.setattr(formal_mlp, "bootstrap_intervals", _fast_ci)
    p2 = train_formal_p2_mlp(
        tmp_path,
        data,
        candidate,
        gate,
        approval,
        P2MLPConfig(
            max_epochs=1,
            patience=1,
            batch_size=4,
            hidden_sizes=(4, 2),
            weight_decay=0.0,
        ),
    )
    assert p2["status"] == "P2_MLP_EXPERIMENT_CANDIDATE_COMPLETE"
    assert p2["product_model_complete"] is False
