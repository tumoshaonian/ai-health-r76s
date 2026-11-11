"""V3 voice storage callback using SQLite WAL and per-call connections."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = ROOT / "data" / "healthbox.db"
METRICS = {"blood_pressure", "blood_glucose"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS health_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    member TEXT NOT NULL,
    measured_on TEXT NOT NULL,
    metric TEXT NOT NULL CHECK(metric IN ('blood_pressure', 'blood_glucose')),
    value REAL NOT NULL,
    value_secondary REAL,
    unit TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'voice' CHECK(source = 'voice'),
    source_text TEXT,
    confidence REAL CHECK(confidence >= 0.0 AND confidence <= 1.0),
    created_at TEXT NOT NULL
)
"""


def connect(path: Path | str = DEFAULT_DATABASE) -> sqlite3.Connection:
    database = Path(path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


class Storage:
    def __init__(self, path: Path | str = DEFAULT_DATABASE) -> None:
        self.path = Path(path)
        with closing(connect(self.path)) as connection:
            connection.execute(SCHEMA)
            connection.commit()

    @staticmethod
    def _validate(data: dict[str, Any]) -> None:
        expected = {
            "member",
            "measured_on",
            "metric",
            "value",
            "value_secondary",
            "unit",
            "source",
            "source_text",
            "confidence",
            "created_at",
        }
        if set(data) != expected:
            raise ValueError(f"V3 record must contain exactly ten fields: {sorted(expected)}")
        if data["metric"] not in METRICS or data["source"] != "voice":
            raise ValueError("unsupported metric or source")
        if data["metric"] == "blood_pressure" and data["value_secondary"] is None:
            raise ValueError("blood pressure requires value_secondary")
        if data["metric"] == "blood_glucose" and data["value_secondary"] is not None:
            raise ValueError("blood glucose must not have value_secondary")

    def save(self, data: dict[str, Any]) -> bool:
        self._validate(data)
        with closing(connect(self.path)) as connection:
            connection.execute(SCHEMA)
            connection.execute(
                """
                INSERT INTO health_records (
                    member, measured_on, metric, value, value_secondary, unit,
                    source, source_text, confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["member"],
                    data["measured_on"],
                    data["metric"],
                    float(data["value"]),
                    float(data["value_secondary"])
                    if data["value_secondary"] is not None
                    else None,
                    data["unit"],
                    data["source"],
                    data["source_text"],
                    float(data["confidence"]),
                    data["created_at"],
                ),
            )
            connection.commit()
        return True

    def list_records(self, limit: int = 100) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            connection.execute(SCHEMA)
            return [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM health_records ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            ]
