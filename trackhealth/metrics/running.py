from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

from trackhealth.metrics.registry import RunningValue

WEEK_TOTAL_TOLERANCE_KM = 0.1


def running_km_by_day(
    week_to_date: Iterable[tuple[date, RunningValue]],
    runs: Iterable[tuple[date, float]],
) -> dict[date, float]:
    snapshots_by_week: dict[date, list[tuple[date, float]]] = {}
    for on, value in week_to_date:
        if value.km is not None:
            snapshots_by_week.setdefault(_monday(on), []).append((on, value.km))
    stored_runs = list(runs)

    km_by_day: dict[date, float] = {}
    last_snapshot_day_of_week_from_snapshots: dict[date, date] = {}
    for week_start, snapshots in snapshots_by_week.items():
        snapshots.sort()
        last_on, week_km = snapshots[-1]
        stored_km = sum(km for on, km in stored_runs if week_start <= on <= last_on)
        if abs(stored_km - week_km) < WEEK_TOTAL_TOLERANCE_KM:
            for offset in range((last_on - week_start).days + 1):
                km_by_day.setdefault(week_start + timedelta(days=offset), 0.0)
            continue
        last_snapshot_day_of_week_from_snapshots[week_start] = last_on
        previous_km = 0.0
        days_seen: list[date] = []
        for on, km in snapshots:
            km_by_day[on] = _take_back_from_earlier_days(km - previous_km, days_seen, km_by_day)
            previous_km = km
            days_seen.append(on)

    for on, km in stored_runs:
        last_on = last_snapshot_day_of_week_from_snapshots.get(_monday(on))
        if last_on is None or on > last_on:
            km_by_day[on] = km_by_day.get(on, 0.0) + km
    return km_by_day


def _take_back_from_earlier_days(
    km: float, days_seen: list[date], km_by_day: dict[date, float]
) -> float:
    for earlier in reversed(days_seen):
        if km >= 0:
            break
        taken = min(km_by_day[earlier], -km)
        km_by_day[earlier] -= taken
        km += taken
    return km


def _monday(on: date) -> date:
    return on - timedelta(days=on.weekday())
