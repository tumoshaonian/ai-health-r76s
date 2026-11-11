from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from health_model import BASELINE_SCOPE
from health_model.nhanes import LABELS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed" / "nhanes_2015_2018_engineering.csv"
INPUT_SCHEMA = ROOT / "deploy" / "input_schema.json"
DESTINATION = ROOT / "artifacts" / "rknn_calibration" / "engineering_nhanes"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare_task(task: str, samples: int) -> dict:
    schema = json.loads(INPUT_SCHEMA.read_text(encoding="utf-8"))
    features = schema["task_feature_order"][task]
    data = pd.read_csv(DATA)
    train = data.loc[data["split"].eq("train"), features]
    test = data.loc[data["split"].eq("test"), features]
    if len(test) < samples:
        raise ValueError(f"{task}: Test 只有 {len(test)} 行，少于请求的 {samples}")
    medians = train.median(axis=0, skipna=True).fillna(0.0)
    matrix = test.iloc[:samples].fillna(medians).to_numpy(dtype=np.float32)
    if not np.isfinite(matrix).all():
        raise ValueError(f"{task}: 校准矩阵仍包含 NaN/Inf")

    task_dir = DESTINATION / task
    task_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for index, row in enumerate(matrix):
        path = task_dir / f"sample_{index:04d}.npy"
        np.save(path, row.reshape(1, -1), allow_pickle=False)
        paths.append(path)
    dataset_file = task_dir / "dataset.txt"
    dataset_file.write_text(
        "\n".join(str(path.resolve()) for path in paths) + "\n",
        encoding="utf-8",
    )
    metadata = {
        "scope": BASELINE_SCOPE,
        "product_model": False,
        "purpose": "RKNN conversion engineering calibration only",
        "task": task,
        "samples": samples,
        "features": features,
        "missing_handling": "training-split median imputation",
        "contains_person_id": False,
        "dataset_file": dataset_file.relative_to(ROOT).as_posix(),
        "dataset_file_sha256": sha256(dataset_file),
    }
    metadata_path = task_dir / "metadata.json"
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return metadata


def main() -> int:
    parser = argparse.ArgumentParser(
        description="生成 NHANES 工程用途 RKNN 校准张量；不是中国产品校准数据。"
    )
    parser.add_argument("--task", choices=LABELS + ["all"], default="all")
    parser.add_argument("--samples", type=int, default=256)
    args = parser.parse_args()
    if not 1 <= args.samples <= 1000:
        parser.error("--samples 必须在 1..1000")
    tasks = LABELS if args.task == "all" else [args.task]
    results = [prepare_task(task, args.samples) for task in tasks]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
