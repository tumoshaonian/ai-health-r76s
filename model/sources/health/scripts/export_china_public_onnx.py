from __future__ import annotations

import json
from pathlib import Path

from health_model.china_public import CHINA_PUBLIC_SCOPE, build_task_data
from health_model.china_public_onnx import export_task, file_sha256


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    report_path = root / "reports" / "china_public_engineering_latest.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if (
        report.get("status") != "PASS"
        or report.get("product_model") is not False
        or report.get("formal_product_training") is not False
    ):
        raise ValueError("中国公开数据工程训练报告状态或边界非法")
    raw = root / "data" / "raw" / "china_public"
    task_data = build_task_data(
        raw / "RC_Health_Care_Data-20180820.xlsx",
        raw / "SUA_CVDs_risk_factors.csv",
        seed=int(report["seed"]),
    )
    checkpoint_root = root / report["checkpoint_dir"]
    destination_root = root / "deploy" / "china_public_engineering" / report["run_id"]
    report_sha256 = file_sha256(report_path)
    models = {
        task: export_task(
            root,
            checkpoint_root / f"{task}.joblib",
            destination_root / f"{task}.onnx",
            data,
            report_sha256,
        )
        for task, data in task_data.items()
    }
    status = "PASS" if all(item["status"] == "PASS" for item in models.values()) else "FAIL"
    manifest = {
        "status": status,
        "scope": CHINA_PUBLIC_SCOPE,
        "product_model": False,
        "formal_product_training": False,
        "clinical_diagnosis": False,
        "source_report": report_path.relative_to(root).as_posix(),
        "source_report_sha256": report_sha256,
        "run_id": report["run_id"],
        "models": models,
        "uncovered_product_tasks": ["heart", "stroke"],
    }
    destination_root.mkdir(parents=True, exist_ok=True)
    manifest_path = destination_root / "model_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    latest = root / "reports" / "china_public_onnx_latest.json"
    latest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False))
    if status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()

