from __future__ import annotations

import copy
import json
import math
import random
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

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
from health_model.torch_mlp import TabularRiskMLP

P2_MLP_SCOPE = "商业授权中国目标人群正式数据 / P2 MLP实验候选 / 非最终产品模型"


@dataclass(frozen=True)
class P2MLPConfig:
    max_epochs: int = 50
    patience: int = 8
    batch_size: int = 256
    learning_rate: float = 1e-3
    weight_decay: float = 1e-3
    hidden_sizes: tuple[int, int] = (32, 16)
    seed: int = 42

    def errors(self) -> list[str]:
        errors = []
        if not 1 <= self.max_epochs <= 500:
            errors.append("max_epochs 必须在 1..500")
        if not 1 <= self.patience <= self.max_epochs:
            errors.append("patience 必须在 1..max_epochs")
        if not 1 <= self.batch_size <= 4096:
            errors.append("batch_size 必须在 1..4096")
        if not math.isfinite(self.learning_rate) or not 0 < self.learning_rate <= 1:
            errors.append("learning_rate 必须在 (0, 1]")
        if not math.isfinite(self.weight_decay) or not 0 <= self.weight_decay <= 1:
            errors.append("weight_decay 必须在 [0, 1]")
        if len(self.hidden_sizes) != 2 or any(
            size <= 0 or size > 4096 for size in self.hidden_sizes
        ):
            errors.append("hidden_sizes 必须包含两个 1..4096 的正整数")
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
        "phase": "P2",
        "training_started": training_started,
        "candidate_only": True,
        "formal_model_selection_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
        "resume_dir": resume_dir,
    }


def _set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)


def _fit_preprocessing(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    values = frame.to_numpy(dtype=np.float32)
    if np.isinf(values).any():
        raise FloatingPointError("训练输入包含 Inf，无法拟合预处理参数")
    medians = np.nanmedian(values, axis=0)
    medians = np.nan_to_num(medians, nan=0.0)
    imputed = np.where(np.isnan(values), medians, values)
    means = imputed.mean(axis=0)
    scales = np.where(imputed.std(axis=0) < 1e-6, 1.0, imputed.std(axis=0))
    arrays = tuple(item.astype(np.float32) for item in (medians, means, scales))
    if not all(np.isfinite(item).all() for item in arrays):
        raise FloatingPointError("训练预处理参数包含 NaN/Inf")
    return arrays


def _tensor(frame: pd.DataFrame | pd.Series) -> torch.Tensor:
    return torch.from_numpy(frame.to_numpy(dtype=np.float32))


def _probability(model: TabularRiskMLP, frame: pd.DataFrame) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        probability = model(_tensor(frame)).cpu().numpy()
    if not np.isfinite(probability).all():
        raise FloatingPointError("模型输出包含 NaN/Inf")
    return probability


def _safe_resume_root(root: Path, resume_dir: Path) -> Path | None:
    allowed = (root / "artifacts" / "product_training_staging" / "formal_p2_mlp").resolve()
    candidate = (resume_dir if resume_dir.is_absolute() else root / resume_dir).resolve()
    return candidate if allowed in candidate.parents else None


def _validate_p1_prerequisite(
    root: Path,
    approval: dict[str, Any],
    input_snapshot: dict[str, Any],
    simple_candidate: dict[str, Any],
) -> list[str]:
    errors: list[str] = []
    prerequisite = approval.get("phase_prerequisites", {}).get("P2")
    if not isinstance(prerequisite, dict):
        return ["P2 缺少 P1 完成或具名豁免前置证据"]
    status = prerequisite.get("p1_status")
    relative = prerequisite.get("evidence_path")
    if status not in {"COMPLETED", "WAIVED"} or not isinstance(relative, str):
        return ["P2 的 P1 前置状态或证据路径非法"]
    path = (root / relative).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        return ["P1 前置证据不存在或越界"]
    if file_sha256(path) != prerequisite.get("evidence_sha256"):
        return ["P1 前置证据 SHA256 不匹配"]
    try:
        evidence = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"P1 前置证据无法读取: {exc}"]

    if status == "WAIVED":
        allowed = (root / "docs" / "compliance").resolve()
        if allowed not in path.parents:
            errors.append("P1 豁免文件必须位于 docs/compliance")
        expected = {
            "phase": "P1",
            "decision": "WAIVED",
            "approved": True,
            "no_fabricated_data_or_evidence": True,
        }
        for field, value in expected.items():
            if evidence.get(field) != value:
                errors.append(f"P1 豁免 {field} 必须为 {value!r}")
        if not evidence.get("reason"):
            errors.append("P1 豁免缺少具体理由")
        for field in ["signed_by", "role", "signed_at", "approval_id"]:
            if not evidence.get(field):
                errors.append(f"P1 豁免缺少签署字段: {field}")
        return errors

    allowed = (
        root / "checkpoints" / "product_candidates" / "formal_selection" / "p1_xgboost"
    ).resolve()
    if allowed not in path.parents or path.name != "run_manifest.json":
        errors.append("P1 完成 manifest 路径不在正式 P1 候选目录")
    expected = {
        "status": "P1_XGBOOST_EXPERIMENT_CANDIDATE_COMPLETE",
        "phase": "P1",
        "candidate_only": True,
        "formal_model_selection_complete": False,
        "product_model_complete": False,
    }
    for field, value in expected.items():
        if evidence.get(field) != value:
            errors.append(f"P1 完成证据 {field} 必须为 {value!r}")
    binding = evidence.get("run_binding", {})
    if binding.get("input_snapshot") != input_snapshot:
        errors.append("P1 与 P2 的正式输入快照不一致")
    if binding.get("simple_candidate_manifest_sha256") != simple_candidate.get("manifest_sha256"):
        errors.append("P1 与 P2 绑定的简单基线候选不一致")
    tasks = evidence.get("tasks")
    if not isinstance(tasks, dict) or set(tasks) != set(LABELS):
        errors.append("P1 完成证据任务集合不完整")
        return errors
    for task, item in tasks.items():
        if not isinstance(item, dict):
            errors.append(f"P1 {task}: 任务证据类型错误")
            continue
        for path_field, hash_field in [
            ("checkpoint", "checkpoint_sha256"),
            ("calibration", "calibration_sha256"),
        ]:
            artifact_relative = item.get(path_field)
            if not isinstance(artifact_relative, str):
                errors.append(f"P1 {task}: 缺少 {path_field}")
                continue
            artifact = (root / artifact_relative).resolve()
            if path.parent not in artifact.parents or not artifact.is_file():
                errors.append(f"P1 {task}: {path_field} 不存在或越界")
            elif file_sha256(artifact) != item.get(hash_field):
                errors.append(f"P1 {task}: {path_field} SHA256 不匹配")
    return errors


def _json_normalized(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload, ensure_ascii=False))


def _checkpoint_state(
    *,
    task: str,
    epoch: int,
    model: TabularRiskMLP,
    optimizer: torch.optim.Optimizer,
    scheduler: torch.optim.lr_scheduler.LRScheduler,
    validation_loss: float,
    best_validation_loss: float,
    best_epoch: int,
    epochs_without_improvement: int,
    task_seed: int,
    features: list[str],
    config: P2MLPConfig,
    run_binding: dict[str, Any],
) -> dict[str, Any]:
    return {
        "phase": "P2",
        "task": task,
        "epoch": epoch,
        "model_state": model.state_dict(),
        "optimizer_state": optimizer.state_dict(),
        "scheduler_state": scheduler.state_dict(),
        "validation_loss": validation_loss,
        "best_validation_loss": best_validation_loss,
        "best_epoch": best_epoch,
        "epochs_without_improvement": epochs_without_improvement,
        "seed": task_seed,
        "features": features,
        "config": _json_normalized(asdict(config)),
        "run_binding": run_binding,
        "torch_rng_state": torch.get_rng_state(),
    }


def _load_completed_task(staging_root: Path, task: str) -> dict[str, Any] | None:
    result_path = staging_root / task / "result.json"
    checkpoint = staging_root / task / "final_calibrated.pt"
    if not result_path.is_file() or not checkpoint.is_file():
        return None
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if file_sha256(checkpoint) != result.get("checkpoint_sha256"):
        raise ValueError(f"{task}: 已完成暂存 checkpoint SHA256 不匹配")
    return result


def train_formal_p2_mlp(
    root: Path,
    product_data_manifest_path: Path,
    simple_candidate_manifest_path: Path | None,
    gate: dict[str, Any],
    approval_path: Path,
    config: P2MLPConfig | None = None,
    *,
    resume_dir: Path | None = None,
    stop_after_epoch: int | None = None,
) -> dict[str, Any]:
    config = config or P2MLPConfig()
    config_errors = config.errors()
    if config_errors:
        return _blocked("P2 MLP 配置非法", config_errors)
    if stop_after_epoch is not None and stop_after_epoch < 1:
        return _blocked("受控停止 epoch 非法", ["stop_after_epoch 必须大于0"])

    candidate = validate_product_candidate(
        root,
        product_data_manifest_path,
        simple_candidate_manifest_path,
        gate,
    )
    if candidate.get("status") != "PASS":
        return _blocked("正式简单基线候选尚未通过完整门禁", candidate.get("errors", []))
    approval_validation = validate_model_selection_approval(approval_path)
    if approval_validation.get("status") != "PASS":
        return _blocked("正式选模实验计划尚未批准", approval_validation.get("errors", []))
    approval = approval_validation["approval"]
    if "P2" not in approval.get("permitted_phases", []):
        return _blocked("P2 MLP 实验阶段未获批准", ["permitted_phases 缺少 P2"])

    try:
        input_snapshot = registered_input_snapshot(root, product_data_manifest_path)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return _blocked("无法固化正式训练输入快照", [str(exc)])
    if candidate.get("input_snapshot") != input_snapshot:
        return _blocked("简单基线候选与当前正式输入快照不一致", [])
    prerequisite_errors = _validate_p1_prerequisite(root, approval, input_snapshot, candidate)
    if prerequisite_errors:
        return _blocked("P2 MLP 的 P1 前置实验顺序未满足", prerequisite_errors)

    try:
        development_raw, independent_raw = _load_registered_frames(root, product_data_manifest_path)
        development = _normalize_model_features(development_raw)
        independent = _normalize_model_features(independent_raw)
        task_frames, independent_splits = _preflight_task_frames(development, independent)
    except (OSError, ValueError, KeyError, pd.errors.ParserError) as exc:
        return _blocked("P2 MLP 训练前数据预检失败", [str(exc)])

    run_binding = _json_normalized(
        {
            "phase": "P2",
            "scope": P2_MLP_SCOPE,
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
        staging_root = root / "artifacts" / "product_training_staging" / "formal_p2_mlp" / run_id
        staging_root.mkdir(parents=True, exist_ok=False)
        (staging_root / "run_binding.json").write_text(
            json.dumps(run_binding, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    else:
        staging_root = _safe_resume_root(root, resume_dir)
        if staging_root is None or not staging_root.is_dir():
            return _blocked("恢复目录不存在或越界", [str(resume_dir)])
        run_id = staging_root.name
        try:
            stored_binding = json.loads(
                (staging_root / "run_binding.json").read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            return _blocked("恢复目录缺少合法 run_binding", [str(exc)])
        if stored_binding != run_binding:
            return _blocked("恢复运行的配置、数据、基线候选或批准材料已变化", [])

    resume_relative = staging_root.relative_to(root).as_posix()
    final_root = (
        root / "checkpoints" / "product_candidates" / "formal_selection" / "p2_mlp" / run_id
    )
    _set_seed(config.seed)
    task_results: dict[str, Any] = {}
    for task_index, task in enumerate(LABELS):
        completed = _load_completed_task(staging_root, task)
        if completed is not None:
            task_results[task] = completed
            continue

        frames = task_frames[task]
        features = frames["features"]
        train = frames["train"]
        validation = frames["validation"]
        task_seed = config.seed + task_index
        _set_seed(task_seed)
        medians, means, scales = _fit_preprocessing(train[features])
        model = TabularRiskMLP(
            torch.from_numpy(medians),
            torch.from_numpy(means),
            torch.from_numpy(scales),
            hidden_sizes=config.hidden_sizes,
        )
        optimizer = torch.optim.AdamW(
            model.parameters(), lr=config.learning_rate, weight_decay=config.weight_decay
        )
        scheduler = torch.optim.lr_scheduler.StepLR(
            optimizer, step_size=max(1, config.max_epochs // 3), gamma=0.5
        )
        train_y = _tensor(train[f"label_{task}"])
        positives = float(train_y.sum())
        negatives = float(len(train_y) - positives)
        loss_function = nn.BCEWithLogitsLoss(
            pos_weight=torch.tensor(negatives / max(positives, 1.0))
        )
        validation_x = _tensor(validation[features])
        validation_y = _tensor(validation[f"label_{task}"])
        task_dir = staging_root / task
        task_dir.mkdir(parents=True, exist_ok=True)
        last_path = task_dir / "last.pt"
        best_path = task_dir / "best.pt"
        start_epoch = 1
        best_loss = float("inf")
        best_epoch = 0
        epochs_without_improvement = 0
        if last_path.is_file():
            state = torch.load(last_path, map_location="cpu", weights_only=False)
            if state.get("run_binding") != run_binding or state.get("task") != task:
                return _blocked(
                    f"{task}: 恢复 checkpoint 绑定不匹配",
                    [],
                    training_started=True,
                    resume_dir=resume_relative,
                )
            model.load_state_dict(state["model_state"])
            optimizer.load_state_dict(state["optimizer_state"])
            scheduler.load_state_dict(state["scheduler_state"])
            start_epoch = int(state["epoch"]) + 1
            best_loss = float(state["best_validation_loss"])
            best_epoch = int(state["best_epoch"])
            epochs_without_improvement = int(state["epochs_without_improvement"])

        for epoch in range(start_epoch, config.max_epochs + 1):
            loader = DataLoader(
                TensorDataset(_tensor(train[features]), train_y),
                batch_size=config.batch_size,
                shuffle=True,
                generator=torch.Generator().manual_seed(task_seed + epoch),
            )
            model.train()
            for batch_x, batch_y in loader:
                optimizer.zero_grad(set_to_none=True)
                loss = loss_function(model.logits(batch_x), batch_y)
                if not torch.isfinite(loss):
                    raise FloatingPointError(f"{task} epoch {epoch}: loss 包含 NaN/Inf")
                loss.backward()
                optimizer.step()
                if any(not torch.isfinite(parameter).all() for parameter in model.parameters()):
                    raise FloatingPointError(f"{task} epoch {epoch}: 参数包含 NaN/Inf")
            model.eval()
            with torch.no_grad():
                validation_loss = float(
                    loss_function(model.logits(validation_x), validation_y).item()
                )
            if not math.isfinite(validation_loss):
                raise FloatingPointError(f"{task} epoch {epoch}: validation loss 包含 NaN/Inf")
            improved = validation_loss < best_loss - 1e-6
            if improved:
                best_loss = validation_loss
                best_epoch = epoch
                epochs_without_improvement = 0
            else:
                epochs_without_improvement += 1
            scheduler.step()
            state = _checkpoint_state(
                task=task,
                epoch=epoch,
                model=model,
                optimizer=optimizer,
                scheduler=scheduler,
                validation_loss=validation_loss,
                best_validation_loss=best_loss,
                best_epoch=best_epoch,
                epochs_without_improvement=epochs_without_improvement,
                task_seed=task_seed,
                features=features,
                config=config,
                run_binding=run_binding,
            )
            torch.save(state, task_dir / f"epoch_{epoch:04d}.pt")
            torch.save(state, last_path)
            if improved:
                torch.save(copy.deepcopy(state), best_path)
            if stop_after_epoch is not None and epoch >= stop_after_epoch:
                (staging_root / "run_status.json").write_text(
                    json.dumps(
                        {
                            "status": "INTERRUPTED",
                            "task": task,
                            "epoch": epoch,
                            "resume_dir": resume_relative,
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                return {
                    **_blocked(
                        "按请求在 epoch checkpoint 后受控停止，可从暂存目录恢复",
                        [],
                        training_started=True,
                        resume_dir=resume_relative,
                    ),
                    "status": "INTERRUPTED",
                    "task": task,
                    "epoch": epoch,
                }
            if epochs_without_improvement >= config.patience:
                break

        if not best_path.is_file():
            return _blocked(
                f"{task}: 没有有效 best checkpoint",
                [],
                training_started=True,
                resume_dir=resume_relative,
            )
        best_state = torch.load(best_path, map_location="cpu", weights_only=False)
        model.load_state_dict(best_state["model_state"])
        model.eval()
        validation_raw = _probability(model, validation[features])
        calibrator = fit_platt(validation_raw, validation[f"label_{task}"].astype(int).to_numpy())
        validation_probability = apply_platt(calibrator, validation_raw)
        threshold = select_threshold(
            validation[f"label_{task}"].astype(int).to_numpy(), validation_probability
        )
        evaluations: dict[str, Any] = {}
        for split_name in ["test", *independent_splits]:
            frame = frames[split_name]
            y = frame[f"label_{task}"].astype(int).to_numpy()
            raw = _probability(model, frame[features])
            probability = apply_platt(calibrator, raw)
            evaluations[split_name] = {
                "metrics": binary_metrics(y, probability, threshold),
                "bootstrap_95ci_1000": bootstrap_intervals(y, probability, threshold),
            }
            if split_name == "test":
                evaluations[split_name]["subgroups"] = subgroup_metrics(
                    frame[features], y, probability, threshold
                )

        final_checkpoint = task_dir / "final_calibrated.pt"
        torch.save(
            {
                **best_state,
                "scope": P2_MLP_SCOPE,
                "candidate_only": True,
                "product_model_complete": False,
                "formal_model_selection_complete": False,
                "calibrator_coefficient": float(calibrator.coef_[0, 0]),
                "calibrator_intercept": float(calibrator.intercept_[0]),
                "calibrator_classes": calibrator.classes_.tolist(),
                "threshold": threshold,
            },
            final_checkpoint,
        )
        task_result = {
            "task": task,
            "features": features,
            "train_n": len(train),
            "validation_n": len(validation),
            "best_epoch": int(best_state["best_epoch"]),
            "best_validation_loss": float(best_state["best_validation_loss"]),
            "development_test": evaluations.pop("test"),
            "independent_validation": evaluations,
            "checkpoint": (final_root / task / "final_calibrated.pt").relative_to(root).as_posix(),
            "checkpoint_sha256": file_sha256(final_checkpoint),
            "epoch_checkpoints": len(list(task_dir.glob("epoch_*.pt"))),
        }
        (task_dir / "result.json").write_text(
            json.dumps(task_result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        task_results[task] = task_result

    if registered_input_snapshot(root, product_data_manifest_path) != input_snapshot:
        return _blocked(
            "正式输入在 P2 训练期间发生变化，暂存结果不提交",
            [],
            training_started=True,
            resume_dir=resume_relative,
        )
    run_manifest = {
        "status": "P2_MLP_EXPERIMENT_CANDIDATE_COMPLETE",
        "phase": "P2",
        "scope": P2_MLP_SCOPE,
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
        json.dumps(run_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    final_root.parent.mkdir(parents=True, exist_ok=True)
    staging_root.replace(final_root)
    return run_manifest
