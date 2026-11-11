from __future__ import annotations

from pathlib import Path

from extraction import extract
from storage.database import delete_record, init_db, insert_record, query_records


def test_confirmed_measurements_round_trip(tmp_path: Path) -> None:
    database = tmp_path / "records.db"
    payload = extract("妈妈今天血压120/80，心率72")
    ids = insert_record(payload, database)
    assert len(ids) == 2
    rows = query_records(database, member="妈妈")
    assert {row["metric"] for row in rows} == {"blood_pressure", "heart_rate"}
    pressure = next(row for row in rows if row["metric"] == "blood_pressure")
    assert pressure["value"] == 120
    assert pressure["value_secondary"] == 80
    assert delete_record(pressure["id"], database) is True
    assert len(query_records(database)) == 1


def test_empty_or_discarded_payload_is_not_persisted(tmp_path: Path) -> None:
    database = tmp_path / "records.db"
    init_db(database)
    assert insert_record(extract("今天天气不错"), database) == []
    assert query_records(database) == []


def test_query_is_parameterized(tmp_path: Path) -> None:
    database = tmp_path / "records.db"
    insert_record(extract("爸爸血糖5.6"), database)
    assert query_records(database, member="爸爸")
    assert query_records(database, member="爸爸' OR 1=1 --") == []


def test_database_connections_release_the_file(tmp_path: Path) -> None:
    database = tmp_path / "records.db"
    insert_record(extract("爸爸血糖5.6"), database)
    assert query_records(database)
    database.unlink()
    assert not database.exists()
