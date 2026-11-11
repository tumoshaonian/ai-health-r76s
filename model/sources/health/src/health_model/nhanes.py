from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

QUESTION_UNKNOWN = {7.0, 9.0, 77.0, 99.0, 777.0, 999.0, 7777.0, 9999.0}
FEATURES = [
    "age",
    "gender",
    "height",
    "weight",
    "bmi",
    "waist",
    "sbp",
    "dbp",
    "glucose",
    "hba1c",
    "total_cholesterol",
    "hdl",
    "ldl",
    "triglycerides",
    "creatinine",
    "bun",
    "uric_acid",
    "wbc",
    "hemoglobin",
    "platelet",
    "smoking_current",
    "alcohol_days_per_year",
    "sedentary_minutes",
    "sleep_weekday_hours",
]
LABELS = ["ht", "dm", "heart", "stroke"]


@dataclass(frozen=True)
class ComponentSpec:
    file: str
    columns: tuple[str, ...]


CYCLE_SUFFIXES = {"2015-2016": "I", "2017-2018": "J"}


def component_specs(suffix: str) -> dict[str, ComponentSpec]:
    specs = {
        "demo": ComponentSpec(f"DEMO_{suffix}.XPT", ("SEQN", "RIDAGEYR", "RIAGENDR", "WTMEC2YR")),
        "bmx": ComponentSpec(f"BMX_{suffix}.XPT", ("SEQN", "BMXHT", "BMXWT", "BMXBMI", "BMXWAIST")),
        "bpx": ComponentSpec(
            f"BPX_{suffix}.XPT",
            (
                "SEQN",
                "BPXSY1",
                "BPXSY2",
                "BPXSY3",
                "BPXSY4",
                "BPXDI1",
                "BPXDI2",
                "BPXDI3",
                "BPXDI4",
            ),
        ),
        "ghb": ComponentSpec(f"GHB_{suffix}.XPT", ("SEQN", "LBXGH")),
        "glu": ComponentSpec(f"GLU_{suffix}.XPT", ("SEQN", "LBXGLU")),
        "biopro": ComponentSpec(f"BIOPRO_{suffix}.XPT", ("SEQN", "LBXSCR", "LBXSBU", "LBXSUA")),
        "tchol": ComponentSpec(f"TCHOL_{suffix}.XPT", ("SEQN", "LBXTC")),
        "hdl": ComponentSpec(f"HDL_{suffix}.XPT", ("SEQN", "LBDHDD")),
        "trigly": ComponentSpec(f"TRIGLY_{suffix}.XPT", ("SEQN", "LBXTR", "LBDLDL")),
        "cbc": ComponentSpec(f"CBC_{suffix}.XPT", ("SEQN", "LBXWBCSI", "LBXHGB", "LBXPLTSI")),
        "diq": ComponentSpec(f"DIQ_{suffix}.XPT", ("SEQN", "DIQ010", "DIQ050", "DIQ070")),
        "bpq": ComponentSpec(f"BPQ_{suffix}.XPT", ("SEQN", "BPQ020", "BPQ040A")),
        "mcq": ComponentSpec(
            f"MCQ_{suffix}.XPT",
            ("SEQN", "MCQ160B", "MCQ160C", "MCQ160D", "MCQ160E", "MCQ160F"),
        ),
        "smq": ComponentSpec(f"SMQ_{suffix}.XPT", ("SEQN", "SMQ020", "SMQ040")),
        "paq": ComponentSpec(f"PAQ_{suffix}.XPT", ("SEQN", "PAD680")),
        "slq": ComponentSpec(f"SLQ_{suffix}.XPT", ("SEQN", "SLD012")),
    }
    specs["alq"] = (
        ComponentSpec(f"ALQ_{suffix}.XPT", ("SEQN", "ALQ120Q", "ALQ120U"))
        if suffix == "I"
        else ComponentSpec(f"ALQ_{suffix}.XPT", ("SEQN", "ALQ121"))
    )
    return specs


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_download_manifest(root: Path, manifest_path: Path) -> None:
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if payload.get("dataset") != "NHANES" or payload.get("scope") != "engineering_baseline_only":
        raise ValueError("下载清单不是允许的 NHANES 工程基线")
    for item in payload.get("files", []):
        path = root / item["relative_path"]
        if not path.is_file():
            raise FileNotFoundError(path)
        if file_sha256(path) != item["sha256"]:
            raise ValueError(f"原始文件 hash 不匹配: {path}")


def read_component(raw_dir: Path, spec: ComponentSpec) -> pd.DataFrame:
    frame = pd.read_sas(raw_dir / spec.file, format="xport")
    missing = sorted(set(spec.columns) - set(frame.columns))
    if missing:
        raise ValueError(f"{spec.file} 缺少变量: {missing}")
    result = frame.loc[:, list(spec.columns)].copy()
    if result["SEQN"].isna().any() or result["SEQN"].duplicated().any():
        raise ValueError(f"{spec.file} 的 SEQN 为空或重复")
    return result


def yes_no_known(series: pd.Series) -> pd.Series:
    cleaned = series.mask(series.isin(QUESTION_UNKNOWN))
    return cleaned.isin([1.0, 2.0])


def any_positive(frame: pd.DataFrame, columns: list[str]) -> pd.Series:
    return frame[columns].eq(1.0).any(axis=1)


def build_labels(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    systolic = [f"BPXSY{i}" for i in range(1, 5)]
    diastolic = [f"BPXDI{i}" for i in range(1, 5)]
    result["sbp_reading_count"] = result[systolic].notna().sum(axis=1)
    result["dbp_reading_count"] = result[diastolic].notna().sum(axis=1)
    result["sbp"] = result[systolic].mean(axis=1)
    result["dbp"] = result[diastolic].mean(axis=1)

    ht_measure = (result["sbp"] >= 130.0) | (result["dbp"] >= 80.0)
    ht_history = result["BPQ020"].eq(1.0)
    ht_medication = result["BPQ040A"].eq(1.0)
    ht_known = (
        result["sbp"].notna()
        | result["dbp"].notna()
        | yes_no_known(result["BPQ020"])
        | yes_no_known(result["BPQ040A"])
    )
    result["label_ht"] = np.where(
        ht_measure | ht_history | ht_medication, 1.0, np.where(ht_known, 0.0, np.nan)
    )
    result["label_confidence_ht"] = np.select(
        [ht_measure, ht_history | ht_medication], ["high", "medium"], default="unknown"
    )
    result["label_conflict_ht"] = (ht_measure & result["BPQ020"].eq(2.0)) | (
        ~ht_measure & result["sbp"].notna() & ht_history
    )

    dm_lab = (result["LBXGH"] >= 6.5) | (result["LBXGLU"] >= 126.0)
    dm_history = result["DIQ010"].eq(1.0)
    dm_medication = result["DIQ050"].eq(1.0) | result["DIQ070"].eq(1.0)
    dm_history_known = result["DIQ010"].isin([1.0, 2.0, 3.0])
    dm_known = (
        result["LBXGH"].notna()
        | result["LBXGLU"].notna()
        | dm_history_known
        | yes_no_known(result["DIQ050"])
        | yes_no_known(result["DIQ070"])
    )
    result["label_dm"] = np.where(
        dm_lab | dm_history | dm_medication, 1.0, np.where(dm_known, 0.0, np.nan)
    )
    result["prediabetes_engineering_flag"] = (
        (
            result["LBXGH"].between(5.7, 6.4, inclusive="both")
            | result["LBXGLU"].between(100.0, 125.0, inclusive="both")
            | result["DIQ010"].eq(3.0)
        )
        & ~dm_lab
        & ~dm_history
        & ~dm_medication
    )
    result["label_confidence_dm"] = np.select(
        [dm_lab, dm_history | dm_medication], ["high", "medium"], default="unknown"
    )
    result["label_conflict_dm"] = (dm_lab & result["DIQ010"].eq(2.0)) | (
        ~dm_lab & (result["LBXGH"].notna() | result["LBXGLU"].notna()) & dm_history
    )

    heart_columns = ["MCQ160B", "MCQ160C", "MCQ160D", "MCQ160E"]
    heart_positive = any_positive(result, heart_columns)
    heart_known = result[heart_columns].isin([1.0, 2.0]).all(axis=1)
    result["label_heart"] = np.where(heart_positive, 1.0, np.where(heart_known, 0.0, np.nan))
    result["label_confidence_heart"] = np.where(result["label_heart"].notna(), "low", "unknown")

    stroke_known = yes_no_known(result["MCQ160F"])
    result["label_stroke"] = np.where(
        result["MCQ160F"].eq(1.0), 1.0, np.where(stroke_known, 0.0, np.nan)
    )
    result["label_confidence_stroke"] = np.where(result["label_stroke"].notna(), "low", "unknown")
    return result


def harmonize_alcohol_days(frame: pd.DataFrame, suffix: str) -> pd.Series:
    if suffix == "I":
        quantity = frame["ALQ120Q"].mask(frame["ALQ120Q"].isin(QUESTION_UNKNOWN))
        factors = frame["ALQ120U"].map({1.0: 365.25 / 7, 2.0: 12.0, 3.0: 1.0})
        annual = (quantity * factors).clip(lower=0, upper=365)
        return annual.where(quantity.ne(0), 0.0)
    category_midpoints = {
        0.0: 0.0,
        1.0: 365.0,
        2.0: 330.0,
        3.0: 182.0,
        4.0: 104.0,
        5.0: 52.0,
        6.0: 30.0,
        7.0: 12.0,
        8.0: 9.0,
        9.0: 4.5,
        10.0: 1.5,
    }
    return frame["ALQ121"].map(category_midpoints)


def map_features(frame: pd.DataFrame, suffix: str = "J") -> pd.DataFrame:
    result = frame.copy()
    result["age"] = result["RIDAGEYR"]
    result["gender"] = result["RIAGENDR"]
    result["height"] = result["BMXHT"]
    result["weight"] = result["BMXWT"]
    result["bmi"] = result["BMXBMI"]
    result["waist"] = result["BMXWAIST"]
    result["glucose"] = result["LBXGLU"]
    result["hba1c"] = result["LBXGH"]
    result["total_cholesterol"] = result["LBXTC"]
    result["hdl"] = result["LBDHDD"]
    result["ldl"] = result["LBDLDL"]
    result["triglycerides"] = result["LBXTR"]
    result["creatinine"] = result["LBXSCR"]
    result["bun"] = result["LBXSBU"]
    result["uric_acid"] = result["LBXSUA"]
    result["wbc"] = result["LBXWBCSI"]
    result["hemoglobin"] = result["LBXHGB"]
    result["platelet"] = result["LBXPLTSI"]
    result["smoking_current"] = np.select(
        [
            result["SMQ020"].eq(2.0),
            result["SMQ020"].eq(1.0) & result["SMQ040"].isin([1.0, 2.0]),
            result["SMQ020"].eq(1.0) & result["SMQ040"].eq(3.0),
        ],
        [0.0, 1.0, 0.0],
        default=np.nan,
    )
    result["alcohol_days_per_year"] = harmonize_alcohol_days(result, suffix)
    result["sedentary_minutes"] = result["PAD680"].mask(
        result["PAD680"].isin(QUESTION_UNKNOWN) | result["PAD680"].gt(1440)
    )
    result["sleep_weekday_hours"] = result["SLD012"].mask(
        result["SLD012"].isin(QUESTION_UNKNOWN) | ~result["SLD012"].between(0, 24)
    )
    return result


def safe_stratify(labels: pd.Series, test_size: float) -> pd.Series | None:
    counts = labels.value_counts()
    test_count = math.ceil(len(labels) * test_size)
    train_count = len(labels) - test_count
    if counts.empty or counts.min() < 2:
        return None
    if len(counts) > min(train_count, test_count):
        return None
    return labels


def split_people(frame: pd.DataFrame, seed: int = 42) -> pd.Series:
    signatures = (
        frame[[f"label_{name}" for name in LABELS]]
        .fillna(-1)
        .astype(int)
        .astype(str)
        .agg("".join, axis=1)
    )
    counts = signatures.value_counts()
    strata = signatures.where(signatures.map(counts).ge(3), "rare")
    stratify = safe_stratify(strata, test_size=0.30)
    train_ids, holdout_ids = train_test_split(
        frame.index, test_size=0.30, random_state=seed, stratify=stratify
    )
    holdout_strata = strata.loc[holdout_ids]
    holdout_counts = holdout_strata.value_counts()
    holdout_strata = holdout_strata.where(holdout_strata.map(holdout_counts).ge(2), "rare")
    second_stratify = safe_stratify(holdout_strata, test_size=1 / 3)
    validation_ids, test_ids = train_test_split(
        holdout_ids,
        test_size=1 / 3,
        random_state=seed,
        stratify=second_stratify,
    )
    split = pd.Series(index=frame.index, dtype="string")
    split.loc[train_ids] = "train"
    split.loc[validation_ids] = "validation"
    split.loc[test_ids] = "test"
    return split


def build_cycle_dataset(
    raw_dir: Path, cycle: str, suffix: str
) -> tuple[pd.DataFrame, dict[str, dict]]:
    frames: dict[str, pd.DataFrame] = {}
    audit: dict[str, dict] = {}
    for name, spec in component_specs(suffix).items():
        frame = read_component(raw_dir, spec)
        frames[name] = frame
        audit[f"{cycle}/{name}"] = {
            "cycle": cycle,
            "file": spec.file,
            "rows": len(frame),
            "columns_selected": len(frame.columns),
            "duplicate_seqn": int(frame["SEQN"].duplicated().sum()),
        }

    merged = frames.pop("demo")
    for name, frame in frames.items():
        before = len(merged)
        merged = merged.merge(frame, on="SEQN", how="left", validate="one_to_one")
        if len(merged) != before:
            raise AssertionError(f"合并 {name} 改变了人物行数")

    merged = merged.loc[merged["RIDAGEYR"].ge(18)].copy()
    merged = build_labels(merged)
    merged = map_features(merged, suffix)
    merged["cycle"] = cycle
    merged["person_key"] = cycle + ":" + merged["SEQN"].astype("Int64").astype(str)
    return merged, audit


def build_engineering_dataset(raw_root: Path) -> tuple[pd.DataFrame, dict[str, dict]]:
    cycle_frames = []
    combined_audit: dict[str, dict] = {}
    for cycle, suffix in CYCLE_SUFFIXES.items():
        cycle_frame, cycle_audit = build_cycle_dataset(raw_root / cycle, cycle, suffix)
        cycle_frames.append(cycle_frame)
        combined_audit.update(cycle_audit)
    merged = pd.concat(cycle_frames, ignore_index=True, sort=False)
    if merged["person_key"].duplicated().any():
        raise ValueError("跨周期 person_key 重复")
    merged = merged.set_index("person_key", drop=False)
    merged["split"] = split_people(merged)
    output_columns = (
        ["person_key", "cycle", "SEQN", "split", "WTMEC2YR"]
        + FEATURES
        + [f"label_{name}" for name in LABELS]
        + [
            "label_confidence_ht",
            "label_confidence_dm",
            "label_confidence_heart",
            "label_confidence_stroke",
            "label_conflict_ht",
            "label_conflict_dm",
            "prediabetes_engineering_flag",
            "sbp_reading_count",
            "dbp_reading_count",
        ]
    )
    return (
        merged.loc[:, output_columns].reset_index(drop=True),
        combined_audit,
    )
