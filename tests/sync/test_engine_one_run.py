from __future__ import annotations

import threading
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from trackhealth.crypto import generate_key
from trackhealth.garmin import auth
from trackhealth.garmin import pull as pullmod
from trackhealth.store.interface import SeriesPoint, SyncBatch
from trackhealth.store.sqlite import SqliteStore
from trackhealth.sync import SyncEngine

TZ = "Asia/Kuala_Lumpur"
LATE_ON_29 = {"totalSteps": 9000, "averageStressLevel": 20}
FINAL_ON_29 = {"totalSteps": 9250, "averageStressLevel": 24}


class ScriptedClient:
    def __init__(self, stats: dict[str, dict[str, int]], *, pause_after_stats: bool = False):
        self.stats = stats
        self.pause_after_stats = pause_after_stats
        self.paused = threading.Event()
        self.resume = threading.Event()

    def get_stats(self, cdate: str) -> dict[str, int]:
        return self.stats.get(cdate, {})

    def get_fitnessage_data(self, cdate: str) -> None:
        if self.pause_after_stats:
            self.paused.set()
            assert self.resume.wait(timeout=5)
        return None

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> None:
            return None

        return endpoint


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SqliteStore:
    monkeypatch.setenv("TH_ENC_KEY", generate_key())
    monkeypatch.setattr(auth, "_last_429_at", None)
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(SyncBatch(snapshots=[], token="stored-token"))
    return store


def test_sync_during_a_backfill_keeps_the_final_value_for_yesterday(store: SqliteStore) -> None:
    backfill_client = ScriptedClient({"2026-06-29": LATE_ON_29}, pause_after_stats=True)
    sync_client = ScriptedClient({"2026-06-29": FINAL_ON_29})
    clients = iter([backfill_client, sync_client])

    def run_pull(client, store, *, token=None, tz="UTC"):
        now = datetime(2026, 6, 30, 0, 5, tzinfo=ZoneInfo(TZ))
        return pullmod.pull(client, store, token=token, now=now, tz=tz)

    def run_backfill(client, store, *, days=28, tz="UTC"):
        return pullmod.backfill(client, store, days=days, tz=tz, today=date(2026, 6, 29))

    engine = SyncEngine(
        store,
        resume=lambda _token: next(clients),
        run_pull=run_pull,
        run_backfill=run_backfill,
        tz=TZ,
    )

    backfill = threading.Thread(target=engine.backfill, kwargs={"days": 1})
    backfill.start()
    assert backfill_client.paused.wait(timeout=5)
    sync = threading.Thread(target=engine.trigger_sync)
    sync.start()
    sync.join(timeout=0.5)
    backfill_client.resume.set()
    backfill.join(timeout=5)
    sync.join(timeout=5)

    assert store.series("steps", date(2026, 6, 29), date(2026, 6, 29)) == [
        SeriesPoint(at=date(2026, 6, 29), value=9250.0)
    ]
    assert store.series("stress", date(2026, 6, 29), date(2026, 6, 29)) == [
        SeriesPoint(at=date(2026, 6, 29), value=24.0)
    ]


def test_backfill_waits_for_a_running_sync_and_then_honours_its_cooldown(
    store: SqliteStore,
) -> None:
    sync_paused = threading.Event()
    release_sync = threading.Event()
    garmin_calls: list[str] = []

    def resume(_token: str) -> object:
        auth._raise_if_cooling_down()
        return object()

    def run_pull(client, store, *, token=None, tz="UTC"):
        garmin_calls.append("sync")
        sync_paused.set()
        assert release_sync.wait(timeout=5)
        raise auth._record_429()

    def run_backfill(client, store, *, days=28, tz="UTC"):
        garmin_calls.append("backfill")
        return pullmod.BackfillOutcome(days_written=1, errors=())

    engine = SyncEngine(store, resume=resume, run_pull=run_pull, run_backfill=run_backfill)
    results: dict[str, object] = {}

    def call(name, fn):
        try:
            results[name] = fn()
        except Exception as exc:
            results[name] = exc

    sync = threading.Thread(target=call, args=("sync", engine.trigger_sync))
    sync.start()
    assert sync_paused.wait(timeout=5)
    backfill = threading.Thread(target=call, args=("backfill", engine.backfill))
    backfill.start()
    backfill.join(timeout=0.5)
    release_sync.set()
    sync.join(timeout=5)
    backfill.join(timeout=5)

    assert garmin_calls == ["sync"]
    assert isinstance(results["sync"], auth.GarminRateLimitCooldown)
    assert isinstance(results["backfill"], auth.GarminRateLimitCooldown)
