from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import xgboost as xgb

from health_model.model_selection import validate_model_selection_approval
from health_model.modeling import (
    apply_platt,
    binary_metrics,
    bootstrap_intervals,
    fit_platt,
    select_threshold,
    subgroup_metrics,
)
from health_model.nhanes import LABELS
from health_model.product_candidate import validate_product_candidate
from health_model.product_training import (
    _load_registered_frames,
    _normalize_model_features,
    _preflight_task_frames,
    file_sha256,
    registered_input_snapshot,
)

P1_XGBOOST_SCOPE = "商业授权中国目标人群正式数据 / P1 XGBoost实验候选 / 非最终产品模型"


@dataclass(frozen=True)
class P1XGBoostConfig:
    max_rounds: int = 250
    patience: int = 20
    max_depth: int = 3
    learning_rate: float = 0.05
    min_child_weight: float = 5.0
    subsample: float = 0.8
    colsample_bytree: float = 0.8
    reg_lambda: float = 1.0
    nthread: int = 4
    seed: int = 42

    def errors(self) -> list[str]:
        errors = []
        if not 1 <= self.max_rounds <= 5000:
            errors.append("max_rounds 必须在 1..5000")
        if not 1 <= self.patience <= self.max_rounds:
            errors.append("patience 必须在 1..max_rounds")
        if not 1 <= self.max_depth <= 16:
            errors.append("max_depth 必须在 1..16")
        for field, value, lower, upper, lower_open in [
            ("learning_rate", self.learning_rate, 0.0, 1.0, True),
            ("min_child_weight", self.min_child_weight, 0.0, 1e6, False),
            ("subsample", self.subsample, 0.0, 1.0, True),
            ("colsample_bytree", self.colsample_bytree, 0.0, 1.0, True),
            ("reg_lambda", self.reg_lambda, 0.0, 1e6, False),
        ]:
            valid = isinstance(value, (int, float)) and math.isfinite(float(value))
            valid = valid and (value > lower if lower_open else value >= lower) and value <= upper
            if not valid:
                errors.append(f"{field} 超出允许范围")
        if not 1 <= self.nthread <= 64:
            errors.append("nthread 必须在 1..64")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            errors.append("seed 必须为整数")
        return errors


def _blocked(
    reason: str,
    errors: list[str],
    *,
    training_started: bool = False,
    resume_dir: str | None = None,
) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "phase": "P1",
        "training_started": training_started,
        "candidate_only": True,
        "formal_model_selection_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
        "resume_dir": resume_dir,
    }


def _json_normalized(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload, ensure_ascii=False))


def _safe_resume_root(root: Path, resume_dir: Path) -> Path | None:
    allowed = (root / "artifacts" / "product_training_staging" / "formal_p1_xgboost").resolve()
    candidate = (resume_dir if resume_dir.is_absolute() else root / resume_dir).resolve()
    return candidate if allowed in candidate.parents else None


def _logloss(y: np.ndarray, probability: np.ndarray) -> float:
    clipped = np.clip(probability, 1e-7, 1 - 1e-7)
    value = float(-np.mean(y * np.log(clipped) + (1 - y) * np.log(1 - clipped)))
    if not math.isfinite(value):
        raise FloatingPointError("XGBoost validation logloss 包含 NaN/Inf")
    return value


def _load_booster(path: Path) -> xgb.Booster:
    booster = xgb.Booster()
    booster.load_model(path)
    return booster


def _load_completed_task(staging_root: Path, task: str) -> dict[str, Any] | None:
    task_dir = staging_root / task
    result_path = task_dir / "result.json"
    checkpoint = task_dir / "final_model.ubj"
    calibration = task_dir / "calibration.json"
    if not all(path.is_file() for path in [result_path, checkpoint, calibration]):
        return None
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if file_sha256(checkpoint) != result.get("checkpoint_sha256"):
        raise ValueError(f"{task}: 已完成 P1 checkpoint SHA256 不匹配")
    if file_sha256(calibration) != result.get("calibration_sha256"):
        raise ValueError(f"{task}: 已完成 P1 calibration SHA256 不匹配")
    return result


def train_formal_p1_xgboost(
    root: Path,
    product_data_manifest_path: Path,
    simple_candidate_manifest_path: Path | None,
    gate: dict[str, Any],
    approval_path: Path,
    config: P1XGBoostConfig | None = None,
    *,
    resume_dir: Path | None = None,
    stop_after_round: int | None = None,
) -> dict[str, Any]:
    config = config or P1XGBoostConfig()
    config_errors = config.errors()
    if config_errors:
        return _blocked("P1 XGBoost 配置非法", config_errors)
    if stop_after_round is not None and stop_after_round < 1:
        return _blocked("受控停止 round 非法", ["stop_after_round 必须大于0"])

    candidate = validate_product_candidate(
        root, product_data_manifest_path, simple_candidate_manifest_path, gate
    )
    if candidate.get("status") != "PASS":
        return _blocked("正式简单基线候选尚未通过完整门禁", candidate.get("errors", []))
    approval_validation = validate_model_selection_approval(approval_path)
    if approval_validation.get("status") != "PASS":
        return _blocked("正式选模实验计划尚未批准", approval_validation.get("errors", []))
    approval = approval_validation["approval"]
    if "P1" not in approval.get("permitted_phases", []):
        return _blocked("P1 XGBoost 实验阶段未获批准", ["permitted_phases 缺少 P1"])

    try:
        input_snapshot = registered_input_snapshot(root, product_data_manifest_path)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return _blocked("无法固化正式训练输入快照", [str(exc)])
    if candidate.get("input_snapshot") != input_snapshot:
        return _blocked("简单基线候选与当前正式输入快照不一致", [])
    try:
        development_raw, independent_raw = _load_registered_frames(root, product_data_manifest_path)
        development = _normalize_model_features(development_raw)
        independent = _normalize_model_features(independent_raw)
        task_frames, independent_splits = _preflight_task_frames(development, independent)
    except (OSError, ValueError, KeyError, pd.errors.ParserError) as exc:
        return _blocked("P1 XGBoost 训练前数据预检失败", [str(exc)])

    run_binding = _json_normalized(
        {
            "phase": "P1",
            "scope": P1_XGBOOST_SCOPE,
            "config": asdict(config),
            "input_snapshot": input_snapshot,
            "simple_candidate_manifest": candidate.get("manifest"),
            "simple_candidate_manifest_sha256": candidate.get("manifest_sha256"),
            "approval_path": approval_path.relative_to(root).as_posix()
            if root.resolve() in approval_path.resolve().parents
            else str(approval_path.resolve()),
            "approval_sha256": approval_validation.get("approval_sha256"),
        }
    )
    if resume_dir is None:
        run_id = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%dT%H%M%S%f%z")
        staging_root = (
            root / "artifacts" / "product_training_staging" / "formal_p1_xgboost" / run_id
        )
        staging_root.mkdir(parents=True, exist_ok=False)
        (staging_root / "run_binding.json").write_text(
            json.dumps(run_binding, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    else:
        staging_root = _safe_resume_root(root, resume_dir)
        if staging_root is None or not staging_root.is_dir():
            return _blocked("P1 恢复目录不存在或越界", [str(resume_dir)])
        run_id = staging_root.name
        try:
            stored_binding = json.loads(
                (staging_root / "run_binding.json").read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            return _blocked("P1 恢复目录缺少合法 run_binding", [str(exc)])
        if stored_binding != run_binding:
            return _blocked("P1 恢复运行的配置、数据、基线候选或批准材料已变化", [])

    resume_relative = staging_root.relative_to(root).as_posix()
    final_root = (
        root / "checkpoints" / "product_candidates" / "formal_selection" / "p1_xgboost" / run_id
    )
    task_results: dict[str, Any] = {}
    for task_index, task in enumerate(LABELS):
        completed = _load_completed_task(staging_root, task)
        if completed is not None:
            task_results[task] = completed
            continue
        frames = task_frames[task]
        features = frames["features"]
        label = f"label_{task}"
        train = frames["train"]
        validation = frames["validation"]
        train_y = train[label].astype(int).to_numpy()
        validation_y = validation[label].astype(int).to_numpy()
        dtrain = xgb.DMatrix(train[features], label=train_y, feature_names=features)
        dvalidation = xgb.DMatrix(validation[features], label=validation_y, feature_names=features)
        positives = int(train_y.sum())
        negatives = len(train_y) - positives
        params = {
            "objective": "binary:logistic",
            "eval_metric": "logloss",
            "tree_method": "hist",
            "max_depth": config.max_depth,
            "eta": config.learning_rate,
            "min_child_weight": config.min_child_weight,
            "subsample": config.subsample,
            "colsample_bytree": config.colsample_bytree,
            "lambda": config.reg_lambda,
            "scale_pos_weight": negatives / max(positives, 1),
            "seed": config.seed + task_index,
            "nthread": config.nthread,
        }
        task_dir = staging_root / task
        task_dir.mkdir(parents=True, exist_ok=True)
        last_model = task_dir / "last.ubj"
        best_model = task_dir / "best.ubj"
        state_path = task_dir / "state.json"
        booster: xgb.Booster | None = None
        start_round = 1
        best_loss = float("inf")
        best_round = 0
        rounds_without_improvement = 0
        if state_path.is_file() or last_model.is_file():
            if not state_path.is_file() or not last_model.is_file():
                return _blocked(
                    f"{task}: P1 恢复状态不完整",
                    [],
                    training_started=True,
                    resume_dir=resume_relative,
                )
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("run_binding") != run_binding or state.get("task") != task:
                return _blocked(
                    f"{task}: P1 恢复绑定不匹配",
                    [],
                    training_started=True,
                    resume_dir=resume_relative,
                )
            if file_sha256(last_model) != state.get("last_model_sha256"):
                return _blocked(
                    f"{task}: P1 last booster SHA256 不匹配",
                    [],
                    training_started=True,
                    resume_dir=resume_relative,
                )
            booster = _load_booster(last_model)
            start_round = int(state["round"]) + 1
            best_loss = float(state["best_validation_loss"])
            best_round = int(state["best_round"])
            rounds_without_improvement = int(state["rounds_without_improvement"])

        for round_number in range(start_round, config.max_rounds + 1):
            booster = xgb.train(
                params,
                dtrain,
                num_boost_round=1,
                xgb_model=booster,
                verbose_eval=False,
            )
            validation_probability = booster.predict(dvalidation)
            if not np.isfinite(validation_probability).all():
                raise FloatingPointError(f"{task} round {round_number}: XGBoost 输出包含 NaN/Inf")
            validation_loss = _logloss(validation_y, validation_probability)
            improved = validation_loss < best_loss - 1e-8
            if improved:
                best_loss = validation_loss
                best_round = round_number
                rounds_without_improvement = 0
            else:
                rounds_without_improvement += 1
            round_path = task_dir / f"round_{round_number:04d}.ubj"
            booster.save_model(round_path)
            booster.save_model(last_model)
            if improved:
                booster.save_model(best_model)
            state = {
                "phase": "P1",
                "task": task,
                "round": round_number,
                "best_round": best_round,
                "validation_loss": validation_loss,
                "best_validation_loss": best_loss,
                "rounds_without_improvement": rounds_without_improvement,
                "seed": params["seed"],
                "features": features,
                "config": _json_normalized(asdict(config)),
                "booster_params": params,
                "run_binding": run_binding,
                "last_model_sha256": file_sha256(last_model),
            }
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            if stop_after_round is not None and round_number >= stop_after_round:
                return {
                    **_blocked(
                        "按请求在 boosting round checkpoint 后受控停止，可恢复",
                        [],
                        training_started=True,
                        resume_dir=resume_relative,
                    ),
                    "status": "INTERRUPTED",
                    "task": task,
                    "round": round_number,
                }
            if rounds_without_improvement >= config.patience:
                break

        if not best_model.is_file():
            return _blocked(
                f"{task}: P1 没有有效 best booster",
                [],
                training_started=True,
                resume_dir=resume_relative,
            )
        booster = _load_booster(best_model)
        validation_raw = booster.predict(dvalidation)
        calibrator = fit_platt(validation_raw, validation_y)
        validation_calibrated = apply_platt(calibrator, validation_raw)
        threshold = select_threshold(validation_y, validation_calibrated)
        evaluations: dict[str, Any] = {}
        for split_name in ["test", *independent_splits]:
            frame = frames[split_name]
            y = frame[label].astype(int).to_numpy()
            matrix = xgb.DMatrix(frame[features], feature_names=features)
            raw = booster.predict(matrix)
            if not np.isfinite(raw).all():
                raise FloatingPointError(f"{task}.{split_name}: XGBoost 输出包含 NaN/Inf")
            probability = apply_platt(calibrator, raw)
            evaluations[split_name] = {
                "metrics": binary_metrics(y, probability, threshold),
                "bootstrap_95ci_1000": bootstrap_intervals(y, probability, threshold),
            }
            if split_name == "test":
                evaluations[split_name]["subgroups"] = subgroup_metrics(
                    frame[features], y, probability, threshold
                )

        final_model = task_dir / "final_model.ubj"
        booster.save_model(final_model)
        calibration = task_dir / "calibration.json"
        calibration.write_text(
            json.dumps(
                {
                    "scope": P1_XGBOOST_SCOPE,
                    "task": task,
                    "calibrator_coefficient": float(calibrator.coef_[0, 0]),
                    "calibrator_intercept": float(calibrator.intercept_[0]),
                    "calibrator_classes": calibrator.classes_.tolist(),
                    "threshold": threshold,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        task_result = {
            "task": task,
            "features": features,
            "train_n": len(train),
            "validation_n": len(validation),
            "best_round": best_round,
            "best_validation_loss": best_loss,
            "development_test": evaluations.pop("test"),
            "independent_validation": evaluations,
            "checkpoint": (final_root / task / "final_model.ubj").relative_to(root).as_posix(),
            "checkpoint_sha256": file_sha256(final_model),
            "calibration": (final_root / task / "calibration.json").relative_to(root).as_posix(),
            "calibration_sha256": file_sha256(calibration),
            "round_checkpoints": len(list(task_dir.glob("round_*.ubj"))),
        }
        (task_dir / "result.json").write_text(
            json.dumps(task_result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        task_results[task] = task_result

    if registered_input_snapshot(root, product_data_manifest_path) != input_snapshot:
        return _blocked(
            "正式输入在 P1 训练期间发生变化，暂存结果不提交",
            [],
            training_started=True,
            resume_dir=resume_relative,
        )
    run_manifest = {
        "status": "P1_XGBOOST_EXPERIMENT_CANDIDATE_COMPLETE",
        "phase": "P1",
        "scope": P1_XGBOOST_SCOPE,
        "candidate_only": True,
        "formal_model_selection_complete": False,
        "product_model_complete": False,
        "run_id": run_id,
        "run_manifest": (final_root / "run_manifest.json").relative_to(root).as_posix(),
        "run_binding": run_binding,
        "independent_validation_splits": independent_splits,
        "tasks": task_results,
    }
    (staging_root / "run_manifest.json").write_text(
        json.dumps(run_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    final_root.parent.mkdir(parents=True, exist_ok=True)
    staging_root.replace(final_root)
    return run_manifest
