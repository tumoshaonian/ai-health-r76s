from __future__ import annotations

import hashlib
import json
from pathlib import Path

from health_model.nhanes import LABELS
from health_model.synthetic_demo import (
    DEMO_SCOPE,
    GENERATOR_VERSION,
    MODEL_VERSION,
    POPULATION_PROFILE,
)

ROOT = Path(__file__).resolve().parents[1]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify() -> dict:
    errors = []
    data = ROOT / "data" / "synthetic_demo" / "synthetic_health_demo.csv"
    dataset_manifest = ROOT / "reports" / "synthetic_demo_dataset_manifest.json"
    model_manifest = ROOT / "deploy" / "demo" / "model_manifest.json"
    for path in [data, dataset_manifest, model_manifest]:
        if not path.is_file() or path.stat().st_size == 0:
            errors.append(f"缺少 Demo 文件: {path.relative_to(ROOT)}")
    if dataset_manifest.is_file() and data.is_file():
        manifest = json.loads(dataset_manifest.read_text(encoding="utf-8"))
        if (
            manifest.get("scope") != DEMO_SCOPE
            or manifest.get("generator_version") != GENERATOR_VERSION
            or manifest.get("population_profile") != POPULATION_PROFILE
            or manifest.get("synthetic_data") is not True
            or manifest.get("real_person_records") is not False
            or manifest.get("commercial_authorization_evidence") is not False
            or manifest.get("eligible_for_product_training") is not False
            or manifest.get("representative_china_microdata") is not False
        ):
            errors.append("Demo 数据 manifest 隔离标记错误")
        if manifest.get("population_profile_validation", {}).get("status") != "PASS":
            errors.append("Demo 中国汇总统计约束验收未通过")
        if manifest.get("file") != "data/synthetic_demo/synthetic_health_demo.csv":
            errors.append("Demo 数据 manifest 路径错误")
        if manifest.get("sha256") != file_sha256(data):
            errors.append("Demo 数据 hash 不匹配")
    if model_manifest.is_file():
        manifest = json.loads(model_manifest.read_text(encoding="utf-8"))
        if (
            manifest.get("scope") != DEMO_SCOPE
            or manifest.get("population_profile") != POPULATION_PROFILE
            or manifest.get("product_model") is not False
            or manifest.get("synthetic_data") is not True
            or manifest.get("eligible_for_product_training") is not False
        ):
            errors.append("Demo manifest 隔离标记错误")
        if {item.get("task") for item in manifest.get("models", [])} != set(LABELS):
            errors.append("Demo 任务集合不完整")
        for item in manifest.get("models", []):
            relative = item.get("checkpoint", "")
            checkpoint = (ROOT / relative).resolve()
            if (
                not relative.startswith("checkpoints/synthetic_demo/")
                or not checkpoint.is_file()
                or item.get("version") != MODEL_VERSION
            ):
                errors.append(f"Demo checkpoint 缺失、越界或版本错误: {relative}")
                continue
            if item.get("sha256") != file_sha256(checkpoint):
                errors.append(f"Demo checkpoint hash 不匹配: {relative}")

    product_manifest = (
        ROOT / "docs" / "compliance" / "data_rights_evidence" / "product_data_manifest.json"
    )
    if product_manifest.is_file():
        registered = json.loads(product_manifest.read_text(encoding="utf-8"))
        if any(
            "synthetic_demo" in item.get("path", "").casefold()
            for item in registered.get("datasets", [])
        ):
            errors.append("正式产品数据 manifest 引用了合成 Demo 数据")
    forbidden_locations = [
        ROOT / "data" / "external",
        ROOT / "docs" / "compliance" / "data_rights_evidence",
        ROOT / "checkpoints" / "product_candidates",
        ROOT / "deploy" / "onnx",
    ]
    leaked = [
        path.relative_to(ROOT).as_posix()
        for base in forbidden_locations
        for path in base.rglob("*")
        if "synthetic" in path.name.casefold() or "demo" in path.name.casefold()
    ]
    if leaked:
        errors.append(f"合成 Demo 资产泄漏到正式路径: {leaked}")
    return {
        "status": "PASS" if not errors else "FAIL",
        "scope": DEMO_SCOPE,
        "product_model": False,
        "errors": errors,
    }


if __name__ == "__main__":
    result = verify()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["status"] == "PASS" else 1)
