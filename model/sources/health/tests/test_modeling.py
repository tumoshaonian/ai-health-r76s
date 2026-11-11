from __future__ import annotations

import numpy as np

from health_model.modeling import (
    apply_platt,
    binary_metrics,
    expected_calibration_error,
    fit_platt,
    select_threshold,
)


def test_metrics_and_calibration_are_finite() -> None:
    y = np.array([0, 0, 0, 1, 1, 1])
    raw = np.array([0.1, 0.2, 0.4, 0.6, 0.8, 0.9])
    calibrator = fit_platt(raw, y)
    probability = apply_platt(calibrator, raw)
    threshold = select_threshold(y, probability)
    metrics = binary_metrics(y, probability, threshold)
    assert 0 <= expected_calibration_error(y, probability) <= 1
    assert 0.05 <= threshold <= 0.95
    assert all(np.isfinite(value) for value in metrics.values())
