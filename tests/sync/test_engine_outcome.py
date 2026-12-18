from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from trackhealth.crypto import generate_key
from trackhealth.garmin import auth
from trackhealth.garmin.auth import GarminSessionExpired
from trackhealth.store.interface import SyncBatch
from trackhealth.store.sqlite import SqliteStore
from trackhealth.sync import SyncEngine


class RunsOnlyClient:
    def get_activities_by_date(self, *_args: object) -> list[dict[str, object]]:
        return [
            {
                "activityId": 991,
                "activityType": {"typeKey": "running"},
                "distance": 5000.0,
                "duration": 1800,
                "startTimeLocal": "2026-06-29 06:30:00",
            }
        ]

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            raise ConnectionError("HTTP error: 503 Service Unavailable")

        return endpoint


class GarminDownClient:
    def __init__(self, working: frozenset[str] = frozenset()) -> None:
        self._working = working

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            if name in self._working:
                return {"totalSteps": 4200}
            raise ConnectionError("HTTP error: 503 Service Unavailable")

        return endpoint


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SqliteStore:
    monkeypatch.setenv("TH_ENC_KEY", generate_key())
    monkeypatch.setattr(auth, "_last_429_at", None)
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(SyncBatch(snapshots=[], token="stored-token"))
    return store


def test_sync_that_fetched_nothing_reports_an_error(store: SqliteStore) -> None:
    engine = SyncEngine(store, resume=lambda _token: GarminDownClient())

    outcome = engine.trigger_sync()

    assert outcome.state == "error"
    assert outcome.errors
    assert outcome.last_success_at is None
    assert store.latest_snapshot() is None
    status = engine.status()
    assert status["state"] == "error"
    assert status["last_success_at"] is None
    assert "503 Service Unavailable" in str(status["error"])


def test_sync_that_fetched_some_data_stays_a_success_with_its_errors(
    store: SqliteStore,
) -> None:
    engine = SyncEngine(
        store, resume=lambda _token: GarminDownClient(working=frozenset({"get_stats"}))
    )

    outcome = engine.trigger_sync()

    assert outcome.state == "idle"
    assert outcome.errors
    assert outcome.last_success_at is not None
    assert engine.status()["state"] == "idle"
    assert store.latest_snapshot() is not None


def test_backfill_that_fetched_nothing_reports_an_error(store: SqliteStore) -> None:
    engine = SyncEngine(store, resume=lambda _token: GarminDownClient())

    outcome = engine.backfill(days=2)

    assert outcome.state == "error"
    assert outcome.days_written == 0
    assert outcome.errors
    assert outcome.last_success_at is None
    status = engine.status()
    assert status["state"] == "error"
    assert status["last_success_at"] is None
    assert "503 Service Unavailable" in str(status["error"])


def test_backfill_with_an_expired_session_shows_in_status(store: SqliteStore) -> None:
    def resume(_token: str) -> object:
        raise GarminSessionExpired()

    engine = SyncEngine(store, resume=resume)

    outcome = engine.backfill(days=2)

    assert outcome.state == "error"
    assert engine.status()["state"] == "error"
    assert "expired" in str(engine.status()["error"])


def test_backfill_that_stored_data_clears_an_earlier_sync_error(store: SqliteStore) -> None:
    clients = iter([GarminDownClient(), GarminDownClient(working=frozenset({"get_stats"}))])
    engine = SyncEngine(store, resume=lambda _token: next(clients))
    assert engine.trigger_sync().state == "error"

    outcome = engine.backfill(days=1)

    assert outcome.state == "idle"
    status = engine.status()
    assert status["state"] == "idle"
    assert status["last_success_at"] == outcome.last_success_at
    assert "503" in str(status["error"])
    assert not str(status["error"]).startswith("sleep:")


class StrengthOnlyClient:
    def get_activities_by_date(self, *_args: object) -> list[dict[str, object]]:
        return [
            {
                "activityId": 77,
                "activityName": "Push",
                "activityType": {"typeKey": "strength_training"},
                "duration": 3600,
                "startTimeLocal": "2026-06-29 18:00:00",
            }
        ]

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            raise ConnectionError("HTTP error: 503 Service Unavailable")

        return endpoint


def test_backfill_that_stored_only_a_workout_is_a_partial_success(store: SqliteStore) -> None:
    engine = SyncEngine(store, resume=lambda _token: StrengthOnlyClient())

    outcome = engine.backfill(days=1)

    assert outcome.state == "idle"
    assert outcome.errors
    assert outcome.last_success_at is not None
    workouts = store.workouts(date(2026, 6, 29), date(2026, 6, 29))
    assert [workout.activity_id for workout in workouts] == ["77"]
    assert workouts[0].activity_type == "strength_training"
    assert workouts[0].duration_s == 3600
    assert store.runs(date(2026, 6, 29), date(2026, 6, 29)) == []


def test_backfill_that_stored_only_runs_is_a_partial_success(store: SqliteStore) -> None:
    engine = SyncEngine(store, resume=lambda _token: RunsOnlyClient())

    outcome = engine.backfill(days=1)

    assert outcome.state == "idle"
    assert outcome.errors
    assert outcome.last_success_at is not None
    assert [run.activity_id for run in store.runs(date(2026, 6, 29), date(2026, 6, 29))] == ["991"]
