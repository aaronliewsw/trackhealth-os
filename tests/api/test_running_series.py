from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trackhealth.api.app import create_app
from trackhealth.config import Settings
from trackhealth.metrics.registry import RunningValue, StepsValue
from trackhealth.store.interface import DailySnapshot, Run, SyncBatch
from trackhealth.store.sqlite import SqliteStore

KL_1100_ON_DEC_10 = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
FIRST_SYNC_DAY = date(2026, 10, 1)
LAST_SYNC_DAY = date(2026, 12, 9)
RUN_WEEKDAYS = {0, 3}
WEEK_WITHOUT_RUNS = date(2026, 11, 23)


def _run_days() -> list[date]:
    days = []
    on = date(2026, 9, 28)
    while on <= LAST_SYNC_DAY:
        week_start = on - timedelta(days=on.weekday())
        if on.weekday() in RUN_WEEKDAYS and week_start != WEEK_WITHOUT_RUNS:
            days.append(on)
        on += timedelta(days=1)
    return days


def _five_km_run(on: date) -> Run:
    return Run(
        activity_id=on.isoformat(),
        started_at=datetime.combine(on, datetime.min.time()).replace(hour=7),
        distance_km=5.0,
        duration_s=1800,
        avg_pace_min_per_km=6.0,
        avg_hr=150,
        max_hr=170,
        activity_type="running",
    )


def _week_to_date_snapshot(on: date, run_days: list[date]) -> DailySnapshot:
    week_start = on - timedelta(days=on.weekday())
    runs = [day for day in run_days if week_start <= day <= on]
    return DailySnapshot(
        on=on,
        values={
            "running": RunningValue(
                km=5.0 * len(runs),
                runs=len(runs),
                week_start=week_start.isoformat(),
                week_end=on.isoformat(),
            )
        },
    )


@pytest.fixture
def client(tmp_path: Path, freeze_api_clock: Callable[[datetime], None]) -> TestClient:
    freeze_api_clock(KL_1100_ON_DEC_10)
    run_days = _run_days()
    sync_days = [
        FIRST_SYNC_DAY + timedelta(days=offset)
        for offset in range((LAST_SYNC_DAY - FIRST_SYNC_DAY).days + 1)
    ]
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(
        SyncBatch(
            snapshots=[_week_to_date_snapshot(on, run_days) for on in sync_days],
            runs=[_five_km_run(on) for on in run_days],
        )
    )
    app = create_app(
        settings=Settings(
            data_dir=tmp_path, tz="Asia/Kuala_Lumpur", web_dist=tmp_path / "missing-web"
        ),
        store=store,
        enable_scheduler=False,
    )
    return TestClient(app)


def _bars(client: TestClient, range_key: str) -> list[tuple[str, float]]:
    response = client.get(f"/api/metrics/running/series?range={range_key}")
    assert response.status_code == 200
    return [(point["at"], point["value"]) for point in response.json()["points"]]


def _runs_km(client: TestClient, range_key: str) -> float:
    response = client.get(f"/api/runs?range={range_key}")
    assert response.status_code == 200
    return sum(run["distance_km"] for run in response.json()["runs"])


def test_running_month_bars_are_the_distance_run_in_each_month(client: TestClient) -> None:
    with client:
        bars = _bars(client, "1y")

    assert bars == [
        ("2026-09-01", 5.0),
        ("2026-10-01", 45.0),
        ("2026-11-01", 35.0),
        ("2026-12-01", 10.0),
    ]


def test_running_week_bars_are_the_distance_run_in_each_week(client: TestClient) -> None:
    with client:
        bars = _bars(client, "4w")

    assert bars == [
        ("2026-11-16", 10.0),
        ("2026-11-23", 0.0),
        ("2026-11-30", 10.0),
        ("2026-12-07", 5.0),
    ]


def test_running_day_bars_are_the_distance_run_on_each_day(client: TestClient) -> None:
    with client:
        bars = _bars(client, "7d")

    assert bars == [
        ("2026-12-03", 5.0),
        ("2026-12-04", 0.0),
        ("2026-12-05", 0.0),
        ("2026-12-06", 0.0),
        ("2026-12-07", 5.0),
        ("2026-12-08", 0.0),
        ("2026-12-09", 0.0),
    ]


@pytest.mark.parametrize("range_key", ["1d", "7d", "4w", "1y"])
def test_running_bars_add_up_to_the_runs_in_the_same_range(
    client: TestClient, range_key: str
) -> None:
    with client:
        bars = _bars(client, range_key)
        runs_km = _runs_km(client, range_key)

    assert sum(value for _, value in bars) == runs_km


def test_running_bars_never_claim_zero_for_days_whose_runs_were_not_fetched(
    tmp_path: Path, freeze_api_clock: Callable[[datetime], None]
) -> None:
    freeze_api_clock(KL_1100_ON_DEC_10)
    history_days = [
        date(2026, 1, 1) + timedelta(days=offset)
        for offset in range((LAST_SYNC_DAY - date(2026, 1, 1)).days + 1)
    ]
    backfilled_run_days = [
        on for on in _run_days() if on >= date(2026, 11, 12) and on < date(2026, 11, 23)
    ]
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(
        SyncBatch(
            snapshots=[
                DailySnapshot(on=on, values={"steps": StepsValue(total=1000)})
                for on in history_days
            ],
            runs=[_five_km_run(on) for on in backfilled_run_days],
        )
    )
    store.write(SyncBatch(snapshots=[_week_to_date_snapshot(LAST_SYNC_DAY, [])]))
    app = create_app(
        settings=Settings(
            data_dir=tmp_path, tz="Asia/Kuala_Lumpur", web_dist=tmp_path / "missing-web"
        ),
        store=store,
        enable_scheduler=False,
    )

    with TestClient(app) as client:
        year = _bars(client, "1y")
        weeks = _bars(client, "4w")

    assert year == [("2026-11-01", 15.0), ("2026-12-01", 0.0)]
    assert weeks == [("2026-11-16", 10.0), ("2026-12-07", 0.0)]


def _client_for(
    tmp_path: Path, snapshots: list[DailySnapshot], runs: list[Run]
) -> TestClient:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(SyncBatch(snapshots=snapshots, runs=runs))
    app = create_app(
        settings=Settings(
            data_dir=tmp_path, tz="Asia/Kuala_Lumpur", web_dist=tmp_path / "missing-web"
        ),
        store=store,
        enable_scheduler=False,
    )
    return TestClient(app)


def _daily_week_to_date_snapshots(first: date, run_days: list[date]) -> list[DailySnapshot]:
    return [
        _week_to_date_snapshot(first + timedelta(days=offset), run_days)
        for offset in range((LAST_SYNC_DAY - first).days + 1)
    ]


def test_running_bars_use_synced_week_totals_where_runs_were_not_stored(
    tmp_path: Path, freeze_api_clock: Callable[[datetime], None]
) -> None:
    freeze_api_clock(KL_1100_ON_DEC_10)
    run_days = _run_days()
    stored_runs = [_five_km_run(on) for on in run_days if on >= date(2026, 12, 1)]
    snapshots = _daily_week_to_date_snapshots(date(2026, 9, 28), run_days)

    with _client_for(tmp_path, snapshots, stored_runs) as client:
        year = _bars(client, "1y")
        week = _bars(client, "7d")

    assert year == [
        ("2026-09-01", 5.0),
        ("2026-10-01", 45.0),
        ("2026-11-01", 35.0),
        ("2026-12-01", 10.0),
    ]
    assert week == [
        ("2026-12-03", 5.0),
        ("2026-12-04", 0.0),
        ("2026-12-05", 0.0),
        ("2026-12-06", 0.0),
        ("2026-12-07", 5.0),
        ("2026-12-08", 0.0),
        ("2026-12-09", 0.0),
    ]


def test_running_week_bar_follows_garmin_after_a_stored_run_was_deleted(
    tmp_path: Path, freeze_api_clock: Callable[[datetime], None]
) -> None:
    freeze_api_clock(KL_1100_ON_DEC_10)
    run_days = _run_days()
    deleted_duplicate = Run(
        activity_id="deleted-duplicate",
        started_at=datetime(2026, 12, 7, 7, 5),
        distance_km=5.0,
        duration_s=1800,
        avg_pace_min_per_km=6.0,
        avg_hr=150,
        max_hr=170,
        activity_type="running",
    )
    stored_runs = [_five_km_run(on) for on in run_days] + [deleted_duplicate]
    snapshots = _daily_week_to_date_snapshots(FIRST_SYNC_DAY, run_days)
    seen_before_deletion = RunningValue(
        km=10.0, runs=2, week_start="2026-12-07", week_end="2026-12-07"
    )
    snapshots = [
        DailySnapshot(on=snapshot.on, values={"running": seen_before_deletion})
        if snapshot.on == date(2026, 12, 7)
        else snapshot
        for snapshot in snapshots
    ]

    with _client_for(tmp_path, snapshots, stored_runs) as client:
        weeks = _bars(client, "4w")
        days = _bars(client, "7d")

    assert weeks[-1] == ("2026-12-07", 5.0)
    assert days[-3:] == [("2026-12-07", 5.0), ("2026-12-08", 0.0), ("2026-12-09", 0.0)]
