from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import time
import uuid
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort

from health_model.nhanes import LABELS

ROOT = Path(__file__).resolve().parents[1]
SCOPE = "商业授权中国目标人群正式上线模型"
ONNX_ROOT = (ROOT / "deploy" / "product_candidates" / "onnx").resolve()
RKNN_ROOT = (ROOT / "deploy" / "product_candidates" / "rknn").resolve()
INPUT_ROOT = (ROOT / "artifacts" / "rknn_calibration" / "product").resolve()
REPORT_ROOT = (ROOT / "reports" / "rk3568_device").resolve()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inside(path: Path, root: Path, suffix: str) -> Path:
    path = path.resolve()
    if root not in path.parents or path.suffix.casefold() != suffix:
        raise ValueError(f"路径必须位于 {root} 且后缀为 {suffix}")
    return path


def safe_report_path(value: str) -> Path:
    return _inside(Path(value), REPORT_ROOT, ".json")


def _probability(outputs: list[np.ndarray]) -> np.ndarray:
    for output in outputs:
        array = np.asarray(output)
        if array.ndim == 2 and array.shape[1] == 2:
            return array[:, 1].astype(float)
        if array.ndim == 2 and array.shape[1] == 1:
            return array[:, 0].astype(float)
        if array.ndim == 1 and np.issubdtype(array.dtype, np.floating):
            return array.astype(float)
    raise RuntimeError("输出中未找到概率张量")


def _calibrate(raw: np.ndarray, coefficient: float, intercept: float) -> np.ndarray:
    clipped = np.clip(raw.astype(float), 1e-7, 1 - 1e-7)
    score = coefficient * np.log(clipped / (1 - clipped)) + intercept
    return 1 / (1 + np.exp(-np.clip(score, -50, 50)))


def _device_identity() -> tuple[str, str]:
    compatible_path = Path("/proc/device-tree/compatible")
    if not compatible_path.is_file():
        raise RuntimeError("缺少设备树，不能证明真实 RK3568")
    compatible = compatible_path.read_bytes().replace(b"\x00", b",").decode(errors="replace")
    if "rk3568" not in compatible.casefold():
        raise RuntimeError("设备树不包含 RK3568")
    identity_parts = [compatible.encode()]
    for path in [Path("/proc/device-tree/serial-number"), Path("/etc/machine-id")]:
        if path.is_file():
            identity_parts.append(path.read_bytes().strip())
            break
    if len(identity_parts) == 1:
        raise RuntimeError("缺少可哈希的板端设备身份")
    return compatible, hashlib.sha256(b"\0".join(identity_parts)).hexdigest()


def _temperature_c() -> float:
    values = []
    for path in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            value = float(path.read_text().strip())
        except (OSError, ValueError):
            continue
        values.append(value / 1000 if value > 200 else value)
    if not values or not all(math.isfinite(value) for value in values):
        raise RuntimeError("无法读取 RK3568 温度传感器")
    return max(values)


def _runtime_version() -> str:
    for package in ["rknn-toolkit-lite2", "rknnlite"]:
        try:
            return importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            continue
    raise RuntimeError("无法记录 RKNN Lite2 版本")


def main() -> int:
    parser = argparse.ArgumentParser(description="在真实 RK3568 测量正式 RKNN/ONNX 一致性。")
    parser.add_argument("--task", required=True, choices=LABELS)
    parser.add_argument("--selected-model-id", required=True)
    parser.add_argument("--rknn", required=True)
    parser.add_argument("--onnx", required=True)
    parser.add_argument("--input", required=True, help="商业授权正式 Test 张量 .npy")
    parser.add_argument("--missingness-input", required=True, help="真实缺失场景 Test 张量 .npy")
    parser.add_argument("--report", required=True)
    parser.add_argument("--soak-minutes", type=float, default=30.0)
    args = parser.parse_args()
    if args.soak_minutes < 30:
        raise SystemExit("连续运行必须至少 30 分钟")

    try:
        onnx_path = _inside(Path(args.onnx), ONNX_ROOT, ".onnx")
        rknn_path = _inside(Path(args.rknn), RKNN_ROOT, ".rknn")
        conversion_path = _inside(rknn_path.with_suffix(".conversion.json"), RKNN_ROOT, ".json")
        input_path = _inside(Path(args.input), INPUT_ROOT, ".npy")
        missing_path = _inside(Path(args.missingness_input), INPUT_ROOT, ".npy")
        report_path = safe_report_path(args.report)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    if report_path.exists():
        raise SystemExit("实机报告已存在，拒绝覆盖")
    if not all(
        path.is_file()
        for path in [
            onnx_path,
            rknn_path,
            conversion_path,
            input_path,
            missing_path,
        ]
    ):
        raise SystemExit("ONNX、RKNN、转换 manifest 或正式 Test 张量不存在")

    compatible, identity_hash = _device_identity()
    runtime_version = _runtime_version()
    model = onnx.load(onnx_path)
    onnx.checker.check_model(model)
    metadata = {item.key: item.value for item in model.metadata_props}
    if (
        metadata.get("scope") != SCOPE
        or metadata.get("task") != args.task
        or metadata.get("selected_model_id") != args.selected_model_id
    ):
        raise SystemExit("ONNX scope、任务或所选模型 ID 不匹配")
    try:
        conversion = json.loads(conversion_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit("RKNN 转换 manifest 不是合法 JSON") from exc
    conversion_expected = {
        "schema_version": "1.0.0",
        "status": "CONVERTED_NOT_DEVICE_VALIDATED",
        "target_platform": "rk3568",
        "product_conversion": True,
        "candidate_only": True,
        "product_model_complete": False,
        "toolkit": "RKNN Toolkit2",
        "onnx_file": onnx_path.relative_to(ROOT).as_posix(),
        "onnx_sha256": _sha256(onnx_path),
        "rknn_file": rknn_path.relative_to(ROOT).as_posix(),
        "rknn_sha256": _sha256(rknn_path),
        "contains_raw_health_values": False,
    }
    if any(conversion.get(field) != value for field, value in conversion_expected.items()):
        raise SystemExit("RKNN 转换 manifest 与当前 ONNX/RKNN 不一致")
    if not conversion.get("toolkit_version") or conversion.get("quantization") != {
        "enabled": True,
        "dtype": "asymmetric_quantized-8",
    }:
        raise SystemExit("RKNN 转换版本或量化配置缺失")
    dataset_list = (ROOT / str(conversion.get("dataset_list_file", ""))).resolve()
    if (
        INPUT_ROOT not in dataset_list.parents
        or not dataset_list.is_file()
        or _sha256(dataset_list) != conversion.get("dataset_list_sha256")
    ):
        raise SystemExit("RKNN 转换校准列表缺失、越界或 hash 不匹配")
    coefficient = float(metadata["platt_coefficient"])
    intercept = float(metadata["platt_intercept"])

    values = np.load(input_path, allow_pickle=False).astype(np.float32)
    missing = np.load(missing_path, allow_pickle=False).astype(np.float32)
    if values.ndim != 2 or len(values) < 1000 or np.isinf(values).any():
        raise SystemExit("正式 Test 张量必须二维、至少1000条且不含 Inf")
    if missing.ndim != 2 or missing.shape[1] != values.shape[1] or not np.isnan(missing).any():
        raise SystemExit("缺失场景张量维度错误或没有真实缺失")
    if np.isinf(missing).any():
        raise SystemExit("缺失场景张量包含 Inf")
    missingness_scenarios = int(np.isnan(missing).any(axis=0).sum())

    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    if session.get_inputs()[0].shape[1] != values.shape[1]:
        raise SystemExit("Test 张量特征维度与 ONNX 不一致")
    onnx_raw = _probability(session.run(None, {input_name: values}))
    onnx_missing = _probability(session.run(None, {input_name: missing}))

    try:
        import resource

        from rknnlite.api import RKNNLite
    except ImportError as exc:
        raise SystemExit("未安装 RKNN Lite2 或不是受支持的 RK3568 Linux 环境") from exc

    runtime = RKNNLite(verbose=False)
    latencies: list[float] = []
    temperatures = [_temperature_c()]
    failures = 0

    def infer_rows(array: np.ndarray, *, tolerate_failure: bool = False) -> np.ndarray:
        nonlocal failures
        output = []
        for index, row in enumerate(array):
            started = time.perf_counter()
            try:
                result = runtime.inference(inputs=[row.reshape(1, -1)])
                output.append(float(_probability(result)[0]))
            except Exception:
                failures += 1
                if not tolerate_failure:
                    raise
            finally:
                latencies.append((time.perf_counter() - started) * 1000)
            if index % 100 == 0:
                temperatures.append(_temperature_c())
        return np.asarray(output, dtype=float)

    try:
        if runtime.load_rknn(str(rknn_path)) != 0 or runtime.init_runtime() != 0:
            raise RuntimeError("RKNN 加载或真实 RK3568 初始化失败")
        rknn_raw = infer_rows(values)
        rknn_missing = infer_rows(missing)
        soak_started = time.monotonic()
        soak_seconds = args.soak_minutes * 60
        cursor = 0
        while time.monotonic() - soak_started < soak_seconds:
            infer_rows(values[cursor : cursor + 1], tolerate_failure=True)
            cursor = (cursor + 1) % len(values)
        soak_minutes = (time.monotonic() - soak_started) / 60
    finally:
        runtime.release()

    if len(rknn_raw) != len(onnx_raw) or len(rknn_missing) != len(onnx_missing):
        raise RuntimeError("RKNN 与 ONNX 输出样本数不一致")
    raw_error = float(
        max(
            np.max(np.abs(onnx_raw - rknn_raw)),
            np.max(np.abs(onnx_missing - rknn_missing)),
        )
    )
    calibrated_error = float(
        max(
            np.max(
                np.abs(
                    _calibrate(onnx_raw, coefficient, intercept)
                    - _calibrate(rknn_raw, coefficient, intercept)
                )
            ),
            np.max(
                np.abs(
                    _calibrate(onnx_missing, coefficient, intercept)
                    - _calibrate(rknn_missing, coefficient, intercept)
                )
            ),
        )
    )
    peak_memory_mb = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    report = {
        "status": "PASS" if failures == 0 else "FAIL",
        "scope": SCOPE,
        "task": args.task,
        "target_platform": "rk3568",
        "hardware_measured": True,
        "simulated": False,
        "runtime_backend": "RKNNLite2",
        "runtime_version": runtime_version,
        "device_compatible": compatible,
        "device_identity_sha256": identity_hash,
        "selected_model_id": args.selected_model_id,
        "onnx_file": onnx_path.relative_to(ROOT).as_posix(),
        "onnx_sha256": _sha256(onnx_path),
        "rknn_file": rknn_path.relative_to(ROOT).as_posix(),
        "rknn_sha256": _sha256(rknn_path),
        "conversion_manifest": conversion_path.relative_to(ROOT).as_posix(),
        "conversion_manifest_sha256": _sha256(conversion_path),
        "rknn_toolkit_version": conversion["toolkit_version"],
        "quantization": conversion["quantization"],
        "dataset_list_sha256": conversion["dataset_list_sha256"],
        "test_samples": len(values),
        "raw_max_abs_error": raw_error,
        "calibrated_max_abs_error": calibrated_error,
        "p95_latency_ms": float(np.percentile(latencies, 95)),
        "peak_memory_mb": peak_memory_mb,
        "max_temperature_c": float(max(temperatures + [_temperature_c()])),
        "soak_minutes": float(soak_minutes),
        "inference_failures": failures,
        "missingness_scenarios": missingness_scenarios,
        "contains_raw_health_values": False,
        "input_sha256": _sha256(input_path),
        "missingness_input_sha256": _sha256(missing_path),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = report_path.with_name(f".{report_path.stem}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(report_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
