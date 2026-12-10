from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from trackhealth.metrics.registry import StepsValue
from trackhealth.store.interface import DailySnapshot, SeriesPoint, SyncBatch
from trackhealth.store.sqlite import SqliteStore

SCHEMA_BEFORE_FINAL_DAYS = [
    """
    CREATE TABLE IF NOT EXISTS snapshots (
                date TEXT NOT NULL,
                metric TEXT NOT NULL,
                value_json TEXT NOT NULL,
                PRIMARY KEY (date, metric)
            )
    """,
    """
    CREATE TABLE IF NOT EXISTS readings (
                metric TEXT NOT NULL,
                at TEXT NOT NULL,
                value REAL NOT NULL,
                detail_json TEXT,
                PRIMARY KEY (metric, at)
            )
    """,
    """
    CREATE TABLE IF NOT EXISTS token (
                id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
                ciphertext BLOB NOT NULL
            )
    """,
    """
    CREATE TABLE IF NOT EXISTS runs (
                activity_id TEXT NOT NULL PRIMARY KEY,
                started_at TEXT NOT NULL,
                distance_km REAL NOT NULL,
                duration_s INTEGER NOT NULL,
                avg_pace_min_per_km REAL,
                avg_hr INTEGER,
                max_hr INTEGER,
                activity_type TEXT NOT NULL,
                elevation_gain_m REAL,
                avg_cadence INTEGER
            )
    """,
    """
    CREATE INDEX IF NOT EXISTS runs_started_at ON runs(started_at)
    """,
]


def test_store_opens_a_database_from_before_final_days_and_keeps_its_data(
    tmp_path: Path,
) -> None:
    path = str(tmp_path / "trackhealth.sqlite")
    connection = sqlite3.connect(path)
    for statement in SCHEMA_BEFORE_FINAL_DAYS:
        connection.execute(statement)
    connection.execute(
        "INSERT INTO snapshots(date, metric, value_json) VALUES (?, ?, ?)",
        ("2026-06-29", "steps", json.dumps({"total": 9250})),
    )
    connection.commit()
    connection.close()

    store = SqliteStore(path)

    assert store.series("steps", date(2026, 6, 29), date(2026, 6, 29)) == [
        SeriesPoint(at=date(2026, 6, 29), value=9250.0)
    ]
    assert store.final_days(date(2026, 6, 1), date(2026, 6, 30)) == set()
    store.write(
        SyncBatch(
            snapshots=[DailySnapshot(on=date(2026, 6, 30), values={"steps": StepsValue(100)})],
            final_days=[date(2026, 6, 29)],
        )
    )
    assert store.final_days(date(2026, 6, 1), date(2026, 6, 30)) == {date(2026, 6, 29)}
    reopened = SqliteStore(path)
    assert reopened.final_days(date(2026, 6, 1), date(2026, 6, 30)) == {date(2026, 6, 29)}
    assert reopened.series("steps", date(2026, 6, 29), date(2026, 6, 30)) == [
        SeriesPoint(at=date(2026, 6, 29), value=9250.0),
        SeriesPoint(at=date(2026, 6, 30), value=100.0),
    ]
