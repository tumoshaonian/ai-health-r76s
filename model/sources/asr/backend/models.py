"""Strict reminder API models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


TIME_REGEX = r"^(?:[01]\d|2[0-3]):[0-5]\d$"
Repeat = Literal["once", "daily", "weekdays"]


class ReminderCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    time: str = Field(pattern=TIME_REGEX)
    member: str = Field(min_length=1, max_length=20)
    message: str = Field(min_length=1, max_length=100)
    repeat: Repeat

    @field_validator("member", "message")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()


class ReminderUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    time: str | None = Field(default=None, pattern=TIME_REGEX)
    member: str | None = Field(default=None, min_length=1, max_length=20)
    message: str | None = Field(default=None, min_length=1, max_length=100)
    repeat: Repeat | None = None

    @field_validator("member", "message")
    @classmethod
    def reject_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("must not be blank")
        return value.strip() if value is not None else None


class Reminder(ReminderCreate):
    id: str = Field(pattern=r"^rem_[0-9a-f]{8}$")
