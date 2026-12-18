"""Pull Garmin Connect data into the Store Protocol."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Protocol, TypeVar
from zoneinfo import ZoneInfo

from trackhealth.garmin.auth import GarminRateLimitCooldown, cooldown_for
from trackhealth.garmin.parsers import (
    VO2_ACTIVITY_TYPES,
    first_dict,
    latest_vo2max,
    parse_body_battery,
    parse_fitness_age,
    parse_hrv,
    parse_resting_hr,
    parse_runs,
    parse_sleep,
    parse_steps,
    parse_stress,
    parse_training_readiness,
    parse_vo2max,
    parse_workouts,
)
from trackhealth.metrics.registry import RunningValue, StepsValue, StressValue, Vo2MaxValue
from trackhealth.store.interface import DailySnapshot, Reading, Run, Store, SyncBatch, Workout

T = TypeVar("T")

FINALIZE_DAYS = 7
FINAL_AFTER_DAYS = 2
RUN_HISTORY_DAYS = 365


class GarminClient(Protocol):
    def get_sleep_data(self, cdate: str) -> dict[str, Any]:
        """Return Garmin sleep data for one calendar date."""

    def get_hrv_data(self, cdate: str) -> dict[str, Any] | None:
        """Return Garmin HRV data for one calendar date."""

    def get_stats(self, cdate: str) -> dict[str, Any]:
        """Return Garmin daily stats for one calendar date."""

    def get_fitnessage_data(self, cdate: str) -> Any:
        """Return Garmin Fitness Age data for one calendar date."""

    def get_training_readiness(self, cdate: str) -> Any:
        """Return Garmin Training Readiness data for one calendar date."""

    def get_activities_by_date(
        self,
        startdate: str,
        enddate: str,
        activitytype: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return Garmin activities for a date range."""

    def get_activities(self, start: int, limit: int) -> list[dict[str, Any]]:
        """Return recent Garmin activities."""

    def get_max_metrics(self, cdate: str) -> Any:
        """Return Garmin max metrics for one calendar date."""


@dataclass(frozen=True)
class PullOutcome:
    batch: SyncBatch
    errors: tuple[str, ...]


@dataclass(frozen=True)
class BackfillOutcome:
    days_written: int
    errors: tuple[str, ...]
    runs_written: int = 0
    workouts_written: int = 0


def pull(
    client: GarminClient,
    store: Store,
    *,
    token: str | None = None,
    now: datetime | None = None,
    tz: str = "UTC",
) -> PullOutcome:
    """Pull Garmin data, write one SyncBatch transaction, and return the outcome."""
    active_today = _active_now(now, tz).date()
    final_days = store.final_days(active_today - timedelta(days=FINALIZE_DAYS), active_today)
    outcome = build_sync_batch(
        client,
        token=token,
        now=now,
        tz=tz,
        final_days=final_days,
        runs_since=_runs_since(store.latest_day("running"), active_today),
    )
    store.write(outcome.batch)
    return outcome


def backfill(
    client: GarminClient,
    store: Store,
    *,
    days: int = 28,
    tz: str = "UTC",
    today: date | datetime | str | None = None,
) -> BackfillOutcome:
    """Backfill daily Garmin snapshots, stopping cleanly if Garmin asks us to cool down."""
    active_today = _active_today(today, tz)
    backfill_dates = [active_today - timedelta(days=offset) for offset in range(max(0, days))]
    errors: list[str] = []
    written_dates: set[date] = set()
    final_dates: set[date] = set()
    runs_written = 0
    workouts_written = 0
    stats_for = _stats_reader(client)

    def write_snapshot(on: date, values: dict[str, object]) -> None:
        if not values:
            return
        is_final = _can_be_final(on, active_today) and _has_final_values(values)
        store.write(
            SyncBatch(
                snapshots=[DailySnapshot(on=on, values=values)],
                final_days=[on] if is_final else [],
            )
        )
        written_dates.add(on)
        if is_final:
            final_dates.add(on)

    def stop_for_cooldown(exc: GarminRateLimitCooldown) -> BackfillOutcome:
        errors.append(f"rate_limited: {short_error(exc)}")
        return BackfillOutcome(
            days_written=len(written_dates),
            errors=tuple(errors),
            runs_written=runs_written,
            workouts_written=workouts_written,
        )

    runs_since = _monday(active_today - timedelta(days=RUN_HISTORY_DAYS - 1))
    try:
        activities = safe_metric(
            "activities",
            errors,
            lambda: client.get_activities_by_date(runs_since.isoformat(), active_today.isoformat()),
        )
    except GarminRateLimitCooldown as exc:
        return stop_for_cooldown(exc)
    if activities is not None:
        parsed_runs = _unique_runs(activities)
        parsed_workouts = _unique_workouts(activities)
        store.write(
            SyncBatch(
                snapshots=_running_weeks(parsed_runs, runs_since, active_today),
                runs=parsed_runs,
                runs_between=(runs_since, active_today),
                workouts=parsed_workouts,
                workouts_between=(runs_since, active_today),
            )
        )
        runs_written = len(parsed_runs)
        workouts_written = len(parsed_workouts)

    for on in backfill_dates:
        cdate = on.isoformat()
        values: dict[str, object] = {}

        try:
            sleep = safe_metric(
                f"{cdate} sleep",
                errors,
                lambda cdate=cdate: parse_sleep(client.get_sleep_data(cdate)),
            )
            if sleep is not None:
                values["sleep"] = sleep

            hrv = safe_metric(
                f"{cdate} hrv",
                errors,
                lambda cdate=cdate: parse_hrv(client.get_hrv_data(cdate)),
            )
            if hrv is not None:
                values["hrv"] = hrv

            resting_hr = safe_metric(
                f"{cdate} resting_hr",
                errors,
                lambda cdate=cdate: parse_resting_hr(stats_for(cdate)),
            )
            if resting_hr is not None:
                values["resting_hr"] = resting_hr

            steps = safe_metric(
                f"{cdate} steps",
                errors,
                lambda cdate=cdate: parse_steps(stats_for(cdate)),
            )
            if steps is not None:
                values["steps"] = steps

            stress = safe_metric(
                f"{cdate} stress",
                errors,
                lambda cdate=cdate: parse_stress(stats_for(cdate)),
            )
            if stress is not None:
                values["stress"] = stress

            body_battery = safe_metric(
                f"{cdate} body_battery",
                errors,
                lambda cdate=cdate: parse_body_battery(stats_for(cdate)),
            )
            if body_battery is not None:
                values["body_battery"] = body_battery

            fitness_age = safe_metric(
                f"{cdate} fitness_age",
                errors,
                lambda cdate=cdate: parse_fitness_age(client.get_fitnessage_data(cdate)),
            )
            if fitness_age is not None:
                values["fitness_age"] = fitness_age

            training_readiness = safe_metric(
                f"{cdate} training_readiness",
                errors,
                lambda cdate=cdate: parse_training_readiness(
                    first_dict(client.get_training_readiness(cdate))
                ),
            )
            if training_readiness is not None:
                values["training_readiness"] = training_readiness
        except GarminRateLimitCooldown as exc:
            write_snapshot(on, values)
            return stop_for_cooldown(exc)

        write_snapshot(on, values)

    try:
        vo2 = safe_metric("vo2_max", errors, lambda: latest_vo2max_with_date(client))
        if vo2 is not None:
            vo2_date, vo2_value = vo2
            write_snapshot(vo2_date, {"vo2_max": vo2_value})

        _write_bulk_steps_history(client, store, active_today, written_dates, final_dates, errors)
    except GarminRateLimitCooldown as exc:
        return stop_for_cooldown(exc)

    return BackfillOutcome(
        days_written=len(written_dates),
        errors=tuple(errors),
        runs_written=runs_written,
        workouts_written=workouts_written,
    )


def build_sync_batch(
    client: GarminClient,
    *,
    token: str | None = None,
    now: datetime | None = None,
    tz: str = "UTC",
    final_days: set[date] | frozenset[date] = frozenset(),
    runs_since: date | None = None,
) -> PullOutcome:
    active_now = _active_now(now, tz)
    today = active_now.date().isoformat()
    yesterday = (active_now - timedelta(days=1)).date().isoformat()
    week_start_dt = active_now.date() - timedelta(days=active_now.weekday())
    recent_dates = [(active_now.date() - timedelta(days=offset)).isoformat() for offset in range(3)]
    errors: list[str] = []
    values: dict[str, object] = {}
    stats_for = _stats_reader(client)

    sleep = safe_metric(
        "sleep",
        errors,
        lambda: most_recent(
            lambda cdate: parse_sleep(client.get_sleep_data(cdate)),
            lambda value: value.duration_str is None,
            recent_dates,
        ),
    )
    if sleep is not None:
        values["sleep"] = sleep[1]

    hrv = safe_metric(
        "hrv",
        errors,
        lambda: most_recent(
            lambda cdate: parse_hrv(client.get_hrv_data(cdate)),
            lambda value: value.last_night_avg is None,
            recent_dates,
        ),
    )
    if hrv is not None:
        values["hrv"] = hrv[1]

    resting_hr = safe_metric("resting_hr", errors, lambda: parse_resting_hr(stats_for(today)))
    if resting_hr is not None:
        values["resting_hr"] = resting_hr

    steps = safe_metric("steps", errors, lambda: parse_steps(stats_for(today)))
    if steps is not None:
        values["steps"] = steps

    stress = safe_metric("stress", errors, lambda: parse_stress(stats_for(today)))
    if stress is not None:
        values["stress"] = stress

    final_snapshots: list[DailySnapshot] = []
    finalized: list[date] = []
    for day in _days_to_finalize(active_now.date(), final_days):
        cdate = day.isoformat()
        label = "yesterday" if cdate == yesterday else cdate
        final_values: dict[str, object] = {}
        final_steps = safe_metric(
            f"steps ({label})", errors, lambda cdate=cdate: parse_steps(stats_for(cdate))
        )
        if final_steps is not None and final_steps.total is not None:
            final_values["steps"] = final_steps

        final_stress = safe_metric(
            f"stress ({label})", errors, lambda cdate=cdate: parse_stress(stats_for(cdate))
        )
        if final_stress is not None and final_stress.avg is not None:
            final_values["stress"] = final_stress
        if _can_be_final(day, active_now.date()) and _has_final_values(final_values):
            finalized.append(day)
        if final_values:
            final_snapshots.append(DailySnapshot(on=day, values=final_values))

    body_battery = safe_metric(
        "body_battery",
        errors,
        lambda: most_recent(
            lambda cdate: parse_body_battery(stats_for(cdate)),
            lambda value: value.high is None or value.charged in (None, 0),
            recent_dates,
        ),
    )
    if body_battery is not None:
        values["body_battery"] = body_battery[1]

    vo2_max = safe_metric(
        "vo2_max",
        errors,
        lambda: latest_vo2max(client) or Vo2MaxValue(value=None),
    )
    if vo2_max is not None:
        values["vo2_max"] = vo2_max

    fitness_age = safe_metric(
        "fitness_age",
        errors,
        lambda: most_recent(
            lambda cdate: parse_fitness_age(client.get_fitnessage_data(cdate)),
            lambda value: value.fitness_age is None,
            recent_dates,
        ),
    )
    if fitness_age is not None:
        values["fitness_age"] = fitness_age[1]

    training_readiness = safe_metric(
        "training_readiness",
        errors,
        lambda: most_recent(
            lambda cdate: parse_training_readiness(
                first_dict(client.get_training_readiness(cdate))
            ),
            lambda value: value.score is None,
            recent_dates,
        ),
    )
    if training_readiness is not None:
        values["training_readiness"] = training_readiness[1]

    first_run_day = runs_since or week_start_dt
    loaded_activities = safe_metric(
        "activities",
        errors,
        lambda: client.get_activities_by_date(first_run_day.isoformat(), today),
    )
    runs: list[Run] = []
    workouts: list[Workout] = []
    running_weeks: list[DailySnapshot] = []
    if loaded_activities is not None:
        runs = _unique_runs(loaded_activities)
        workouts = _unique_workouts(loaded_activities)
        *running_weeks, this_week = _running_weeks(runs, first_run_day, active_now.date())
        values["running"] = this_week.values["running"]

    snapshots = [DailySnapshot(on=active_now.date(), values=values)] if values else []
    snapshots.extend(final_snapshots)
    snapshots.extend(running_weeks)
    activity_window = (first_run_day, active_now.date()) if loaded_activities is not None else None
    batch = SyncBatch(
        snapshots=snapshots,
        readings=list(_readings()),
        runs=runs,
        token=token,
        final_days=finalized,
        runs_between=activity_window,
        workouts=workouts,
        workouts_between=activity_window,
    )
    return PullOutcome(batch=batch, errors=tuple(errors))


def _runs_since(last_running_day: date | None, today: date) -> date:
    oldest = _monday(today - timedelta(days=RUN_HISTORY_DAYS - 1))
    if last_running_day is None:
        return _monday(today)
    return max(oldest, _monday(min(last_running_day, today)))


def _unique_runs(activities: Any) -> list[Run]:
    return list({run.activity_id: run for run in parse_runs(activities)}.values())


def _unique_workouts(activities: Any) -> list[Workout]:
    return list({workout.activity_id: workout for workout in parse_workouts(activities)}.values())


def _running_weeks(runs: list[Run], since: date, today: date) -> list[DailySnapshot]:
    by_week: dict[date, list[Run]] = {}
    for run in runs:
        on = run.started_at.date()
        if since <= on <= today:
            by_week.setdefault(_monday(on), []).append(run)
    weeks: list[DailySnapshot] = []
    week = _monday(since)
    while week <= today:
        last = min(week + timedelta(days=6), today)
        week_runs = by_week.get(week, [])
        value = RunningValue(
            week_start=week.isoformat(),
            week_end=last.isoformat(),
            km=round(sum(run.distance_km for run in week_runs), 1),
            runs=len(week_runs),
        )
        weeks.append(DailySnapshot(on=last, values={"running": value}))
        week += timedelta(days=7)
    return weeks


def _monday(on: date) -> date:
    return on - timedelta(days=on.weekday())


def _can_be_final(day: date, today: date) -> bool:
    return day <= today - timedelta(days=FINAL_AFTER_DAYS)


def _has_final_values(values: dict[str, object]) -> bool:
    steps = values.get("steps")
    stress = values.get("stress")
    return (
        isinstance(steps, StepsValue)
        and steps.total is not None
        and isinstance(stress, StressValue)
        and stress.avg is not None
    )


def _days_to_finalize(today: date, final_days: set[date] | frozenset[date]) -> list[date]:
    window = [today - timedelta(days=offset) for offset in range(FINALIZE_DAYS, 0, -1)]
    return [day for day in window if day not in final_days]


def _stats_reader(client: GarminClient) -> Callable[[str], dict[str, Any]]:
    cache: dict[str, dict[str, Any] | Exception] = {}

    def stats_for(cdate: str) -> dict[str, Any]:
        if cdate not in cache:
            try:
                cache[cdate] = client.get_stats(cdate) or {}
            except Exception as exc:
                cache[cdate] = exc
        cached = cache[cdate]
        if isinstance(cached, Exception):
            raise cached
        return cached

    return stats_for


def safe_metric(name: str, errors: list[str], fetch: Callable[[], T]) -> T | None:
    try:
        return fetch()
    except GarminRateLimitCooldown:
        raise
    except Exception as exc:
        _raise_if_rate_limited(exc)
        errors.append(f"{name}: {short_error(exc)}")
        return None


def most_recent(
    fetch_one: Callable[[str], T | None],
    is_empty: Callable[[T], bool],
    dates: list[str],
) -> tuple[str, T] | None:
    """Return the first non-empty result, or the newest empty result if all are empty."""
    newest: tuple[str, T] | None = None
    last_exc: Exception | None = None
    for cdate in dates:
        try:
            result = fetch_one(cdate)
        except GarminRateLimitCooldown:
            raise
        except Exception as exc:
            _raise_if_rate_limited(exc)
            last_exc = exc
            continue
        if result is None:
            continue
        if not is_empty(result):
            return cdate, result
        if newest is None:
            newest = (cdate, result)
    if newest is not None:
        return newest
    if last_exc is not None:
        raise last_exc
    return None


def _raise_if_rate_limited(exc: Exception) -> None:
    cooldown = cooldown_for(exc)
    if cooldown is not None:
        raise cooldown from exc


def short_error(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
    return text[:140]


def latest_vo2max_with_date(
    client: GarminClient,
    lookback: int = 30,
) -> tuple[date, Vo2MaxValue] | None:
    """Return the latest VO2 Max and the activity date it was measured on."""
    for activity in client.get_activities(0, lookback) or []:
        if not isinstance(activity, Mapping):
            continue
        type_key = (activity.get("activityType") or {}).get("typeKey") or ""
        if type_key not in VO2_ACTIVITY_TYPES:
            continue
        cdate = (activity.get("startTimeLocal") or "")[:10]
        measured_on = _date_from_iso(cdate)
        if measured_on is None:
            continue
        record = first_dict(client.get_max_metrics(cdate))
        value = parse_vo2max(record)
        if value.value is not None:
            return measured_on, value
    return None


def _active_now(now: datetime | None, tz: str) -> datetime:
    active_tz = ZoneInfo(tz)
    if now is None:
        return datetime.now(active_tz)
    if now.tzinfo is None:
        return now.replace(tzinfo=active_tz)
    return now.astimezone(active_tz)


def _active_today(today: date | datetime | str | None, tz: str) -> date:
    if today is None:
        return datetime.now(ZoneInfo(tz)).date()
    if isinstance(today, datetime):
        return _active_now(today, tz).date()
    if isinstance(today, date):
        return today
    return date.fromisoformat(today)


def _write_bulk_steps_history(
    client: GarminClient,
    store: Store,
    active_today: date,
    written_dates: set[date],
    final_dates: set[date],
    errors: list[str],
) -> None:
    endpoint = getattr(client, "get_daily_steps", None)
    if not callable(endpoint):
        return

    start = active_today - timedelta(days=364)
    records = safe_metric(
        "steps_history",
        errors,
        lambda: endpoint(start.isoformat(), active_today.isoformat()),
    )
    if not isinstance(records, list):
        return

    snapshots: list[DailySnapshot] = []
    for record in records:
        if not isinstance(record, Mapping):
            continue
        on = _step_record_date(record)
        steps = parse_steps(_normalise_step_record(record))
        if on is None or on in final_dates or steps.total is None:
            continue
        snapshots.append(DailySnapshot(on=on, values={"steps": steps}))

    if snapshots:
        store.write(SyncBatch(snapshots=snapshots))
        written_dates.update(snapshot.on for snapshot in snapshots)


def _step_record_date(record: Mapping[str, Any]) -> date | None:
    for key in ("calendarDate", "date", "summaryDate", "startDate", "startTimeLocal"):
        value = record.get(key)
        if isinstance(value, str):
            parsed = _date_from_iso(value[:10])
            if parsed is not None:
                return parsed
    return None


def _date_from_iso(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _normalise_step_record(record: Mapping[str, Any]) -> dict[str, Any]:
    normalised = dict(record)
    if "totalSteps" in normalised:
        return normalised
    for key in ("steps", "stepCount", "totalStepCount"):
        if key in normalised:
            normalised["totalSteps"] = normalised[key]
            return normalised
    return normalised


def _readings() -> tuple[Reading, ...]:
    return ()
