from __future__ import annotations

import hashlib
import json
from pathlib import Path

from health_model.product_data import validate_registered_product_data
from health_model.product_data_receipt import RECEIPT_PATH, verify_product_data_receipt
from health_model.product_sample_size import (
    SAMPLE_SIZE_APPROVAL,
    SAMPLE_SIZE_REPORT,
    verify_product_sample_size_gate,
)

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_DIR = ROOT / "docs" / "compliance" / "data_rights_evidence"
REGISTRY = EVIDENCE_DIR / "evidence_registry.json"
DATA_MANIFEST = EVIDENCE_DIR / "product_data_manifest.json"
QUALITY_GATE = EVIDENCE_DIR / "product_data_quality_gate.json"
RECEIPT = ROOT / RECEIPT_PATH
EVIDENCE_SCHEMA_VERSION = "1.0.0"
EVIDENCE_SCOPE = "商业授权中国目标人群正式产品数据 / 权利证据"
QUALITY_SCOPE = "商业授权中国目标人群正式产品数据 / 质量批准"

RIGHTS = [
    "commercial_ml_training",
    "derivative_model_deployment",
    "model_weights_product_delivery",
    "continuous_iteration",
    "geography_entity_product_scope_defined",
    "retention_and_deletion_defined",
    "online_sales_not_restricted",
    "deidentification_approved",
    "ethics_or_compliance_review_complete",
    "independent_validation_use",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path, errors: list[str]) -> dict:
    if not path.is_file():
        errors.append(f"缺少文件: {path.relative_to(ROOT)}")
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"无法读取 {path.relative_to(ROOT)}: {exc}")
        return {}


def verify_pre_sample_size() -> dict:
    errors: list[str] = []
    evidence = load_json(REGISTRY, errors)
    manifest = load_json(DATA_MANIFEST, errors)
    quality = load_json(QUALITY_GATE, errors)

    if evidence.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        errors.append("数据权利 registry schema_version 不匹配")
    if evidence.get("scope") != EVIDENCE_SCOPE:
        errors.append("数据权利 registry scope 不匹配")

    legal = evidence.get("legal_approval", {})
    if legal.get("approved") is not True:
        errors.append("法务未明确批准商业训练和部署")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not legal.get(field):
            errors.append(f"法务批准缺少字段: {field}")

    rights = evidence.get("rights", {})
    for right in RIGHTS:
        if rights.get(right) is not True:
            errors.append(f"数据权利未通过: {right}")

    documents = evidence.get("documents", [])
    if not documents:
        errors.append("没有合同/DPA/伦理或合规证据文件")
    for item in documents:
        rel = item.get("path", "")
        path = (ROOT / rel).resolve()
        if not rel or EVIDENCE_DIR.resolve() not in path.parents or not path.is_file():
            errors.append(f"证据文件不存在或越界: {rel}")
            continue
        if sha256(path) != item.get("sha256"):
            errors.append(f"证据 hash 不匹配: {rel}")

    datasets = manifest.get("datasets", [])
    if not datasets:
        errors.append("正式产品数据文件未登记")
    for item in datasets:
        rel = item.get("path", "")
        path = (ROOT / rel).resolve()
        allowed = (ROOT / "data" / "external").resolve()
        if not rel or allowed not in path.parents or not path.is_file():
            errors.append(f"产品数据文件不存在或不在 data/external: {rel}")
            continue
        if sha256(path) != item.get("sha256"):
            errors.append(f"产品数据 hash 不匹配: {rel}")

    if quality.get("status") != "PASS":
        errors.append("产品数据质量门禁未通过")
    if quality.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        errors.append("产品数据质量门禁 schema_version 不匹配")
    if quality.get("scope") != QUALITY_SCOPE:
        errors.append("产品数据质量门禁 scope 不匹配")
    expected_quality_bindings = {
        "product_data_manifest": DATA_MANIFEST.relative_to(ROOT).as_posix(),
        "product_data_manifest_sha256": sha256(DATA_MANIFEST) if DATA_MANIFEST.is_file() else None,
        "product_data_receipt": RECEIPT_PATH,
        "product_data_receipt_sha256": sha256(RECEIPT) if RECEIPT.is_file() else None,
    }
    for field, expected in expected_quality_bindings.items():
        if quality.get(field) != expected:
            errors.append(f"产品数据质量门禁未绑定当前文件: {field}")
    approval = quality.get("approval", {})
    if approval.get("approved") is not True:
        errors.append("产品数据质量门禁未具名批准")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not approval.get(field):
            errors.append(f"产品数据质量批准缺少字段: {field}")
    required_quality = [
        "deidentified",
        "dictionary_complete",
        "label_sources_complete",
        "units_and_ranges_pass",
        "stable_person_id",
        "person_level_split_possible",
        "target_population_coverage_reviewed",
        "medical_review_complete",
    ]
    for key in required_quality:
        if quality.get("checks", {}).get(key) is not True:
            errors.append(f"质量门禁未通过: {key}")

    receipt_gate = verify_product_data_receipt(
        ROOT,
        DATA_MANIFEST,
        REGISTRY,
        RECEIPT,
    )
    if receipt_gate.get("status") != "PASS":
        errors.extend(f"产品数据接收链未通过: {item}" for item in receipt_gate["errors"])
    if errors:
        machine_validation = {
            "status": "BLOCKED",
            "contains_raw_values": False,
            "errors": ["权利、质量或接收链未通过，未解析正式健康数据内容"],
            "datasets": [],
        }
    else:
        machine_validation = validate_registered_product_data(ROOT, DATA_MANIFEST)
        if machine_validation["status"] != "PASS":
            errors.extend(
                f"产品数据机器校验未通过: {item}" for item in machine_validation["errors"]
            )

    return {
        "status": "PASS" if not errors else "BLOCKED",
        "product_data_analysis_allowed": not errors,
        "product_training_allowed": False,
        "errors": errors,
        "machine_data_validation": machine_validation,
        "receipt_gate": receipt_gate,
    }


def verify() -> dict:
    pre_gate = verify_pre_sample_size()
    errors = list(pre_gate["errors"])
    if pre_gate["status"] != "PASS":
        sample_size_gate = {
            "status": "BLOCKED",
            "product_training_allowed": False,
            "errors": ["数据权利、质量、机器校验或接收链未通过，不能执行正式样本量分析"],
        }
    else:
        sample_size_gate = verify_product_sample_size_gate(
            ROOT,
            DATA_MANIFEST,
            ROOT / SAMPLE_SIZE_REPORT,
            ROOT / SAMPLE_SIZE_APPROVAL,
        )
    if sample_size_gate.get("status") != "PASS":
        errors.extend(f"正式样本量门禁未通过: {item}" for item in sample_size_gate["errors"])

    return {
        "status": "PASS" if not errors else "BLOCKED",
        "product_training_allowed": not errors,
        "errors": errors,
        "machine_data_validation": pre_gate["machine_data_validation"],
        "receipt_gate": pre_gate["receipt_gate"],
        "sample_size_gate": sample_size_gate,
    }


if __name__ == "__main__":
    result = verify()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["status"] == "PASS" else 2)
