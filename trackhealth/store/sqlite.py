"""SQLite-backed Store implementation for one TrackHealth OS Instance."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime, time, timedelta

from trackhealth.crypto import decrypt_token, encrypt_token
from trackhealth.metrics.registry import (
    get_metric,
    metric_numeric_value,
    metric_value_from_json,
    metric_value_to_json,
    resolve_metric_agg,
)
from trackhealth.metrics.running import running_km_by_day
from trackhealth.store.interface import (
    Bucket,
    DailySnapshot,
    LocalWallTime,
    Reading,
    Run,
    SeriesPoint,
    SyncBatch,
    Workout,
    local_wall_end,
)


class SqliteStore:
    def __init__(self, path: str) -> None:
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._ensure_schema()

    def write(self, batch: SyncBatch) -> None:
        with self._lock:
            with self._connection:
                for snapshot in batch.snapshots:
                    for metric, value in snapshot.values.items():
                        spec = get_metric(metric)
                        if not isinstance(value, spec.value_type):
                            raise TypeError(f"{metric} value must be {spec.value_type.__name__}")
                        self._connection.execute(
                            """
                            INSERT INTO snapshots(date, metric, value_json)
                            VALUES (?, ?, ?)
                            ON CONFLICT(date, metric) DO UPDATE
                            SET value_json = excluded.value_json
                            """,
                            (
                                snapshot.on.isoformat(),
                                metric,
                                json.dumps(
                                    metric_value_to_json(value),
                                    separators=(",", ":"),
                                    sort_keys=True,
                                ),
                            ),
                        )
                for reading in batch.readings:
                    get_metric(reading.metric)
                    self._connection.execute(
                        """
                        INSERT INTO readings(metric, at, value, detail_json)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(metric, at) DO UPDATE
                        SET value = excluded.value,
                            detail_json = excluded.detail_json
                        """,
                        (
                            reading.metric,
                            reading.at.isoformat(),
                            reading.value,
                            json.dumps(reading.detail, separators=(",", ":"), sort_keys=True)
                            if reading.detail is not None
                            else None,
                        ),
                    )
                if batch.runs_between is not None:
                    first, last = batch.runs_between
                    self._connection.execute(
                        "DELETE FROM runs WHERE started_at >= ? AND started_at < ?",
                        (
                            datetime.combine(first, time.min).isoformat(),
                            datetime.combine(last + timedelta(days=1), time.min).isoformat(),
                        ),
                    )
                for run in batch.runs:
                    self._connection.execute(
                        """
                        INSERT INTO runs(
                            activity_id,
                            started_at,
                            distance_km,
                            duration_s,
                            avg_pace_min_per_km,
                            avg_hr,
                            max_hr,
                            activity_type,
                            elevation_gain_m,
                            avg_cadence
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(activity_id) DO UPDATE SET
                            started_at = excluded.started_at,
                            distance_km = excluded.distance_km,
                            duration_s = excluded.duration_s,
                            avg_pace_min_per_km = excluded.avg_pace_min_per_km,
                            avg_hr = excluded.avg_hr,
                            max_hr = excluded.max_hr,
                            activity_type = excluded.activity_type,
                            elevation_gain_m = excluded.elevation_gain_m,
                            avg_cadence = excluded.avg_cadence
                        """,
                        (
                            run.activity_id,
                            run.started_at.isoformat(timespec="seconds"),
                            run.distance_km,
                            run.duration_s,
                            run.avg_pace_min_per_km,
                            run.avg_hr,
                            run.max_hr,
                            run.activity_type,
                            run.elevation_gain_m,
                            run.avg_cadence,
                        ),
                    )
                if batch.workouts_between is not None:
                    first, last = batch.workouts_between
                    self._connection.execute(
                        "DELETE FROM workouts WHERE started_at >= ? AND started_at < ?",
                        (
                            datetime.combine(first, time.min).isoformat(),
                            datetime.combine(last + timedelta(days=1), time.min).isoformat(),
                        ),
                    )
                for workout in batch.workouts:
                    self._connection.execute(
                        """
                        INSERT INTO workouts(
                            activity_id,
                            activity_type,
                            name,
                            started_at,
                            duration_s,
                            distance_km,
                            calories,
                            avg_hr,
                            max_hr
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(activity_id) DO UPDATE SET
                            activity_type = excluded.activity_type,
                            name = excluded.name,
                            started_at = excluded.started_at,
                            duration_s = excluded.duration_s,
                            distance_km = excluded.distance_km,
                            calories = excluded.calories,
                            avg_hr = excluded.avg_hr,
                            max_hr = excluded.max_hr
                        """,
                        (
                            workout.activity_id,
                            workout.activity_type,
                            workout.name,
                            workout.started_at.isoformat(timespec="seconds"),
                            workout.duration_s,
                            workout.distance_km,
                            workout.calories,
                            workout.avg_hr,
                            workout.max_hr,
                        ),
                    )
                for day in batch.final_days:
                    self._connection.execute(
                        "INSERT OR IGNORE INTO final_days(date) VALUES (?)",
                        (day.isoformat(),),
                    )
                if batch.token is not None:
                    self._connection.execute(
                        """
                        INSERT INTO token(id, ciphertext)
                        VALUES (1, ?)
                        ON CONFLICT(id) DO UPDATE
                        SET ciphertext = excluded.ciphertext
                        """,
                        (encrypt_token(batch.token),),
                    )

    def latest_snapshot(self) -> DailySnapshot | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT date FROM snapshots ORDER BY date DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return None

            snapshot_date = date.fromisoformat(row["date"])
            rows = self._connection.execute(
                "SELECT metric, value_json FROM snapshots WHERE date = ? ORDER BY metric",
                (snapshot_date.isoformat(),),
            ).fetchall()
            values = {
                item["metric"]: metric_value_from_json(
                    item["metric"], json.loads(item["value_json"])
                )
                for item in rows
            }
            return DailySnapshot(on=snapshot_date, values=values)

    def series(
        self,
        metric: str,
        start: date,
        end: date,
        *,
        bucket: Bucket = Bucket.DAY,
        agg: str | None = None,
    ) -> list[SeriesPoint]:
        with self._lock:
            active_agg = resolve_metric_agg(metric, agg)
            if get_metric(metric).trend_source == "runs":
                return self._run_distance_series(start, end, bucket)
            rows = self._connection.execute(
                """
                SELECT date, value_json
                FROM snapshots
                WHERE metric = ? AND date >= ? AND date <= ?
                ORDER BY date ASC
                """,
                (metric, start.isoformat(), end.isoformat()),
            ).fetchall()

            grouped: dict[date, list[float]] = {}
            for row in rows:
                on = date.fromisoformat(row["date"])
                value = metric_value_from_json(metric, json.loads(row["value_json"]))
                numeric_value = metric_numeric_value(metric, value)
                if numeric_value is None:
                    continue
                grouped.setdefault(bucket.start_of(on), []).append(numeric_value)

            return [
                SeriesPoint(at=at, value=sum(values) if active_agg == "sum" else values[-1])
                for at, values in sorted(grouped.items())
            ]

    def _run_distance_series(self, start: date, end: date, bucket: Bucket) -> list[SeriesPoint]:
        first, last = start - timedelta(days=6), end + timedelta(days=6)
        running_rows = self._connection.execute(
            """
            SELECT date, value_json FROM snapshots
            WHERE metric = 'running' AND date >= ? AND date <= ?
            """,
            (first.isoformat(), last.isoformat()),
        ).fetchall()
        run_rows = self._connection.execute(
            "SELECT started_at, distance_km FROM runs WHERE started_at >= ? AND started_at < ?",
            (
                datetime.combine(first, time.min).isoformat(),
                datetime.combine(last + timedelta(days=1), time.min).isoformat(),
            ),
        ).fetchall()

        km_by_day = running_km_by_day(
            (
                (
                    date.fromisoformat(row["date"]),
                    metric_value_from_json("running", json.loads(row["value_json"])),
                )
                for row in running_rows
            ),
            (
                (datetime.fromisoformat(row["started_at"]).date(), row["distance_km"])
                for row in run_rows
            ),
        )
        km_by_bucket: dict[date, float] = {}
        for on, km in km_by_day.items():
            if start <= on <= end:
                at = bucket.start_of(on)
                km_by_bucket[at] = km_by_bucket.get(at, 0.0) + km
        return [SeriesPoint(at=at, value=round(km, 3)) for at, km in sorted(km_by_bucket.items())]

    def readings(self, metric: str, on: date) -> list[Reading]:
        with self._lock:
            get_metric(metric)
            start = datetime.combine(on, time.min)
            end = start + timedelta(days=1)
            # Assumes Reading.at and `on` share one timezone convention; pin this
            # when the Sync slice lands.
            rows = self._connection.execute(
                """
                SELECT metric, at, value, detail_json
                FROM readings
                WHERE metric = ? AND at >= ? AND at < ?
                ORDER BY at ASC
                """,
                (metric, start.isoformat(), end.isoformat()),
            ).fetchall()

            return [
                Reading(
                    metric=row["metric"],
                    at=datetime.fromisoformat(row["at"]),
                    value=float(row["value"]),
                    detail=json.loads(row["detail_json"])
                    if row["detail_json"] is not None
                    else None,
                )
                for row in rows
            ]

    def runs(self, start: date, end: date) -> list[Run]:
        start_at = f"{start.isoformat()}T00:00:00"
        end_at = f"{(end + timedelta(days=1)).isoformat()}T00:00:00"
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT
                    activity_id,
                    started_at,
                    distance_km,
                    duration_s,
                    avg_pace_min_per_km,
                    avg_hr,
                    max_hr,
                    activity_type,
                    elevation_gain_m,
                    avg_cadence
                FROM runs
                WHERE started_at >= ? AND started_at < ?
                ORDER BY started_at DESC, activity_id DESC
                """,
                (start_at, end_at),
            ).fetchall()
        return [_run_from_row(row) for row in rows]

    def workouts(self, start: date, end: date) -> list[Workout]:
        start_at = f"{start.isoformat()}T00:00:00"
        end_at = f"{(end + timedelta(days=1)).isoformat()}T00:00:00"
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT
                    activity_id,
                    activity_type,
                    name,
                    started_at,
                    duration_s,
                    distance_km,
                    calories,
                    avg_hr,
                    max_hr
                FROM workouts
                WHERE started_at >= ? AND started_at < ?
                ORDER BY started_at DESC, activity_id DESC
                """,
                (start_at, end_at),
            ).fetchall()
        return [_workout_from_row(row) for row in rows]

    def latest_day(self, metric: str) -> date | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT MAX(date) AS latest FROM snapshots WHERE metric = ?", (metric,)
            ).fetchone()
        return date.fromisoformat(row["latest"]) if row["latest"] else None

    def final_days(self, start: date, end: date) -> set[date]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT date FROM final_days WHERE date >= ? AND date <= ?",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
        return {date.fromisoformat(row["date"]) for row in rows}

    def load_token(self) -> str | None:
        with self._lock:
            row = self._connection.execute("SELECT ciphertext FROM token WHERE id = 1").fetchone()
            if row is None:
                return None
            return decrypt_token(row["ciphertext"])

    def clear_token(self) -> None:
        with self._lock:
            with self._connection:
                self._connection.execute("DELETE FROM token WHERE id = 1")

    def _ensure_schema(self) -> None:
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS snapshots (
                date TEXT NOT NULL,
                metric TEXT NOT NULL,
                value_json TEXT NOT NULL,
                PRIMARY KEY (date, metric)
            )
            """
        )
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS readings (
                metric TEXT NOT NULL,
                at TEXT NOT NULL,
                value REAL NOT NULL,
                detail_json TEXT,
                PRIMARY KEY (metric, at)
            )
            """
        )
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS token (
                id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
                ciphertext BLOB NOT NULL
            )
            """
        )
        self._connection.execute(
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
            """
        )
        self._connection.execute("CREATE INDEX IF NOT EXISTS runs_started_at ON runs(started_at)")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS workouts (
                activity_id TEXT NOT NULL PRIMARY KEY,
                activity_type TEXT NOT NULL,
                name TEXT,
                started_at TEXT NOT NULL,
                duration_s INTEGER,
                distance_km REAL,
                calories INTEGER,
                avg_hr INTEGER,
                max_hr INTEGER
            )
            """
        )
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS workouts_started_at ON workouts(started_at)"
        )
        self._connection.execute(
            "CREATE TABLE IF NOT EXISTS final_days (date TEXT NOT NULL PRIMARY KEY)"
        )


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    return float(value)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    return int(value)


def _workout_from_row(row: sqlite3.Row) -> Workout:
    started_at = datetime.fromisoformat(row["started_at"])
    duration_s = _optional_int(row["duration_s"])
    return Workout(
        activity_id=str(row["activity_id"]),
        activity_type=str(row["activity_type"]),
        name=str(row["name"]) if row["name"] is not None else None,
        started_at=LocalWallTime(started_at),
        duration_s=duration_s,
        ended_at=local_wall_end(started_at, duration_s),
        distance_km=_optional_float(row["distance_km"]),
        calories=_optional_int(row["calories"]),
        avg_hr=_optional_int(row["avg_hr"]),
        max_hr=_optional_int(row["max_hr"]),
    )


def _run_from_row(row: sqlite3.Row) -> Run:
    return Run(
        activity_id=str(row["activity_id"]),
        started_at=LocalWallTime(datetime.fromisoformat(row["started_at"])),
        distance_km=float(row["distance_km"]),
        duration_s=int(row["duration_s"]),
        avg_pace_min_per_km=_optional_float(row["avg_pace_min_per_km"]),
        avg_hr=_optional_int(row["avg_hr"]),
        max_hr=_optional_int(row["max_hr"]),
        activity_type=str(row["activity_type"]),
        elevation_gain_m=_optional_float(row["elevation_gain_m"]),
        avg_cadence=_optional_int(row["avg_cadence"]),
    )
