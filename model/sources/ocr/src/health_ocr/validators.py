from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DICTIONARY_PATH = ROOT / "configs" / "health_indicator_dictionary.json"


@dataclass(frozen=True)
class IndicatorDefinition:
    standard_name: str
    display_name: str
    aliases: tuple[str, ...]
    allowed_units: tuple[str, ...]
    unit_variants: dict[str, str]
    plausible_min: float
    plausible_max: float
    plausible_ranges_by_unit: dict[str, tuple[float, float]]
    decimal_places: tuple[int, ...]
    requires_confirmation: bool
    allow_auto_submit: bool

    def plausible_range(self, normalized_unit: str | None) -> tuple[float, float]:
        if normalized_unit is not None and normalized_unit in self.plausible_ranges_by_unit:
            return self.plausible_ranges_by_unit[normalized_unit]
        return self.plausible_min, self.plausible_max


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=1)
def load_indicator_dictionary() -> tuple[dict[str, IndicatorDefinition], str]:
    raw = json.loads(DICTIONARY_PATH.read_text(encoding="utf-8"))
    if raw.get("schema_version") != "1.0.0":
        raise ValueError("unsupported indicator dictionary schema")
    definitions: dict[str, IndicatorDefinition] = {}
    unit_ranges = raw.get("unit_specific_plausible_ranges", {})
    for item in raw.get("indicators", []):
        standard_name = item["standard_name"]
        if standard_name in definitions:
            raise ValueError(f"duplicate indicator definition: {standard_name}")
        aliases = tuple(
            dict.fromkeys(
                [
                    item["display_name_zh"],
                    *item.get("aliases_zh", []),
                    *item.get("aliases_en", []),
                    *item.get("abbreviations", []),
                ]
            )
        )
        minimum, maximum = item["plausible_input_range"]
        allowed_units = tuple(item["allowed_units"])
        ranges_for_indicator = {
            str(unit): (float(bounds[0]), float(bounds[1]))
            for unit, bounds in unit_ranges.get(standard_name, {}).items()
        }
        if ranges_for_indicator and set(ranges_for_indicator) != set(allowed_units):
            raise ValueError(
                f"unit-specific ranges must cover every allowed unit: {standard_name}"
            )
        definitions[standard_name] = IndicatorDefinition(
            standard_name=standard_name,
            display_name=item["display_name_zh"],
            aliases=aliases,
            allowed_units=allowed_units,
            unit_variants={str(k).lower(): str(v) for k, v in item["unit_variants"].items()},
            plausible_min=float(minimum),
            plausible_max=float(maximum),
            plausible_ranges_by_unit=ranges_for_indicator,
            decimal_places=tuple(int(value) for value in item["decimal_places"]),
            requires_confirmation=bool(item["requires_confirmation"]),
            allow_auto_submit=bool(item["allow_auto_submit"]),
        )
    if len(definitions) < 21:
        raise ValueError("first product scope must contain at least 21 indicators")
    if any(item.allow_auto_submit for item in definitions.values()):
        raise ValueError("engineering dictionary must not allow automatic submission")
    return definitions, file_sha256(DICTIONARY_PATH)


def finite_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def validate_confirmed_value(
    definition: IndicatorDefinition, value: float, normalized_unit: str
) -> list[str]:
    errors: list[str] = []
    if not finite_number(value):
        errors.append("non_finite_value")
    if normalized_unit not in definition.allowed_units:
        errors.append("unsupported_unit")
    minimum, maximum = definition.plausible_range(normalized_unit)
    if finite_number(value) and not minimum <= value <= maximum:
        errors.append("outside_plausible_input_range")
    return errors
