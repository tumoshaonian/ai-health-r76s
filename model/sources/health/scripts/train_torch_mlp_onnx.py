from __future__ import annotations

import copy
import json
import random
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import pandas as pd
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from health_model import BASELINE_SCOPE, DISCLAIMER
from health_model.modeling import (
    TASK_FEATURES,
    apply_platt,
    binary_metrics,
    bootstrap_intervals,
    fit_platt,
    select_threshold,
)
from health_model.nhanes import LABELS
from health_model.torch_mlp import TabularRiskMLP

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed" / "nhanes_2015_2018_engineering.csv"
CHECKPOINT_ROOT = ROOT / "checkpoints" / "engineering_baselines" / "torch_mlp"
ONNX_ROOT = ROOT / "deploy" / "onnx"
REPORT_JSON = ROOT / "reports" / "pytorch_onnx_metrics.json"
REPORT_MD = ROOT / "reports" / "pytorch_onnx_report.md"
SEED = 42


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)


def fit_preprocessing(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    values = frame.to_numpy(dtype=np.float32)
    medians = np.nanmedian(values, axis=0)
    medians = np.nan_to_num(medians, nan=0.0)
    imputed = np.where(np.isnan(values), medians, values)
    means = imputed.mean(axis=0)
    scales = imputed.std(axis=0)
    scales = np.where(scales < 1e-6, 1.0, scales)
    return medians.astype(np.float32), means.astype(np.float32), scales.astype(np.float32)


def tensor(values: pd.DataFrame | pd.Series) -> torch.Tensor:
    return torch.from_numpy(values.to_numpy(dtype=np.float32))


def train_task(
    task: str, data: pd.DataFrame, max_epochs: int = 50, patience: int = 8
) -> tuple[TabularRiskMLP, dict]:
    label = f"label_{task}"
    features = TASK_FEATURES[task]
    train = data.loc[data["split"].eq("train") & data[label].notna()].copy()
    validation = data.loc[data["split"].eq("validation") & data[label].notna()].copy()
    test = data.loc[data["split"].eq("test") & data[label].notna()].copy()
    medians, means, scales = fit_preprocessing(train[features])
    model = TabularRiskMLP(
        torch.from_numpy(medians),
        torch.from_numpy(means),
        torch.from_numpy(scales),
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-3)
    train_y = tensor(train[label])
    positives = float(train_y.sum())
    negatives = float(len(train_y) - positives)
    loss_function = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(negatives / max(positives, 1.0)))
    loader = DataLoader(
        TensorDataset(tensor(train[features]), train_y),
        batch_size=256,
        shuffle=True,
        generator=torch.Generator().manual_seed(SEED),
    )
    validation_x = tensor(validation[features])
    validation_y = tensor(validation[label])
    checkpoint_dir = CHECKPOINT_ROOT / task
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    best_loss = float("inf")
    best_epoch = 0
    best_state = None
    epochs_without_improvement = 0

    for epoch in range(1, max_epochs + 1):
        model.train()
        for batch_x, batch_y in loader:
            optimizer.zero_grad(set_to_none=True)
            loss = loss_function(model.logits(batch_x), batch_y)
            if not torch.isfinite(loss):
                raise FloatingPointError(f"{task} epoch {epoch}: loss is NaN/Inf")
            loss.backward()
            optimizer.step()
            if any(not torch.isfinite(parameter).all() for parameter in model.parameters()):
                raise FloatingPointError(f"{task} epoch {epoch}: parameter is NaN/Inf")

        model.eval()
        with torch.no_grad():
            validation_loss = float(loss_function(model.logits(validation_x), validation_y).item())
        state = {
            "task": task,
            "epoch": epoch,
            "model_state": model.state_dict(),
            "optimizer_state": optimizer.state_dict(),
            "validation_loss": validation_loss,
            "best_validation_loss": best_loss,
            "seed": SEED,
            "features": features,
            "config": {
                "hidden_sizes": [32, 16],
                "batch_size": 256,
                "learning_rate": 1e-3,
                "weight_decay": 1e-3,
                "max_epochs": max_epochs,
                "patience": patience,
            },
        }
        torch.save(state, checkpoint_dir / "last.pt")
        if validation_loss < best_loss - 1e-5:
            best_loss = validation_loss
            best_epoch = epoch
            best_state = copy.deepcopy(model.state_dict())
            torch.save(state, checkpoint_dir / "best.pt")
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1
        if epochs_without_improvement >= patience:
            break

    if best_state is None:
        raise RuntimeError(f"{task}: no valid checkpoint")
    model.load_state_dict(best_state)
    model.eval()

    with torch.no_grad():
        validation_raw = model(validation_x).numpy()
    calibrator = fit_platt(validation_raw, validation[label].astype(int).to_numpy())
    validation_probability = apply_platt(calibrator, validation_raw)
    threshold = select_threshold(validation[label].astype(int).to_numpy(), validation_probability)

    test_x = tensor(test[features])
    with torch.no_grad():
        source_raw = model(test_x).numpy()
    source_probability = apply_platt(calibrator, source_raw)
    test_y = test[label].astype(int).to_numpy()
    metrics = binary_metrics(test_y, source_probability, threshold)
    intervals = bootstrap_intervals(test_y, source_probability, threshold)

    ONNX_ROOT.mkdir(parents=True, exist_ok=True)
    onnx_path = ONNX_ROOT / f"{task}_torch_mlp.onnx"
    batch = torch.export.Dim("batch", min=1)
    onnx_program = torch.onnx.export(
        model,
        (test_x[:2],),
        input_names=["features"],
        output_names=["probability"],
        opset_version=18,
        dynamo=True,
        dynamic_shapes=({0: batch},),
        verify=True,
    )
    onnx_program.save(onnx_path)
    onnx.checker.check_model(onnx.load(onnx_path))
    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    onnx_raw = session.run(None, {session.get_inputs()[0].name: test_x.numpy()})[0].reshape(-1)
    onnx_probability = apply_platt(calibrator, onnx_raw)
    raw_error = float(np.max(np.abs(source_raw - onnx_raw)))
    calibrated_error = float(np.max(np.abs(source_probability - onnx_probability)))

    result = {
        "scope": BASELINE_SCOPE,
        "task": task,
        "features": features,
        "checkpoint_best_epoch": best_epoch,
        "checkpoint_best_validation_loss": best_loss,
        "test_metrics": metrics,
        "test_95ci_bootstrap_1000": intervals,
        "test_samples": len(test),
        "onnx_path": onnx_path.relative_to(ROOT).as_posix(),
        "onnx_checker": "PASS",
        "raw_max_abs_error": raw_error,
        "calibrated_max_abs_error": calibrated_error,
        "numeric_alignment": ("PASS" if max(raw_error, calibrated_error) <= 1e-5 else "FAIL"),
        "production_1000_real_test_gate": ("PASS" if len(test) >= 1000 else "FAIL"),
        "platt_coefficient": float(calibrator.coef_[0, 0]),
        "platt_intercept": float(calibrator.intercept_[0]),
        "threshold": threshold,
    }
    return model, result


def main() -> int:
    set_seed(SEED)
    data = pd.read_csv(DATA)
    results = {}
    for task in LABELS:
        _, result = train_task(task, data)
        results[task] = result
        print(
            f"{task}: epoch={result['checkpoint_best_epoch']} "
            f"test_n={result['test_samples']} "
            f"onnx={result['numeric_alignment']}",
            flush=True,
        )
    REPORT_JSON.write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        f"# {BASELINE_SCOPE}：PyTorch → ONNX → ONNX Runtime",
        "",
        "- 架构：带训练集拟合中位数、标准化和缺失指示的简单 MLP。",
        "- 训练：仅 Train；早停、Platt 校准和阈值仅 Validation；Test 只做最终工程评估和导出对齐。",
        "- checkpoint：每 epoch 覆盖保存可恢复 `last.pt`，并保留 `best.pt`。",
        "- 导出：PyTorch `torch.export`-based ONNX exporter，ONNX Runtime CPU 对齐。",
        "",
        "| 任务 | best epoch | Test N | ROC-AUC | 最大原始误差 | 最大校准误差 | 对齐 | ≥1000 Test |",
        "|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for task, result in results.items():
        lines.append(
            f"| {task} | {result['checkpoint_best_epoch']} | {result['test_samples']} | "
            f"{result['test_metrics']['roc_auc']:.4f} | "
            f"{result['raw_max_abs_error']:.3e} | "
            f"{result['calibrated_max_abs_error']:.3e} | "
            f"{result['numeric_alignment']} | "
            f"{result['production_1000_real_test_gate']} |"
        )
    lines.extend(
        [
            "",
            "该链路只证明工程可训练、可恢复和可部署，不代表中国目标人群上线性能。",
            "",
            DISCLAIMER,
        ]
    )
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return (
        0
        if all(
            item["numeric_alignment"] == "PASS" and item["production_1000_real_test_gate"] == "PASS"
            for item in results.values()
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
