"""Small parameterized SQLite layer; only callers decide when to persist."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = ROOT / "data" / "health_records.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS health_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    member TEXT NOT NULL,
    measured_on TEXT NOT NULL,
    metric TEXT NOT NULL,
    value REAL NOT NULL,
    value_secondary REAL,
    unit TEXT NOT NULL,
    confidence REAL NOT NULL,
    source_text TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""


def connect(path: Path | str = DEFAULT_DATABASE) -> sqlite3.Connection:
    database = Path(path)
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(path: Path | str = DEFAULT_DATABASE) -> Path:
    database = Path(path)
    with closing(connect(database)) as connection:
        connection.execute(SCHEMA)
        connection.commit()
    return database


def insert_record(payload: dict[str, Any], path: Path | str = DEFAULT_DATABASE) -> list[int]:
    measurements = list(payload.get("measurements") or [])
    if not measurements:
        return []
    member = str(payload.get("owner") or "本人").strip()
    measured_on = str(payload.get("date") or "").strip()
    source_text = str(payload.get("text_original") or "").strip()
    if not member or not measured_on:
        raise ValueError("member and measured date are required")
    created_at = datetime.now(timezone.utc).isoformat()
    database = init_db(path)
    inserted: list[int] = []
    with closing(connect(database)) as connection:
        for item in measurements:
            cursor = connection.execute(
                """
                INSERT INTO health_records (
                    member, measured_on, metric, value, value_secondary,
                    unit, confidence, source_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    member,
                    measured_on,
                    str(item["metric"]),
                    float(item["value"]),
                    float(item["value_secondary"])
                    if item.get("value_secondary") is not None
                    else None,
                    str(item["unit"]),
                    float(item.get("confidence", payload.get("confidence", 0.0))),
                    source_text,
                    created_at,
                ),
            )
            inserted.append(int(cursor.lastrowid))
        connection.commit()
    return inserted


def query_records(
    path: Path | str = DEFAULT_DATABASE, member: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    if limit < 1:
        raise ValueError("limit must be positive")
    database = init_db(path)
    sql = "SELECT * FROM health_records"
    parameters: list[Any] = []
    if member:
        sql += " WHERE member = ?"
        parameters.append(member)
    sql += " ORDER BY id DESC LIMIT ?"
    parameters.append(limit)
    with closing(connect(database)) as connection:
        return [dict(row) for row in connection.execute(sql, parameters).fetchall()]


def delete_record(record_id: int, path: Path | str = DEFAULT_DATABASE) -> bool:
    database = init_db(path)
    with closing(connect(database)) as connection:
        cursor = connection.execute("DELETE FROM health_records WHERE id = ?", (record_id,))
        connection.commit()
    return cursor.rowcount == 1
