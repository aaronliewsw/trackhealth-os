import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest

from trackhealth.crypto import MissingEncryptionKey, generate_key, load_key_from_env
from trackhealth.metrics.registry import (
    HrvValue,
    RunningValue,
    SleepValue,
    StepsValue,
    get_metric,
    metric_numeric_value,
    resolve_metric_agg,
)
from trackhealth.metrics.running import running_km_by_day
from trackhealth.store.interface import (
    Bucket,
    DailySnapshot,
    Reading,
    Run,
    SeriesPoint,
    Store,
    SyncBatch,
    Workout,
)
from trackhealth.store.sqlite import SqliteStore


class FakeStore:
    def __init__(self) -> None:
        self.snapshots: dict[date, DailySnapshot] = {}
        self.metric_readings: list[Reading] = []
        self.stored_runs: dict[str, Run] = {}
        self.stored_workouts: dict[str, Workout] = {}
        self.token: str | None = None

    def write(self, batch: SyncBatch) -> None:
        for snapshot in batch.snapshots:
            for metric, value in snapshot.values.items():
                spec = get_metric(metric)
                if not isinstance(value, spec.value_type):
                    raise TypeError(f"{metric} value must be {spec.value_type.__name__}")
        for reading in batch.readings:
            get_metric(reading.metric)
        if batch.token is not None:
            load_key_from_env()

        snapshots = dict(self.snapshots)
        metric_readings = list(self.metric_readings)
        stored_runs = dict(self.stored_runs)
        stored_workouts = dict(self.stored_workouts)
        token = self.token
        for snapshot in batch.snapshots:
            snapshots[snapshot.on] = snapshot
        reading_positions = {
            (reading.metric, reading.at): index for index, reading in enumerate(metric_readings)
        }
        for reading in batch.readings:
            key = (reading.metric, reading.at)
            if key in reading_positions:
                metric_readings[reading_positions[key]] = reading
            else:
                reading_positions[key] = len(metric_readings)
                metric_readings.append(reading)
        if batch.runs_between is not None:
            first, last = batch.runs_between
            stored_runs = {
                key: run
                for key, run in stored_runs.items()
                if not first <= run.started_at.date() <= last
            }
        for run in batch.runs:
            stored_runs[run.activity_id] = run
        if batch.workouts_between is not None:
            first, last = batch.workouts_between
            stored_workouts = {
                key: workout
                for key, workout in stored_workouts.items()
                if not first <= workout.started_at.date() <= last
            }
        for workout in batch.workouts:
            stored_workouts[workout.activity_id] = workout
        if batch.token is not None:
            token = batch.token
        self.snapshots = snapshots
        self.metric_readings = metric_readings
        self.stored_runs = stored_runs
        self.stored_workouts = stored_workouts
        self.token = token

    def latest_snapshot(self) -> DailySnapshot | None:
        if not self.snapshots:
            return None
        return self.snapshots[max(self.snapshots)]

    def series(
        self,
        metric: str,
        start: date,
        end: date,
        *,
        bucket: Bucket = Bucket.DAY,
        agg: str | None = None,
    ) -> list[SeriesPoint]:
        active_agg = resolve_metric_agg(metric, agg)
        if get_metric(metric).trend_source == "runs":
            return self._run_distance_series(start, end, bucket)
        grouped: dict[date, list[float]] = {}
        for on, snapshot in sorted(self.snapshots.items()):
            if start <= on <= end and metric in snapshot.values:
                value = metric_numeric_value(metric, snapshot.values[metric])
                if value is None:
                    continue
                if bucket is Bucket.WEEK:
                    at = on - timedelta(days=on.weekday())
                elif bucket is Bucket.MONTH:
                    at = date(on.year, on.month, 1)
                else:
                    at = on
                grouped.setdefault(at, []).append(value)
        return [
            SeriesPoint(at=at, value=sum(values) if active_agg == "sum" else values[-1])
            for at, values in sorted(grouped.items())
        ]

    def _run_distance_series(self, start: date, end: date, bucket: Bucket) -> list[SeriesPoint]:
        km_by_day = running_km_by_day(
            (
                (on, snapshot.values["running"])
                for on, snapshot in self.snapshots.items()
                if isinstance(snapshot.values.get("running"), RunningValue)
            ),
            ((run.started_at.date(), run.distance_km) for run in self.stored_runs.values()),
        )
        km_by_bucket: dict[date, float] = {}
        for on, km in km_by_day.items():
            if start <= on <= end:
                at = bucket.start_of(on)
                km_by_bucket[at] = km_by_bucket.get(at, 0.0) + km
        return [SeriesPoint(at=at, value=round(km, 3)) for at, km in sorted(km_by_bucket.items())]

    def readings(self, metric: str, on: date) -> list[Reading]:
        return [
            reading
            for reading in self.metric_readings
            if reading.metric == metric and reading.at.date() == on
        ]

    def runs(self, start: date, end: date) -> list[Run]:
        start_at = datetime.fromisoformat(f"{start.isoformat()}T00:00:00")
        end_at = datetime.fromisoformat(f"{(end + timedelta(days=1)).isoformat()}T00:00:00")
        selected = [run for run in self.stored_runs.values() if start_at <= run.started_at < end_at]
        return sorted(selected, key=lambda run: (run.started_at, run.activity_id), reverse=True)

    def workouts(self, start: date, end: date) -> list[Workout]:
        start_at = datetime.fromisoformat(f"{start.isoformat()}T00:00:00")
        end_at = datetime.fromisoformat(f"{(end + timedelta(days=1)).isoformat()}T00:00:00")
        selected = [
            workout
            for workout in self.stored_workouts.values()
            if start_at <= workout.started_at < end_at
        ]
        return sorted(
            selected, key=lambda workout: (workout.started_at, workout.activity_id), reverse=True
        )

    def load_token(self) -> str | None:
        return self.token

    def clear_token(self) -> None:
        self.token = None


@pytest.fixture(params=[FakeStore, lambda: SqliteStore(":memory:")])
def store(request: pytest.FixtureRequest) -> Store:
    factory: Callable[[], Store] = request.param
    return factory()


def test_store_round_trips_latest_daily_snapshot_with_typed_metric_values(store: Store) -> None:
    older = DailySnapshot(
        on=date(2026, 6, 29),
        values={"steps": StepsValue(total=7_500)},
    )
    latest = DailySnapshot(
        on=date(2026, 6, 30),
        values={
            "sleep": SleepValue(
                score=84,
                score_label="Good",
                hours=7.4,
                duration_str="7h 24m",
                hrv_overnight=58,
                start_local="2026-06-29T23:08:00",
                end_local="2026-06-30T06:32:00",
                in_bed_before_midnight=True,
            ),
            "steps": StepsValue(total=9_250),
        },
    )

    store.write(SyncBatch(snapshots=[older, latest]))

    assert store.latest_snapshot() == latest


def test_store_series_uses_metric_default_aggregation_when_bucketed(store: Store) -> None:
    start = date(2026, 6, 1)
    snapshots = [
        DailySnapshot(
            on=start + timedelta(days=offset),
            values={
                "steps": StepsValue(total=steps),
                "running": RunningValue(
                    km=km,
                    runs=1,
                    week_start="2026-06-01",
                    week_end="2026-06-07",
                ),
                "hrv": HrvValue(
                    last_night_avg=hrv,
                    weekly_avg=52,
                    status="balanced",
                    baseline_low=42,
                    baseline_high=68,
                    feedback="Within baseline",
                ),
            },
        )
        for offset, steps, km, hrv in [
            (0, 1_000, 1.25, 51),
            (1, 2_000, 2.50, 54),
            (2, 3_000, 3.75, 53),
        ]
    ]

    runs = [
        Run(
            activity_id=f"run-{offset}",
            started_at=datetime.combine(start + timedelta(days=offset), time(7, 0)),
            distance_km=1.25,
            duration_s=600,
            avg_pace_min_per_km=8.0,
            avg_hr=140,
            max_hr=160,
            activity_type="running",
        )
        for offset in range(3)
    ]

    store.write(SyncBatch(snapshots=snapshots, runs=runs))

    assert store.series("steps", start, start + timedelta(days=6), bucket=Bucket.WEEK) == [
        SeriesPoint(at=start, value=6_000.0)
    ]
    assert store.series("running", start, start + timedelta(days=6), bucket=Bucket.WEEK) == [
        SeriesPoint(at=start, value=3.75)
    ]
    assert store.series("hrv", start, start + timedelta(days=6), bucket=Bucket.WEEK) == [
        SeriesPoint(at=start, value=53.0)
    ]


def test_store_series_downsamples_long_ranges_by_requested_bucket(store: Store) -> None:
    start = date(2025, 7, 1)
    snapshots = [
        DailySnapshot(on=start + timedelta(days=offset), values={"steps": StepsValue(total=1)})
        for offset in range(365)
    ]

    store.write(SyncBatch(snapshots=snapshots))

    points = store.series("steps", start, date(2026, 6, 30), bucket=Bucket.MONTH)

    assert len(points) == 12
    assert points[0] == SeriesPoint(at=date(2025, 7, 1), value=31.0)
    assert points[-1] == SeriesPoint(at=date(2026, 6, 1), value=30.0)


def test_store_round_trips_metric_readings_for_one_date(store: Store) -> None:
    on = date(2026, 6, 30)
    expected = [
        Reading(
            metric="hrv",
            at=datetime(2026, 6, 30, 1, 5),
            value=48.0,
            detail={"window": "overnight"},
        ),
        Reading(
            metric="hrv",
            at=datetime(2026, 6, 30, 1, 10),
            value=52.0,
            detail={"window": "overnight"},
        ),
    ]

    store.write(
        SyncBatch(
            snapshots=[],
            readings=[
                *expected,
                Reading(metric="hrv", at=datetime(2026, 6, 29, 23, 55), value=47.0),
                Reading(metric="stress", at=datetime(2026, 6, 30, 9, 0), value=22.0),
            ],
        )
    )

    assert store.readings("hrv", on) == expected


def test_sqlite_store_supports_background_thread_write_and_main_thread_read() -> None:
    store = SqliteStore(":memory:")
    snapshot = DailySnapshot(
        on=date(2026, 6, 30),
        values={"steps": StepsValue(total=12_345)},
    )

    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(store.write, SyncBatch(snapshots=[snapshot])).result()

    assert store.latest_snapshot() == snapshot


def test_store_round_trips_runs_newest_first_inside_the_date_window(store: Store) -> None:
    base = Run(
        activity_id="run-a",
        started_at=datetime(2026, 6, 29, 6, 30),
        distance_km=10.0,
        duration_s=3120,
        avg_pace_min_per_km=5.2,
        avg_hr=148,
        max_hr=172,
        activity_type="running",
        elevation_gain_m=42.5,
        avg_cadence=174,
    )
    later_b = replace(base, activity_id="run-b", started_at=datetime(2026, 6, 30, 6, 10))
    later_c = replace(base, activity_id="run-c", started_at=datetime(2026, 6, 30, 6, 10))
    end_of_window = replace(base, activity_id="run-e", started_at=datetime(2026, 6, 30, 23, 59, 59))
    day_before = replace(base, activity_id="run-z", started_at=datetime(2026, 6, 28, 21, 0))
    next_midnight = replace(base, activity_id="run-n", started_at=datetime(2026, 7, 1, 0, 0))

    store.write(
        SyncBatch(
            snapshots=[],
            runs=[base, later_b, later_c, end_of_window, day_before, next_midnight],
        )
    )

    assert store.runs(date(2026, 6, 29), date(2026, 6, 30)) == [
        end_of_window,
        later_c,
        later_b,
        base,
    ]
    assert store.runs(date(2026, 1, 1), date(2026, 1, 2)) == []


def test_store_upserts_runs_by_activity_id(store: Store) -> None:
    kept = Run(
        activity_id="kept",
        started_at=datetime(2026, 6, 29, 6, 0),
        distance_km=5.0,
        duration_s=1800,
        avg_pace_min_per_km=6.0,
        avg_hr=140,
        max_hr=160,
        activity_type="running",
    )
    first = Run(
        activity_id="same",
        started_at=datetime(2026, 6, 30, 6, 10),
        distance_km=10.0,
        duration_s=3120,
        avg_pace_min_per_km=5.2,
        avg_hr=148,
        max_hr=172,
        activity_type="running",
        elevation_gain_m=42.5,
        avg_cadence=174,
    )
    updated = Run(
        activity_id="same",
        started_at=datetime(2026, 6, 30, 7, 15),
        distance_km=12.5,
        duration_s=4000,
        avg_pace_min_per_km=5.33,
        avg_hr=155,
        max_hr=180,
        activity_type="trail_running",
        elevation_gain_m=None,
        avg_cadence=None,
    )

    store.write(SyncBatch(snapshots=[], runs=[first, kept]))
    store.write(SyncBatch(snapshots=[], runs=[updated]))

    assert store.runs(date(2026, 6, 29), date(2026, 6, 30)) == [updated, kept]


def test_store_upserts_workouts_by_activity_id(store: Store) -> None:
    kept = Workout(
        activity_id="kept",
        activity_type="yoga",
        name="Yoga",
        started_at=datetime(2026, 6, 29, 7, 0),
        ended_at=datetime(2026, 6, 29, 8, 0),
        duration_s=3600,
    )
    first = Workout(
        activity_id="same",
        activity_type="strength_training",
        name="Push",
        started_at=datetime(2026, 6, 30, 18, 0),
        ended_at=datetime(2026, 6, 30, 19, 0),
        duration_s=3600,
        calories=400,
    )
    updated = Workout(
        activity_id="same",
        activity_type="cardio",
        name="Cardio",
        started_at=datetime(2026, 6, 30, 18, 30),
        ended_at=datetime(2026, 6, 30, 19, 0),
        duration_s=1800,
        distance_km=1.5,
        calories=250,
        avg_hr=120,
        max_hr=150,
    )

    store.write(SyncBatch(snapshots=[], workouts=[first, kept]))
    store.write(SyncBatch(snapshots=[], workouts=[updated]))

    assert store.workouts(date(2026, 6, 29), date(2026, 6, 30)) == [updated, kept]


def test_store_replaces_workouts_inside_the_fetched_window(store: Store) -> None:
    kept = Workout(
        activity_id="older",
        activity_type="yoga",
        name="Yoga",
        started_at=datetime(2026, 6, 20, 7, 0),
        ended_at=datetime(2026, 6, 20, 8, 0),
        duration_s=3600,
    )
    dropped = Workout(
        activity_id="gone",
        activity_type="strength_training",
        name="Push",
        started_at=datetime(2026, 6, 30, 18, 0),
        ended_at=datetime(2026, 6, 30, 19, 0),
        duration_s=3600,
    )
    replacement = Workout(
        activity_id="next",
        activity_type="cardio",
        name=None,
        started_at=datetime(2026, 6, 30, 12, 0),
        ended_at=None,
        duration_s=None,
    )

    store.write(SyncBatch(snapshots=[], workouts=[kept, dropped]))
    store.write(
        SyncBatch(
            snapshots=[],
            workouts=[replacement],
            workouts_between=(date(2026, 6, 29), date(2026, 6, 30)),
        )
    )

    assert store.workouts(date(2026, 6, 1), date(2026, 6, 30)) == [replacement, kept]


def test_sqlite_store_adds_workouts_table_to_an_existing_database(tmp_path) -> None:
    path = tmp_path / "before-workouts.sqlite"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE snapshots (
            date TEXT NOT NULL,
            metric TEXT NOT NULL,
            value_json TEXT NOT NULL,
            PRIMARY KEY (date, metric)
        );
        CREATE TABLE runs (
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
        );
        INSERT INTO runs(
            activity_id, started_at, distance_km, duration_s, avg_pace_min_per_km,
            avg_hr, max_hr, activity_type, elevation_gain_m, avg_cadence
        ) VALUES (
            'legacy-run', '2026-06-29T06:30:00', 10.0, 3120, 5.2,
            148, 172, 'treadmill_running', NULL, NULL
        );
        INSERT INTO snapshots(date, metric, value_json)
        VALUES ('2026-06-29', 'steps', '{"total": 1000}');
        """
    )
    connection.close()

    store = SqliteStore(str(path))
    workout = Workout(
        activity_id="legacy-gym",
        activity_type="strength_training",
        name="Push",
        started_at=datetime(2026, 6, 29, 18, 0),
        ended_at=datetime(2026, 6, 29, 19, 0),
        duration_s=3600,
    )
    store.write(SyncBatch(snapshots=[], workouts=[workout]))

    assert store.workouts(date(2026, 6, 29), date(2026, 6, 29)) == [workout]
    assert [run.activity_id for run in store.runs(date(2026, 6, 29), date(2026, 6, 29))] == [
        "legacy-run"
    ]
    snapshot = store.latest_snapshot()
    assert snapshot is not None
    assert snapshot.values["steps"] == StepsValue(total=1000)


def test_sqlite_store_adds_runs_table_to_an_existing_database(tmp_path) -> None:
    path = tmp_path / "legacy.sqlite"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE snapshots (
            date TEXT NOT NULL,
            metric TEXT NOT NULL,
            value_json TEXT NOT NULL,
            PRIMARY KEY (date, metric)
        );
        CREATE TABLE readings (
            metric TEXT NOT NULL,
            at TEXT NOT NULL,
            value REAL NOT NULL,
            detail_json TEXT,
            PRIMARY KEY (metric, at)
        );
        CREATE TABLE token (
            id INTEGER NOT NULL PRIMARY KEY CHECK (id = 1),
            ciphertext BLOB NOT NULL
        );
        INSERT INTO snapshots(date, metric, value_json)
        VALUES ('2026-06-29', 'steps', '{"total": 1000}');
        """
    )
    connection.close()

    store = SqliteStore(str(path))
    run = Run(
        activity_id="legacy-1",
        started_at=datetime(2026, 6, 29, 6, 30),
        distance_km=10.0,
        duration_s=3120,
        avg_pace_min_per_km=5.2,
        avg_hr=148,
        max_hr=172,
        activity_type="running",
        elevation_gain_m=42.5,
        avg_cadence=174,
    )
    store.write(SyncBatch(snapshots=[], runs=[run]))

    assert store.runs(date(2026, 6, 29), date(2026, 6, 29)) == [run]
    snapshot = store.latest_snapshot()
    assert snapshot is not None
    assert snapshot.on == date(2026, 6, 29)
    assert snapshot.values["steps"] == StepsValue(total=1000)


def test_store_upserts_readings_by_metric_and_timestamp(store: Store) -> None:
    on = date(2026, 6, 30)
    at = datetime(2026, 6, 30, 1, 5)
    first = Reading(metric="hrv", at=at, value=48.0, detail={"window": "first"})
    updated = Reading(metric="hrv", at=at, value=52.0, detail={"window": "updated"})

    store.write(SyncBatch(snapshots=[], readings=[first]))
    store.write(SyncBatch(snapshots=[], readings=[updated]))

    assert store.readings("hrv", on) == [updated]


@pytest.mark.parametrize(
    ("batch", "error"),
    [
        (
            SyncBatch(
                snapshots=[
                    DailySnapshot(
                        on=date(2026, 6, 30),
                        values={"unknown": StepsValue(total=1)},
                    )
                ]
            ),
            ValueError,
        ),
        (
            SyncBatch(
                snapshots=[
                    DailySnapshot(
                        on=date(2026, 6, 30),
                        values={"steps": object()},
                    )
                ]
            ),
            TypeError,
        ),
        (
            SyncBatch(
                snapshots=[],
                readings=[Reading(metric="unknown", at=datetime(2026, 6, 30, 1, 5), value=1.0)],
            ),
            ValueError,
        ),
    ],
)
def test_store_write_rejects_invalid_metric_payloads(
    store: Store, batch: SyncBatch, error: type[Exception]
) -> None:
    with pytest.raises(error):
        store.write(batch)

    assert store.latest_snapshot() is None


def test_store_round_trips_plaintext_token_via_encrypted_store(
    monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    monkeypatch.setenv("TH_ENC_KEY", generate_key())

    store.write(SyncBatch(snapshots=[], token="garmin-oauth-token"))

    assert store.load_token() == "garmin-oauth-token"


def test_store_clear_token_removes_persisted_token(
    monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    monkeypatch.setenv("TH_ENC_KEY", generate_key())

    store.write(SyncBatch(snapshots=[], token="t"))

    assert store.load_token() == "t"

    store.clear_token()

    assert store.load_token() is None


def test_store_write_with_token_requires_encryption_key_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    monkeypatch.delenv("TH_ENC_KEY", raising=False)
    snapshot = DailySnapshot(
        on=date(2026, 6, 30),
        values={"steps": StepsValue(total=12_345)},
    )

    with pytest.raises(MissingEncryptionKey, match="TH_ENC_KEY"):
        store.write(SyncBatch(snapshots=[snapshot], token="garmin-oauth-token"))

    assert store.latest_snapshot() is None
    assert store.load_token() is None
