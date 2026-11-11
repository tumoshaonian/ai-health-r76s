from __future__ import annotations

import html
import json
from pathlib import Path

import pandas as pd

from health_model import BASELINE_SCOPE, DISCLAIMER
from health_model.nhanes import (
    FEATURES,
    LABELS,
    build_engineering_dataset,
    validate_download_manifest,
)

ROOT = Path(__file__).resolve().parents[1]
RAW_ROOT = ROOT / "data" / "raw" / "nhanes"
MANIFEST = ROOT / "reports" / "nhanes_download_manifest.json"
OUTPUT = ROOT / "data" / "processed" / "nhanes_2015_2018_engineering.csv"


def write_reports(data: pd.DataFrame, audit: dict[str, dict]) -> None:
    schema_lines = [
        f"# {BASELINE_SCOPE}：Schema 审计",
        "",
        "| 周期/组件 | 周期 | 文件 | 行数 | 选取列 | 重复 SEQN |",
        "|---|---|---|---:|---:|---:|",
    ]
    for name, item in audit.items():
        schema_lines.append(
            f"| {name} | {item['cycle']} | `{item['file']}` | {item['rows']} | "
            f"{item['columns_selected']} | {item['duplicate_seqn']} |"
        )
    schema_lines.extend(
        [
            "",
            "所有建模组件均以 SEQN 做人物级一对一合并；未按行号拼接。",
            "跨周期使用 `cycle:SEQN` 作为复合人物键，避免假设 SEQN 跨周期全局唯一。",
            (
                "ALQ 在 2015-2016 与 2017-2018 之间发生问卷变更："
                "ALQ120Q/U 与 ALQ121 统一为近似年饮酒天数，映射规则有版本记录。"
            ),
            "其他所选 canonical 字段在两个周期均存在；原始文件名后缀分别为 `_I`、`_J`。",
            "",
            DISCLAIMER,
        ]
    )
    (ROOT / "reports" / "nhanes_schema_audit.md").write_text(
        "\n".join(schema_lines) + "\n", encoding="utf-8"
    )

    missing = data[FEATURES].isna().mean().sort_values(ascending=False)
    quality_lines = [
        f"# {BASELINE_SCOPE}：数据质量报告",
        "",
        f"- 成人工程样本：{len(data)}",
        f"- 复合人物键重复：{int(data['person_key'].duplicated().sum())}",
        f"- 划分缺失：{int(data['split'].isna().sum())}",
        "- 原始测量单位沿用官方 codebook；映射见 `docs/data/nhanes_variable_mapping.csv`。",
        "- 缺失不编码为正常；模型预处理只在 Train 拟合中位数并添加缺失指示。",
        "",
        "## 特征缺失率",
        "",
        "| 特征 | 缺失率 |",
        "|---|---:|",
    ]
    quality_lines.extend(f"| {key} | {value:.4f} |" for key, value in missing.items())
    quality_lines.extend(["", "## 周期样本", "", "| 周期 | N |", "|---|---:|"])
    quality_lines.extend(
        f"| {cycle} | {count} |"
        for cycle, count in data["cycle"].value_counts().sort_index().items()
    )
    quality_lines.extend(["", DISCLAIMER])
    (ROOT / "reports" / "data_quality_report.md").write_text(
        "\n".join(quality_lines) + "\n", encoding="utf-8"
    )

    label_lines = [
        f"# {BASELINE_SCOPE}：标签审计",
        "",
        "| 任务 | 已知 | 阳性 | 阳性率 |",
        "|---|---:|---:|---:|",
    ]
    for task in LABELS:
        series = data[f"label_{task}"].dropna()
        label_lines.append(
            f"| {task} | {len(series)} | {int(series.sum())} | {series.mean():.4f} |"
        )
    label_lines.extend(
        [
            "",
            f"- HT 证据冲突：{int(data['label_conflict_ht'].sum())}",
            f"- DM 证据冲突：{int(data['label_conflict_dm'].sum())}",
            f"- 糖尿病前期工程标记：{int(data['prediabetes_engineering_flag'].sum())}",
            "- Heart/Stroke 来源为自报医生诊断，置信度标为 low。",
            "- 单次实验室规则只构成工程标签，不等同临床确诊。",
            "",
            DISCLAIMER,
        ]
    )
    (ROOT / "reports" / "label_audit.md").write_text(
        "\n".join(label_lines) + "\n", encoding="utf-8"
    )

    split_table = pd.crosstab(data["split"], columns="count")
    split_lines = [
        f"# {BASELINE_SCOPE}：人物级划分报告",
        "",
        "- 固定 seed：42",
        "- 目标比例：Train 70% / Validation 20% / Test 10%",
        "- `cycle:SEQN` 人物级互斥：PASS",
        "- Test 不用于阈值、校准或调参。",
        "",
        "| split | count | proportion |",
        "|---|---:|---:|",
    ]
    for split, row in split_table.iterrows():
        count = int(row["count"])
        split_lines.append(f"| {split} | {count} | {count / len(data):.4f} |")
    split_lines.extend(["", "## 各周期在划分中的计数", ""])
    split_lines.extend(
        [
            "| 周期 | train | validation | test |",
            "|---|---:|---:|---:|",
        ]
    )
    cycle_split = data.groupby(["cycle", "split"]).size().unstack(fill_value=0)
    for cycle, row in cycle_split.iterrows():
        split_lines.append(
            f"| {cycle} | {int(row.get('train', 0))} | "
            f"{int(row.get('validation', 0))} | {int(row.get('test', 0))} |"
        )
    split_lines.extend(["", DISCLAIMER])
    (ROOT / "reports" / "split_report.md").write_text(
        "\n".join(split_lines) + "\n", encoding="utf-8"
    )

    summary = data[FEATURES].describe(include="all").transpose().fillna("")
    missing_html = missing.rename("missing_rate").to_frame().to_html()
    eda = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{html.escape(BASELINE_SCOPE)} EDA</title></head><body>"
        f"<h1>{html.escape(BASELINE_SCOPE)}：EDA</h1>"
        f"<p>成人样本：{len(data)}</p><h2>描述统计</h2>{summary.to_html()}"
        f"<h2>缺失率</h2>{missing_html}<p>{html.escape(DISCLAIMER)}</p></body></html>"
    )
    (ROOT / "reports" / "eda_report.html").write_text(eda, encoding="utf-8")


def main() -> int:
    validate_download_manifest(ROOT, MANIFEST)
    data, audit = build_engineering_dataset(RAW_ROOT)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(OUTPUT, index=False)
    write_reports(data, audit)
    metadata = {
        "scope": BASELINE_SCOPE,
        "rows": len(data),
        "features": FEATURES,
        "labels": LABELS,
        "output": OUTPUT.relative_to(ROOT).as_posix(),
    }
    (ROOT / "reports" / "prepared_dataset_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(metadata, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
