from __future__ import annotations

import re
from dataclasses import dataclass

from health_ocr.ambiguity_detector import ambiguity_warnings
from health_ocr.schemas import IndicatorResult, OCRLine, Provenance
from health_ocr.unit_normalizer import normalize_unit
from health_ocr.validators import IndicatorDefinition, load_indicator_dictionary

NUMBER = re.compile(r"(?<![A-Za-z0-9])([-+]?\d+(?:[.,]\d+)?)")
RANGE = re.compile(r"(\d+(?:[.,]\d+)?)\s*[-~～—至]\s*(\d+(?:[.,]\d+)?)")
UNIT = re.compile(
    r"(mmol\s*/\s*[Ll]|mg\s*/\s*d[Ll]|mm\s*[Hh][Gg]|[μµu]mol\s*/\s*[Ll]|"
    r"[gG]\s*/\s*d?[Ll]|(?:×|x)?10\^?(?:9|12)\s*/\s*[Ll]|[Uu]\s*/\s*[Ll]|[%％])"
)


@dataclass(frozen=True)
class Match:
    definition: IndicatorDefinition
    alias: str


def _indicator_matches(text: str) -> list[Match]:
    definitions, _ = load_indicator_dictionary()
    lowered = text.casefold()
    matches: list[Match] = []
    for definition in definitions.values():
        aliases = sorted(definition.aliases, key=len, reverse=True)
        for alias in aliases:
            if alias.casefold() in lowered:
                matches.append(Match(definition, alias))
                break
    return matches


def _extract_value(text: str, alias: str) -> tuple[str | None, float | None]:
    alias_index = text.casefold().find(alias.casefold())
    search_text = text[alias_index + len(alias) :] if alias_index >= 0 else text
    range_match = RANGE.search(search_text)
    range_span = range_match.span() if range_match else None
    for match in NUMBER.finditer(search_text):
        if range_span and range_span[0] <= match.start() < range_span[1]:
            continue
        raw = match.group(1)
        try:
            return raw, float(raw.replace(",", "."))
        except ValueError:
            return raw, None
    return None, None


def _reference_range(text: str) -> str | None:
    match = RANGE.search(text)
    return match.group(0) if match else None


def extract_indicators(lines: list[OCRLine], provenance: Provenance) -> list[IndicatorResult]:
    extracted: list[IndicatorResult] = []
    seen: dict[str, int] = {}
    for line in lines:
        matches = _indicator_matches(line.text)
        if len(matches) != 1:
            continue
        match = matches[0]
        definition = match.definition
        raw_value, normalized_value = _extract_value(line.text, match.alias)
        raw_unit_match = UNIT.search(line.text)
        raw_unit = raw_unit_match.group(0) if raw_unit_match else None
        normalized_unit, unit_warnings = normalize_unit(raw_unit, definition)
        extraction_confidence = min(line.confidence, 0.98)
        warnings = unit_warnings + ambiguity_warnings(
            raw_value=raw_value,
            normalized_value=normalized_value,
            normalized_unit=normalized_unit,
            ocr_confidence=line.confidence,
            extraction_confidence=extraction_confidence,
            definition=definition,
        )
        previous = seen.get(definition.standard_name)
        if previous is not None:
            warnings.append("duplicate_indicator")
            extracted[previous].warnings = list(
                dict.fromkeys([*extracted[previous].warnings, "duplicate_indicator"])
            )
        else:
            seen[definition.standard_name] = len(extracted)
        extracted.append(
            IndicatorResult(
                standard_name=definition.standard_name,
                display_name=definition.display_name,
                raw_text=line.text,
                raw_value=raw_value,
                normalized_value=normalized_value,
                raw_unit=raw_unit,
                normalized_unit=normalized_unit,
                reference_range_raw=_reference_range(line.text),
                ocr_confidence=line.confidence,
                extraction_confidence=extraction_confidence,
                source_page=line.source_page,
                source_box=line.source_box,
                warnings=list(dict.fromkeys(warnings)),
                requires_confirmation=True,
                confirmed=False,
                provenance=provenance,
            )
        )
    return extracted

