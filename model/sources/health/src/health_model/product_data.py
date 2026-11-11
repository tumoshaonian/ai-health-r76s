from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

PRODUCT_SCOPE = "商业授权中国目标人群正式产品数据"
DEFAULT_CONTRACT = Path(__file__).resolve().parents[2] / "configs" / "product_data_contract.json"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_contract(path: Path = DEFAULT_CONTRACT) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_product_path(root: Path, relative: str) -> Path | None:
    allowed = (root / "data" / "external").resolve()
    candidate = (root / relative).resolve()
    if not relative or allowed not in candidate.parents:
        return None
    return candidate


def _validate_frame(
    frame: pd.DataFrame,
    item: dict[str, Any],
    contract: dict[str, Any],
    dataset_name: str,
) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    role = item.get("role")
    columns = set(frame.columns)
    missing = sorted(set(contract["required_columns"]) - columns)
    if missing:
        errors.append(f"{dataset_name}: 缺少必需字段 {missing}")

    casefold_columns = {str(column).strip().casefold(): str(column) for column in columns}
    forbidden = sorted(
        casefold_columns[name]
        for name in contract["direct_identifier_columns_forbidden"]
        if name.casefold() in casefold_columns
    )
    if forbidden:
        errors.append(f"{dataset_name}: 出现禁止的直接身份字段 {forbidden}")

    forbidden_provenance = sorted(
        casefold_columns[name.casefold()]
        for name in contract["forbidden_synthetic_provenance_columns"]
        if name.casefold() in casefold_columns
    )
    if forbidden_provenance:
        errors.append(
            f"{dataset_name}: 出现合成/模拟数据来源字段 {forbidden_provenance}，"
            "禁止进入正式产品训练"
        )

    for field in contract["required_nonempty_text_fields"]:
        if field not in frame:
            continue
        values = frame[field].astype("string").str.strip()
        if values.isna().any() or values.eq("").any():
            errors.append(f"{dataset_name}: {field} 存在空值")

    for field, allowed in contract["categorical_fields"].items():
        if field not in frame:
            continue
        values = frame[field].dropna().astype(str).str.strip()
        invalid_values = sorted(set(values) - set(allowed))
        if invalid_values:
            errors.append(f"{dataset_name}: {field} 出现非法枚举 {invalid_values}")

    if "person_id" in frame:
        person_id = frame["person_id"].astype("string").str.strip()
        prefixes = tuple(
            prefix.casefold() for prefix in contract["forbidden_synthetic_person_id_prefixes"]
        )
        synthetic_people = person_id.str.casefold().str.startswith(prefixes, na=False)
        if synthetic_people.any():
            errors.append(
                f"{dataset_name}: person_id 命中合成/演示前缀 "
                f"{int(synthetic_people.sum())} 行，禁止进入正式产品训练"
            )
    else:
        person_id = pd.Series(dtype="string")

    allowed_splits = set(contract["role_split_values"].get(role, []))
    observed_splits: set[str] = set()
    if "split" in frame:
        observed_splits = set(frame["split"].dropna().astype(str))
        invalid_splits = sorted(observed_splits - allowed_splits)
        if invalid_splits:
            errors.append(f"{dataset_name}: role={role} 出现非法 split {invalid_splits}")
        if role == "development" and observed_splits != allowed_splits:
            errors.append(f"{dataset_name}: development 必须同时包含 train/validation/test")
        if role == "independent_validation" and not observed_splits:
            errors.append(f"{dataset_name}: 独立验证集没有有效 split")
        if not person_id.empty:
            split_counts = (
                pd.DataFrame({"person_id": person_id, "split": frame["split"]})
                .dropna()
                .groupby("person_id")["split"]
                .nunique()
            )
            if split_counts.gt(1).any():
                errors.append(f"{dataset_name}: 同一 person_id 跨多个 split")

    if "measurement_date" in frame:
        dates = pd.to_datetime(frame["measurement_date"], errors="coerce")
        if dates.isna().any():
            errors.append(f"{dataset_name}: measurement_date 存在无效或空日期")
    if {"person_id", "measurement_date"}.issubset(columns) and frame.duplicated(
        ["person_id", "measurement_date"]
    ).any():
        errors.append(f"{dataset_name}: person_id+measurement_date 记录重复")

    column_units = item.get("column_units", {})
    for field, rule in contract["numeric_fields"].items():
        if field not in frame:
            continue
        if column_units.get(field) != rule["unit"]:
            errors.append(f"{dataset_name}: {field} 单位缺失或不匹配，要求 {rule['unit']}")
        numeric = pd.to_numeric(frame[field], errors="coerce")
        newly_invalid = frame[field].notna() & numeric.isna()
        if newly_invalid.any():
            errors.append(f"{dataset_name}: {field} 含非数值内容")
        out_of_range = numeric.notna() & (numeric.lt(rule["minimum"]) | numeric.gt(rule["maximum"]))
        if out_of_range.any():
            errors.append(f"{dataset_name}: {field} 越界 {int(out_of_range.sum())} 行")

    label_stats: dict[str, Any] = {}
    for task in ("ht", "dm", "heart", "stroke"):
        label = f"label_{task}"
        source = f"label_source_{task}"
        if label not in frame or source not in frame:
            continue
        numeric = pd.to_numeric(frame[label], errors="coerce")
        invalid = numeric.notna() & ~numeric.isin(contract["label_values"])
        if invalid.any():
            errors.append(f"{dataset_name}: {label} 只能为 0/1/空")
        source_values = frame[source].astype("string")
        source_required = numeric.notna() & (
            source_values.isna() | source_values.str.strip().eq("")
        )
        if source_required.any():
            errors.append(f"{dataset_name}: {label} 有值但标签来源缺失")
        invalid_source = source_values.notna() & ~source_values.isin(
            contract["label_source_values"]
        )
        if invalid_source.any():
            errors.append(f"{dataset_name}: {source} 出现未批准枚举")
        usable = numeric.dropna()
        label_stats[task] = {
            "observed": len(usable),
            "positive": int(usable.eq(1).sum()),
            "negative": int(usable.eq(0).sum()),
        }
        if usable.nunique() < 2:
            errors.append(f"{dataset_name}: {label} 缺少正类或负类")
        if "split" in frame:
            for split_name in observed_splits:
                split_usable = numeric.loc[frame["split"].astype(str).eq(split_name)].dropna()
                if split_usable.nunique() < 2:
                    errors.append(
                        f"{dataset_name}: {split_name} 的 {label} 缺少正类、负类或有效标签"
                    )

    stats = {
        "dataset": dataset_name,
        "role": role,
        "rows": len(frame),
        "persons": int(person_id.nunique()) if not person_id.empty else 0,
        "splits": sorted(observed_splits),
        "labels": label_stats,
    }
    return errors, stats


def validate_registered_product_data(
    root: Path,
    manifest_path: Path,
    contract_path: Path = DEFAULT_CONTRACT,
) -> dict[str, Any]:
    errors: list[str] = []
    try:
        contract = load_contract(contract_path)
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        return {
            "scope": PRODUCT_SCOPE,
            "status": "FAIL",
            "errors": [f"产品数据合同无法读取: {exc}"],
            "datasets": [],
        }
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "scope": PRODUCT_SCOPE,
            "contract_version": contract["schema_version"],
            "status": "FAIL",
            "errors": [f"产品数据 manifest 无法读取: {exc}"],
            "datasets": [],
            "contains_raw_values": False,
        }

    if manifest.get("schema_version") != contract["schema_version"]:
        errors.append("manifest schema_version 与产品数据合同不一致")
    items = manifest.get("datasets", [])
    roles = {item.get("role") for item in items}
    missing_roles = sorted(set(contract["required_roles"]) - roles)
    if missing_roles:
        errors.append(f"缺少数据角色: {missing_roles}")

    all_people: set[str] = set()
    dataset_stats: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        name = item.get("path") or f"datasets[{index}]"
        role = item.get("role")
        if role not in contract["required_roles"]:
            errors.append(f"{name}: 未知 role={role}")
            continue
        path = _safe_product_path(root, str(item.get("path", "")))
        if path is None or not path.is_file():
            errors.append(f"{name}: 文件不存在或不在 data/external")
            continue
        if any("charls" in part.casefold() for part in path.parts):
            errors.append(f"{name}: 命中永久排除数据源名称")
            continue
        if path.suffix.casefold() not in contract["allowed_suffixes"]:
            errors.append(f"{name}: 仅允许 {contract['allowed_suffixes']}")
            continue
        if file_sha256(path) != item.get("sha256"):
            errors.append(f"{name}: SHA256 不匹配")
            continue
        try:
            frame = pd.read_csv(path)
        except (OSError, pd.errors.ParserError, UnicodeDecodeError) as exc:
            errors.append(f"{name}: CSV 无法读取: {exc}")
            continue
        frame_errors, stats = _validate_frame(frame, item, contract, name)
        errors.extend(frame_errors)
        dataset_stats.append(stats)
        if "person_id" in frame:
            people = set(frame["person_id"].dropna().astype(str).str.strip())
            overlap = sorted(people.intersection(all_people))
            if overlap:
                errors.append(f"{name}: 与其他登记数据 person_id 重叠 {len(overlap)} 人")
            all_people.update(people)

    return {
        "scope": PRODUCT_SCOPE,
        "contract_version": contract["schema_version"],
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "datasets": dataset_stats,
        "contains_raw_values": False,
    }
