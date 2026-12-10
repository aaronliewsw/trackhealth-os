from __future__ import annotations

from pathlib import Path

import pytest

from trackhealth.crypto import generate_key
from trackhealth.garmin import auth
from trackhealth.store.interface import SyncBatch
from trackhealth.store.sqlite import SqliteStore
from trackhealth.sync import SyncEngine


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
    assert engine.status()["last_success_at"] is None
