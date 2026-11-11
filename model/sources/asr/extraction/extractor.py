"""Extract confirmable health measurements from one ASR final string."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from .date_parser import parse_date
from .normalizer import normalize_spoken_text
from .patterns import (
    GLUCOSE,
    HEART_RATE,
    HEIGHT,
    HEIGHT_METERS_SPOKEN,
    OWNER_PATTERN,
    PRESSURE_EXPLICIT,
    PRESSURE_PAIR,
    TEMPERATURE,
    WEIGHT,
)


RANGES = {
    "blood_glucose": (1.0, 40.0),
    "heart_rate": (20.0, 250.0),
    "temperature": (30.0, 45.0),
    "weight": (2.0, 500.0),
    "height": (30.0, 250.0),
}
LABELS = {
    "blood_pressure": "血压",
    "blood_glucose": "血糖",
    "heart_rate": "心率",
    "temperature": "体温",
    "weight": "体重",
    "height": "身高",
}


def owner_from_text(text: str) -> tuple[str, float]:
    match = OWNER_PATTERN.search(text)
    if not match:
        return "本人", 0.6
    owner = match.group("owner")
    return owner, 0.95


def measurement(
    metric: str,
    value: float,
    unit: str,
    confidence: float = 0.94,
    value_secondary: float | None = None,
) -> dict[str, Any]:
    warning = None
    if metric == "blood_pressure":
        valid = 50 <= value <= 260 and value_secondary is not None and 30 <= value_secondary <= 160
    else:
        lower, upper = RANGES[metric]
        valid = lower <= value <= upper
    if not valid:
        warning = "数值超出常见录入范围，请人工核对"
        confidence = min(confidence, 0.4)
    return {
        "metric": metric,
        "label": LABELS[metric],
        "value": round(value, 4),
        "value_secondary": round(value_secondary, 4) if value_secondary is not None else None,
        "unit": unit,
        "confidence": confidence,
        "warning": warning,
    }


def extract(text: str, today: date | None = None) -> dict[str, Any]:
    normalized = normalize_spoken_text(text)
    owner, owner_confidence = owner_from_text(normalized)
    measured_on, date_confidence = parse_date(normalized, today=today)
    measurements: list[dict[str, Any]] = []

    pressure = PRESSURE_EXPLICIT.search(normalized) or PRESSURE_PAIR.search(normalized)
    if pressure:
        measurements.append(
            measurement(
                "blood_pressure",
                float(pressure.group("high")),
                "mmHg",
                value_secondary=float(pressure.group("low")),
            )
        )

    glucose = GLUCOSE.search(normalized)
    if glucose:
        measurements.append(measurement("blood_glucose", float(glucose.group("value")), "mmol/L"))

    heart_rate = HEART_RATE.search(normalized)
    if heart_rate:
        measurements.append(measurement("heart_rate", float(heart_rate.group("value")), "bpm"))

    temperature = TEMPERATURE.search(normalized)
    if temperature:
        measurements.append(measurement("temperature", float(temperature.group("value")), "°C"))

    weight = WEIGHT.search(normalized)
    if weight:
        value = float(weight.group("value"))
        unit = weight.group("unit") or "kg"
        if unit == "斤":
            value *= 0.5
        measurements.append(measurement("weight", value, "kg"))

    spoken_height = HEIGHT_METERS_SPOKEN.search(normalized)
    if spoken_height:
        value = float(spoken_height.group("meters")) * 100 + float(
            spoken_height.group("centimeters")
        )
        measurements.append(measurement("height", value, "cm"))
    else:
        height = HEIGHT.search(normalized)
        if height:
            value = float(height.group("value"))
            unit = height.group("unit") or "cm"
            if unit in ("米", "m"):
                value *= 100
            measurements.append(measurement("height", value, "cm"))

    confidences = [item["confidence"] for item in measurements]
    overall = sum(confidences) / len(confidences) if confidences else 0.0
    return {
        "text_original": text,
        "text_normalized": normalized,
        "owner": owner,
        "owner_confidence": owner_confidence,
        "date": measured_on,
        "date_confidence": date_confidence,
        "measurements": measurements,
        "confidence": round(overall, 4),
        "requires_confirmation": bool(measurements),
    }


V3_METRICS = {"blood_pressure", "blood_glucose"}


def build_v3_records(
    payload: dict[str, Any], created_at: datetime | None = None
) -> list[dict[str, Any]]:
    """Convert an extracted payload to the exact V3 ten-field callback contract."""

    timestamp = (created_at or datetime.now().astimezone()).isoformat()
    records: list[dict[str, Any]] = []
    for item in payload.get("measurements") or []:
        metric = str(item.get("metric") or "")
        if metric not in V3_METRICS:
            continue
        records.append(
            {
                "member": str(payload.get("owner") or "本人"),
                "measured_on": str(payload.get("date") or ""),
                "metric": metric,
                "value": float(item["value"]),
                "value_secondary": (
                    float(item["value_secondary"])
                    if item.get("value_secondary") is not None
                    else None
                ),
                "unit": str(item["unit"]),
                "source": "voice",
                "source_text": str(payload.get("text_original") or ""),
                "confidence": float(item.get("confidence", payload.get("confidence", 0.0))),
                "created_at": timestamp,
            }
        )
    return records
