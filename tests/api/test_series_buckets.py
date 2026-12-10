from __future__ import annotations

from calendar import monthrange
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from trackhealth.api.app import create_app
from trackhealth.config import Settings
from trackhealth.metrics.registry import StepsValue
from trackhealth.store.interface import DailySnapshot, Run, SyncBatch
from trackhealth.store.sqlite import SqliteStore

WEDNESDAY = date(2026, 12, 9)


def _client_with_daily_steps(tmp_path: Path, end: date, days: int) -> TestClient:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(
        SyncBatch(
            snapshots=[
                DailySnapshot(on=on, values={"steps": StepsValue(total=1000)})
                for on in (end - timedelta(days=offset) for offset in range(days))
            ]
        )
    )
    app = create_app(
        settings=Settings(data_dir=tmp_path, tz="UTC", web_dist=tmp_path / "missing-web"),
        store=store,
        enable_scheduler=False,
    )
    return TestClient(app)


def _bars(client: TestClient, range_key: str) -> list[tuple[str, float, bool | None]]:
    response = client.get(f"/api/metrics/steps/series?range={range_key}")
    assert response.status_code == 200
    points = response.json()["points"]
    return [(point["at"], point["value"], point.get("complete")) for point in points]


def test_4w_steps_are_four_calendar_weeks_with_the_current_week_marked_incomplete(
    tmp_path: Path,
) -> None:
    with _client_with_daily_steps(tmp_path, WEDNESDAY, 400) as client:
        bars = _bars(client, "4w")

    assert bars == [
        ("2026-11-16", 7000.0, True),
        ("2026-11-23", 7000.0, True),
        ("2026-11-30", 7000.0, True),
        ("2026-12-07", 3000.0, False),
    ]


def test_1y_steps_are_twelve_calendar_months_with_the_current_month_marked_incomplete(
    tmp_path: Path,
) -> None:
    with _client_with_daily_steps(tmp_path, WEDNESDAY, 400) as client:
        bars = _bars(client, "1y")

    full_months = [
        (date(2026, month, 1).isoformat(), 1000.0 * monthrange(2026, month)[1], True)
        for month in range(1, 12)
    ]
    assert bars == [*full_months, ("2026-12-01", 9000.0, False)]


def test_7d_and_1d_steps_are_whole_past_days(tmp_path: Path) -> None:
    with _client_with_daily_steps(tmp_path, WEDNESDAY, 400) as client:
        week = _bars(client, "7d")
        day = _bars(client, "1d")

    assert week == [
        ((WEDNESDAY - timedelta(days=offset)).isoformat(), 1000.0, True)
        for offset in reversed(range(7))
    ]
    assert day == [(WEDNESDAY.isoformat(), 1000.0, True)]


def test_today_so_far_is_marked_incomplete(
    tmp_path: Path, freeze_api_clock: Callable[[datetime], None]
) -> None:
    freeze_api_clock(datetime(2026, 12, 10, 15, 0, tzinfo=UTC))
    today = date(2026, 12, 10)
    with _client_with_daily_steps(tmp_path, today, 2) as client:
        day = _bars(client, "1d")
        week = _bars(client, "7d")

    assert day == [(today.isoformat(), 1000.0, False)]
    assert week == [
        ((today - timedelta(days=1)).isoformat(), 1000.0, True),
        (today.isoformat(), 1000.0, False),
    ]


def _run(activity_id: str, on: date) -> Run:
    return Run(
        activity_id=activity_id,
        started_at=datetime.combine(on, datetime.min.time()),
        distance_km=5.0,
        duration_s=1800,
        avg_pace_min_per_km=6.0,
        avg_hr=140,
        max_hr=160,
        activity_type="running",
    )


def test_4w_runs_cover_the_same_calendar_weeks_as_the_4w_series(tmp_path: Path) -> None:
    first_monday = date(2026, 11, 16)
    with _client_with_daily_steps(tmp_path, WEDNESDAY, 400) as client:
        store = client.app.state.store
        store.write(
            SyncBatch(
                snapshots=[],
                runs=[
                    _run("before", first_monday - timedelta(days=1)),
                    _run("first", first_monday),
                    _run("last", WEDNESDAY),
                ],
            )
        )
        response = client.get("/api/runs?range=4w")

    assert response.status_code == 200
    assert [run["activity_id"] for run in response.json()["runs"]] == ["last", "first"]
