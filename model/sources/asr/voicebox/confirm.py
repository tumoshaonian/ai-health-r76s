"""Confirmation keyword matching for the V3 voice flow."""

from __future__ import annotations

from dataclasses import dataclass


CONFIRM_KEYWORDS = {"对", "嗯", "可以", "行", "好的", "是的", "没错"}
DENY_KEYWORDS = {"不对", "错", "错了", "重来", "不是"}
TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class ConfirmResult:
    action: str
    text: str | None


def match(text: str | None) -> ConfirmResult:
    if text is None:
        return ConfirmResult("timeout", None)
    normalized = "".join(text.strip().split()).rstrip("。！？!?，,")
    if normalized in DENY_KEYWORDS:
        return ConfirmResult("deny", normalized)
    if normalized in CONFIRM_KEYWORDS:
        return ConfirmResult("confirm", normalized)
    return ConfirmResult("timeout", normalized or None)
