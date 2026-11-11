from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

RECEIPT_CONTRACT = Path(__file__).resolve().parents[2] / "configs" / "product_data_receipt_contract.json"
RECEIPT_PATH = "docs/compliance/data_rights_evidence/product_data_receipt.json"
EVIDENCE_REGISTRY_PATH = "docs/compliance/data_rights_evidence/evidence_registry.json"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path, label: str, errors: list[str]) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{label} 无法读取: {exc}")
        return {}
    if not isinstance(payload, dict):
        errors.append(f"{label} 必须为 JSON 对象")
        return {}
    return payload


def _inside(root: Path, relative: object, allowed: Path) -> Path | None:
    if not isinstance(relative, str) or not relative:
        return None
    candidate = (root / relative).resolve()
    return candidate if allowed.resolve() in candidate.parents else None


def _valid_date(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _blocked(errors: list[str]) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "receipt_complete": False,
        "product_data_analysis_allowed": False,
        "product_training_allowed": False,
        "contains_raw_values": False,
        "errors": errors,
    }


def verify_product_data_receipt(
    root: Path,
    manifest_path: Path,
    registry_path: Path,
    receipt_path: Path,
    contract_path: Path = RECEIPT_CONTRACT,
) -> dict[str, Any]:
    """Verify dataset-to-rights provenance without copying contract or health content."""

    root = root.resolve()
    evidence_root = (root / "docs" / "compliance" / "data_rights_evidence").resolve()
    errors: list[str] = []
    contract = _read_json(contract_path, "数据接收合同", errors)
    manifest = _read_json(manifest_path, "产品数据 manifest", errors)
    registry = _read_json(registry_path, "数据权利 registry", errors)
    receipt = _read_json(receipt_path, "产品数据接收记录", errors)
    if errors:
        return _blocked(errors)
    if receipt_path.resolve() != (root / RECEIPT_PATH).resolve():
        errors.append("产品数据接收记录未使用标准路径")
    if registry_path.resolve() != (root / EVIDENCE_REGISTRY_PATH).resolve():
        errors.append("数据权利 registry 未使用标准路径")
    expected_receipt = {
        "schema_version": contract.get("schema_version"),
        "scope": contract.get("scope"),
        "status": contract.get("receipt_status"),
        "product_data_manifest": manifest_path.relative_to(root).as_posix(),
        "product_data_manifest_sha256": file_sha256(manifest_path),
    }
    for field, expected in expected_receipt.items():
        if receipt.get(field) != expected:
            errors.append(f"产品数据接收记录字段不匹配: {field}")
    checks = receipt.get("checks")
    if not isinstance(checks, dict):
        errors.append("产品数据接收记录 checks 必须为对象")
        checks = {}
    for field in contract.get("required_receipt_checks", []):
        if checks.get(field) is not True:
            errors.append(f"产品数据接收检查未通过: {field}")
    for field in ["received_by", "role", "received_at", "receipt_id"]:
        if not receipt.get(field):
            errors.append(f"产品数据接收记录缺少责任字段: {field}")
    if receipt.get("received_at") and _valid_date(receipt.get("received_at")) is None:
        errors.append("产品数据 received_at 不是合法 ISO 日期时间")

    evidence_documents = registry.get("documents")
    evidence_by_id: dict[str, dict[str, Any]] = {}
    if not isinstance(evidence_documents, list) or not evidence_documents:
        errors.append("数据权利 registry 没有可绑定的证据文档")
        evidence_documents = []
    required_evidence_fields = set(contract.get("required_evidence_document_fields", []))
    for item in evidence_documents:
        if not isinstance(item, dict) or not required_evidence_fields.issubset(item):
            errors.append("数据权利证据文档缺少 ID、路径、hash 或覆盖范围")
            continue
        evidence_id = item["evidence_id"]
        if not isinstance(evidence_id, str) or not evidence_id or evidence_id in evidence_by_id:
            errors.append("数据权利 evidence_id 缺失或重复")
            continue
        path = _inside(root, item["path"], evidence_root)
        if path is None or not path.is_file() or file_sha256(path) != item["sha256"]:
            errors.append(f"数据权利证据缺失、越界或 hash 不匹配: {evidence_id}")
        covers = item["covers_dataset_ids"]
        if not isinstance(covers, list) or not covers or len(covers) != len(set(covers)):
            errors.append(f"数据权利证据覆盖数据集列表非法: {evidence_id}")
        evidence_by_id[evidence_id] = item

    manifest_items = manifest.get("datasets")
    receipt_items = receipt.get("datasets")
    if not isinstance(manifest_items, list) or not manifest_items:
        errors.append("产品数据 manifest 没有数据集")
        manifest_items = []
    if not isinstance(receipt_items, list) or not receipt_items:
        errors.append("产品数据接收记录没有数据集")
        receipt_items = []
    manifest_by_path = {item.get("path"): item for item in manifest_items if isinstance(item, dict)}
    receipt_paths = [item.get("path") for item in receipt_items if isinstance(item, dict)]
    if len(manifest_by_path) != len(manifest_items):
        errors.append("产品数据 manifest 路径缺失或重复")
    if set(receipt_paths) != set(manifest_by_path) or len(receipt_paths) != len(set(receipt_paths)):
        errors.append("产品数据接收记录未与 manifest 数据集一一对应")

    required_dataset_fields = set(contract.get("required_dataset_fields", []))
    forbidden = [str(marker).casefold() for marker in contract.get("forbidden_path_markers", [])]
    dataset_ids: set[str] = set()
    for item in receipt_items:
        if not isinstance(item, dict) or not required_dataset_fields.issubset(item):
            errors.append("产品数据接收项缺少必需字段")
            continue
        dataset_id = item["dataset_id"]
        if not isinstance(dataset_id, str) or not dataset_id or dataset_id in dataset_ids:
            errors.append("产品数据 dataset_id 缺失或重复")
            continue
        dataset_ids.add(dataset_id)
        manifest_item = manifest_by_path.get(item["path"], {})
        for field in ["path", "sha256", "role"]:
            if item.get(field) != manifest_item.get(field):
                errors.append(f"{dataset_id}: 接收记录与 manifest 的 {field} 不一致")
        data_path = _inside(root, item["path"], (root / "data" / "external").resolve())
        if data_path is None or not data_path.is_file() or file_sha256(data_path) != item["sha256"]:
            errors.append(f"{dataset_id}: 数据文件缺失、越界或 hash 不匹配")
        if any(marker in str(item["path"]).casefold() for marker in forbidden):
            errors.append(f"{dataset_id}: 数据路径命中被排除来源标记")
        for field in ["dataset_version", "source_organization"]:
            if not isinstance(item.get(field), str) or not item[field].strip():
                errors.append(f"{dataset_id}: {field} 缺失")
        if item.get("acquisition_route") not in contract.get("allowed_acquisition_routes", []):
            errors.append(f"{dataset_id}: acquisition_route 未批准")
        start = _valid_date(item.get("source_period_start"))
        end = _valid_date(item.get("source_period_end"))
        if start is None or end is None or start > end:
            errors.append(f"{dataset_id}: 来源时间范围非法")
        rights_ids = item.get("rights_evidence_ids")
        if not isinstance(rights_ids, list) or not rights_ids or len(rights_ids) != len(set(rights_ids)):
            errors.append(f"{dataset_id}: 权利证据 ID 列表非法")
            rights_ids = []
        for evidence_id in rights_ids:
            evidence = evidence_by_id.get(evidence_id)
            if evidence is None or dataset_id not in evidence.get("covers_dataset_ids", []):
                errors.append(f"{dataset_id}: 权利证据 {evidence_id} 未明确覆盖该数据集")
        for field in ["data_dictionary", "label_definition", "deidentification_record"]:
            document = item.get(field)
            required_fields = set(contract.get("required_supporting_document_fields", []))
            if not isinstance(document, dict) or not required_fields.issubset(document):
                errors.append(f"{dataset_id}: {field} 绑定结构非法")
                continue
            path = _inside(root, document["path"], evidence_root)
            if (
                path is None
                or not path.is_file()
                or file_sha256(path) != document["sha256"]
                or any(marker in document["path"].casefold() for marker in forbidden)
            ):
                errors.append(f"{dataset_id}: {field} 缺失、越界、被排除或 hash 不匹配")

    return {
        "schema_version": contract.get("schema_version"),
        "scope": contract.get("scope"),
        "status": "PASS" if not errors else "BLOCKED",
        "receipt_complete": not errors,
        "product_data_analysis_allowed": not errors,
        "product_training_allowed": False,
        "receipt": RECEIPT_PATH,
        "receipt_sha256": file_sha256(receipt_path),
        "evidence_registry": registry_path.relative_to(root).as_posix(),
        "evidence_registry_sha256": file_sha256(registry_path),
        "product_data_manifest": manifest_path.relative_to(root).as_posix(),
        "product_data_manifest_sha256": file_sha256(manifest_path),
        "dataset_ids": sorted(dataset_ids),
        "contains_raw_values": False,
        "errors": errors,
    }
