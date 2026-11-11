from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from health_model.china_public import (
    CHINA_PUBLIC_SCOPE,
    HANGZHOU_EXPECTED,
    RICH_EXPECTED,
    build_task_data,
    train_task,
    verify_raw_file,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--bootstrap", type=int, default=1000)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    root = args.root.resolve()
    raw_root = root / "data" / "raw" / "china_public"
    rich_path = raw_root / "RC_Health_Care_Data-20180820.xlsx"
    hangzhou_path = raw_root / "SUA_CVDs_risk_factors.csv"
    raw_inputs = {
        "rich_diabetes": verify_raw_file(rich_path, RICH_EXPECTED),
        "hangzhou_cvd_risk": verify_raw_file(hangzhou_path, HANGZHOU_EXPECTED),
    }
    task_data = build_task_data(rich_path, hangzhou_path, seed=args.seed)
    run_id = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%dT%H%M%S%z")
    version = f"china-public-engineering-{run_id}"
    output_dir = root / "checkpoints" / "china_public_engineering" / run_id
    tasks = {
        task: train_task(
            data,
            output_dir,
            version=version,
            seed=args.seed,
            bootstrap=args.bootstrap,
        )
        for task, data in task_data.items()
    }
    report = {
        "status": "PASS",
        "scope": CHINA_PUBLIC_SCOPE,
        "run_id": run_id,
        "version": version,
        "seed": args.seed,
        "bootstrap_repetitions": args.bootstrap,
        "product_model": False,
        "formal_product_training": False,
        "clinical_diagnosis": False,
        "commercial_reuse_license": "CC0-1.0",
        "legal_product_approval": "PENDING_NAMED_REVIEW",
        "china_target_population_independent_validation_complete": False,
        "raw_inputs": raw_inputs,
        "checkpoint_dir": output_dir.relative_to(root).as_posix(),
        "tasks": tasks,
        "uncovered_product_tasks": ["heart", "stroke"],
    }
    reports = root / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    report_path = reports / "china_public_engineering_latest.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

