from datetime import date, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from trackhealth.api.app import create_app
from trackhealth.api.schemas import RunsResponse, WorkoutsResponse
from trackhealth.config import Settings
from trackhealth.metrics.registry import StepsValue
from trackhealth.store.interface import DailySnapshot, Run, SyncBatch, Workout
from trackhealth.store.sqlite import SqliteStore


def test_get_workouts_returns_runs_and_other_types(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    gym = Workout(
        activity_id="55",
        activity_type="strength_training",
        name="Push",
        started_at=datetime(2026, 6, 30, 18, 0),
        ended_at=datetime(2026, 6, 30, 19, 0),
        duration_s=3600,
        calories=420,
        avg_hr=110,
        max_hr=145,
    )
    run_workout = Workout(
        activity_id="56",
        activity_type="treadmill_running",
        name="Treadmill",
        started_at=datetime(2026, 6, 29, 7, 0),
        ended_at=datetime(2026, 6, 29, 7, 30),
        duration_s=1800,
        distance_km=5.0,
    )
    missing_duration = Workout(
        activity_id="57",
        activity_type="yoga",
        name=None,
        started_at=datetime(2026, 6, 24, 6, 0),
        ended_at=None,
        duration_s=None,
    )
    outside = Workout(
        activity_id="1",
        activity_type="cardio",
        name="Old",
        started_at=datetime(2026, 6, 23, 21, 0),
        ended_at=datetime(2026, 6, 23, 21, 30),
        duration_s=1800,
    )
    run = Run(
        activity_id="56",
        started_at=datetime(2026, 6, 29, 7, 0),
        distance_km=5.0,
        duration_s=1800,
        avg_pace_min_per_km=6.0,
        avg_hr=150,
        max_hr=170,
        activity_type="treadmill_running",
    )
    store.write(
        SyncBatch(
            snapshots=[DailySnapshot(on=date(2026, 6, 30), values={"steps": StepsValue(total=1)})],
            runs=[run],
            workouts=[outside, missing_duration, run_workout, gym],
        )
    )
    app = create_app(
        settings=Settings(data_dir=tmp_path, tz="UTC", web_dist=tmp_path / "missing-web"),
        store=store,
        enable_scheduler=False,
    )

    with TestClient(app) as client:
        response = client.get("/api/workouts?range=7d")
        runs = client.get("/api/runs?range=7d")
        bad_range = client.get("/api/workouts?range=2d")

    assert bad_range.status_code == 422
    assert runs.status_code == 200
    assert RunsResponse.model_validate(runs.json()).runs[0].activity_id == "56"
    assert [item["activity_id"] for item in runs.json()["runs"]] == ["56"]
    assert response.status_code == 200
    body = response.json()
    assert WorkoutsResponse.model_validate(body) == WorkoutsResponse(
        range="7d", workouts=[gym, run_workout, missing_duration]
    )
    assert body == {
        "range": "7d",
        "workouts": [
            {
                "activity_id": "55",
                "activity_type": "strength_training",
                "name": "Push",
                "started_at": "2026-06-30T18:00:00",
                "ended_at": "2026-06-30T19:00:00",
                "duration_s": 3600,
                "distance_km": None,
                "calories": 420,
                "avg_hr": 110,
                "max_hr": 145,
            },
            {
                "activity_id": "56",
                "activity_type": "treadmill_running",
                "name": "Treadmill",
                "started_at": "2026-06-29T07:00:00",
                "ended_at": "2026-06-29T07:30:00",
                "duration_s": 1800,
                "distance_km": 5.0,
                "calories": None,
                "avg_hr": None,
                "max_hr": None,
            },
            {
                "activity_id": "57",
                "activity_type": "yoga",
                "name": None,
                "started_at": "2026-06-24T06:00:00",
                "ended_at": None,
                "duration_s": None,
                "distance_km": None,
                "calories": None,
                "avg_hr": None,
                "max_hr": None,
            },
        ],
    }


def test_get_workouts_returns_an_empty_list_when_the_window_has_none(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    app = create_app(
        settings=Settings(data_dir=tmp_path, tz="UTC", web_dist=tmp_path / "missing-web"),
        store=store,
        enable_scheduler=False,
    )

    with TestClient(app) as client:
        response = client.get("/api/workouts?range=7d")

    assert response.status_code == 200
    assert response.json() == {"range": "7d", "workouts": []}
