from __future__ import annotations

import numpy as np
import pandas as pd

from health_model.nhanes import build_labels, harmonize_alcohol_days, split_people


def _base_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "BPXSY1": [140.0, 110.0, np.nan],
            "BPXSY2": [138.0, 112.0, np.nan],
            "BPXSY3": [136.0, 108.0, np.nan],
            "BPXSY4": [np.nan, np.nan, np.nan],
            "BPXDI1": [90.0, 70.0, np.nan],
            "BPXDI2": [88.0, 72.0, np.nan],
            "BPXDI3": [86.0, 68.0, np.nan],
            "BPXDI4": [np.nan, np.nan, np.nan],
            "BPQ020": [2.0, 2.0, 9.0],
            "BPQ040A": [2.0, 2.0, np.nan],
            "LBXGH": [5.4, 6.0, np.nan],
            "LBXGLU": [90.0, 110.0, np.nan],
            "DIQ010": [2.0, 3.0, 9.0],
            "DIQ050": [2.0, 2.0, np.nan],
            "DIQ070": [2.0, 2.0, np.nan],
            "MCQ160B": [2.0, 2.0, np.nan],
            "MCQ160C": [2.0, 2.0, np.nan],
            "MCQ160D": [2.0, 2.0, np.nan],
            "MCQ160E": [2.0, 2.0, np.nan],
            "MCQ160F": [2.0, 1.0, np.nan],
        }
    )


def test_labels_preserve_unknown_and_prediabetes() -> None:
    result = build_labels(_base_frame())
    assert result.loc[0, "label_ht"] == 1.0
    assert result.loc[1, "label_ht"] == 0.0
    assert np.isnan(result.loc[2, "label_ht"])
    assert result.loc[1, "prediabetes_engineering_flag"]
    assert result.loc[1, "label_dm"] == 0.0
    assert result.loc[1, "label_stroke"] == 1.0
    assert np.isnan(result.loc[2, "label_stroke"])


def test_person_split_is_complete_and_disjoint() -> None:
    size = 100
    frame = pd.DataFrame(
        {
            "label_ht": [float(i % 2) for i in range(size)],
            "label_dm": [float((i // 2) % 2) for i in range(size)],
            "label_heart": [float((i // 4) % 2) for i in range(size)],
            "label_stroke": [float((i // 8) % 2) for i in range(size)],
        },
        index=range(size),
    )
    split = split_people(frame)
    assert split.notna().all()
    assert set(split.unique()) == {"train", "validation", "test"}
    assert split.value_counts().to_dict() == {"train": 70, "validation": 20, "test": 10}


def test_alcohol_harmonization_is_cycle_specific() -> None:
    old_cycle = pd.DataFrame({"ALQ120Q": [2.0, 3.0, 10.0, 0.0], "ALQ120U": [1.0, 2.0, 3.0, np.nan]})
    old_values = harmonize_alcohol_days(old_cycle, "I")
    assert np.allclose(old_values, [365.25 / 7 * 2, 36.0, 10.0, 0.0])
    new_cycle = pd.DataFrame({"ALQ121": [0.0, 1.0, 5.0, 10.0, 77.0]})
    new_values = harmonize_alcohol_days(new_cycle, "J")
    assert np.allclose(new_values.iloc[:4], [0.0, 365.0, 52.0, 1.5])
    assert np.isnan(new_values.iloc[4])
