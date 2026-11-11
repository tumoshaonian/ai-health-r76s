from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from health_model.china_public_runtime import ChinaPublicEdgeRuntime, file_sha256

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "china_public_edge_benchmark_latest.json"

SAMPLE = {
    "age": 52,
    "gender": 1,
    "height": 168,
    "weight": 72,
    "bmi": 25.5,
    "sbp": 138,
    "dbp": 86,
    "glucose": 108,
    "total_cholesterol": 195,
    "hdl": 48,
    "ldl": 121,
    "triglycerides": 136,
    "creatinine": 0.95,
    "bun": 16,
    "uric_acid": 6.2,
    "smoking_current": 0,
}


def _rss_mb() -> float | None:
    if os.name != "nt":
        try:
            import resource

            value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return float(value / 1024 if platform.system() != "Darwin" else value / 1024**2)
        except (ImportError, OSError):
            return None
    try:
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        get_process = ctypes.windll.kernel32.GetCurrentProcess
        get_process.restype = wintypes.HANDLE
        get_memory = ctypes.windll.psapi.GetProcessMemoryInfo
        get_memory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        get_memory.restype = wintypes.BOOL
        if not get_memory(get_process(), ctypes.byref(counters), counters.cb):
            return None
        return float(counters.WorkingSetSize / 1024**2)
    except (AttributeError, OSError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="复验中国公开数据 ONNX CPU 端侧工程候选")
    parser.add_argument("--iterations", type=int, default=1000)
    parser.add_argument("--warmup", type=int, default=50)
    args = parser.parse_args()
    if not 10 <= args.iterations <= 100_000 or not 1 <= args.warmup <= 10_000:
        parser.error("iterations 必须为 10..100000，warmup 必须为 1..10000")

    rss_before = _rss_mb()
    started = time.perf_counter()
    runtime = ChinaPublicEdgeRuntime.from_latest_report(ROOT)
    initialization_ms = (time.perf_counter() - started) * 1000
    for _ in range(args.warmup):
        runtime.predict(SAMPLE)
    latencies = []
    for _ in range(args.iterations):
        started = time.perf_counter()
        result = runtime.predict(SAMPLE)
        latencies.append((time.perf_counter() - started) * 1000)
    rss_after = _rss_mb()
    model_info = runtime.model_info()
    model_bytes = sum((ROOT / item["onnx_file"]).stat().st_size for item in model_info["models"].values())
    percentiles = np.percentile(latencies, [50, 95, 99])
    payload = {
        "status": "PASS_ENGINEERING",
        "measured_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        "hardware_measured": True,
        "measurement_host": "development_host",
        "target_hardware_measured": False,
        "target_device_validation": "BLOCKED_EXTERNAL",
        "target_family": ["rk3566", "rk3568"],
        "backend": "onnxruntime_cpu",
        "npu_required": False,
        "rknn_conversion_applicable": False,
        "rknn_reason": "表格树模型/逻辑回归使用 ai.onnx.ml；采用 ARM64 CPU 推理，不伪造 RKNN。",
        "product_model": False,
        "clinical_diagnosis": False,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "iterations": args.iterations,
        "warmup": args.warmup,
        "initialization_ms": initialization_ms,
        "latency_ms": {
            "mean": statistics.fmean(latencies),
            "p50": float(percentiles[0]),
            "p95": float(percentiles[1]),
            "p99": float(percentiles[2]),
            "max": max(latencies),
        },
        "rss_mb": {
            "before_load": rss_before,
            "after_benchmark": rss_after,
            "delta": None if rss_before is None or rss_after is None else rss_after - rss_before,
        },
        "onnx_total_bytes": model_bytes,
        "manifest": model_info["manifest"],
        "manifest_sha256": model_info["manifest_sha256"],
        "model_sha256": {
            task: file_sha256(ROOT / item["onnx_file"])
            for task, item in model_info["models"].items()
        },
        "smoke": {
            "offline": result["offline"],
            "probability_exposed": result["probability_exposed"],
            "tasks": sorted(result["alerts"]),
            "all_non_diagnostic": all(
                item["clinical_diagnosis"] is False for item in result["alerts"].values()
            ),
        },
        "acceptance_note": "本报告只证明开发机 CPU 离线链路；RK3566/RK3568 真机性能、温度和长稳仍待实测。",
    }
    REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
