"""
Peak Butterfly Appliance Scheduler API  (mounted at /peak)
----------------------------------------------------------
Helps users schedule up to 6 appliances so the day's highest hourly
electricity peak stays as low as possible.

How it works:
  1. Loads the appliance catalog from the TiDB `appliances` table.
  2. Loads the previous day's 24-hour usage from TiDB `household_readings`
     as the baseline hourly load.
  3. Converts kW to integer watt-minutes (1 kW for 1 hour = 60,000 W-min)
     so there are zero floating-point rounding errors during optimization.
  4. Tests valid start hours inside each appliance's preferred window using
     branch-and-bound search to find the combination with the lowest peak.
"""

import math
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.db import get_engine


router = APIRouter()


# ------------------------------------------------------------------------------
# Data Models (Request Bodies & Appliance Helper)
# ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Appliance:
    id: int
    name: str
    power_w: int
    duration_minutes: int
    category: str | None = None
    is_active: bool = True

    def profile(self) -> tuple[int, ...]:
        """Split the appliance's run time into hourly watt-minute chunks."""
        valid_power = type(self.power_w) is int and 1 <= self.power_w <= 2147483647
        valid_duration = type(self.duration_minutes) is int and 1 <= self.duration_minutes <= 1440
        if not (valid_power and valid_duration):
            raise ValueError("Invalid appliance power or duration")

        return tuple(
            self.power_w * min(60, self.duration_minutes - minute)
            for minute in range(0, self.duration_minutes, 60)
        )

    @property
    def energy_kwh(self) -> float:
        return sum(self.profile()) / 60000


class ApplianceSelection(BaseModel):
    appliance_id: int = Field(gt=0, strict=True)
    original_start_hour: int | None = Field(default=None, ge=0, le=23, strict=True)
    duration_minutes: int | None = Field(default=None, ge=1, le=1440, strict=True)
    power_w: int | None = Field(default=None, ge=1, le=2147483647, strict=True)
    earliest_hour: int = Field(ge=0, le=23, strict=True)
    latest_hour: int = Field(ge=1, le=24, strict=True)

    @model_validator(mode="after")
    def check_window(self):
        if self.latest_hour <= self.earliest_hour:
            raise ValueError("Preferred window must be within one day and end after start")
        return self


class PlanRequest(BaseModel):
    date: date
    mode: Literal["new", "reschedule"] = "new"
    appliances: list[ApplianceSelection] = Field(min_length=1, max_length=6)
    threshold_kw: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    forecast_kw: list[float] | None = Field(default=None, min_length=24, max_length=24)


class CustomAppliance(BaseModel):
    appliance_name: str = Field(min_length=1, max_length=100)
    power_w: int = Field(ge=1, le=2147483647, strict=True)
    default_duration_minutes: int = Field(ge=1, le=1440, strict=True)
    category: str | None = Field(default=None, max_length=100)


# ------------------------------------------------------------------------------
# Small Conversion & Formatting Helpers
# ------------------------------------------------------------------------------

def _to_kw(watt_minutes: int) -> float:
    """Convert internal integer watt-minutes back to kW."""
    return round(watt_minutes / 60000, 6)


def _time_label(total_minutes: int) -> str:
    """Format minutes since midnight as HH:MM (e.g. 90 -> '01:30')."""
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def _to_watt_minutes(hourly_kw: list[float]) -> tuple[int, ...]:
    """Convert 24 hourly kW numbers into exact integer watt-minutes."""
    if len(hourly_kw) != 24:
        raise ValueError("Forecast must contain 24 hourly values")
    if any(not math.isfinite(v) or v < 0 for v in hourly_kw):
        raise ValueError("Demand must be finite and nonnegative")

    return tuple(int((Decimal(str(v)) * 60000).to_integral_value()) for v in hourly_kw)


def _serialize_appliance(a: Appliance) -> dict:
    """Convert an Appliance object into the JSON format expected by the frontend."""
    return {
        "appliance_id": a.id,
        "appliance_name": a.name,
        "power_w": a.power_w,
        "default_duration_minutes": a.duration_minutes,
        "default_energy_kwh": a.energy_kwh,
        "category": a.category,
        "is_active": bool(a.is_active),
        "id": a.id,
        "name": a.name,
        "power_kw": a.power_w / 1000,
        "duration_minutes": a.duration_minutes,
        "energy_kwh": a.energy_kwh,
    }


# ------------------------------------------------------------------------------
# Database Queries (TiDB)
# ------------------------------------------------------------------------------

def _list_appliances_from_db() -> list[Appliance]:
    """Load all active appliances from the TiDB `appliances` table."""
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT appliance_id, appliance_name, power_w, default_duration_minutes, category, is_active
                    FROM appliances
                    WHERE is_active = TRUE
                    ORDER BY appliance_id
                """)
            ).fetchall()
    except Exception as exc:
        raise HTTPException(503, "Appliance database unavailable; check TiDB configuration") from exc

    return [
        Appliance(int(r[0]), str(r[1]), int(r[2]), int(r[3]), r[4], bool(r[5]))
        for r in rows
    ]


def _create_appliance_in_db(name: str, power_w: int, duration_minutes: int, category: str | None) -> Appliance:
    """Insert a new custom appliance into TiDB."""
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 100 or (category is not None and len(category) > 100):
        raise ValueError("Invalid appliance name or category")

    # Validate power and duration before inserting
    Appliance(0, clean_name, power_w, duration_minutes).profile()

    try:
        with get_engine().begin() as conn:
            result = conn.execute(
                text("""
                    INSERT INTO appliances (appliance_name, power_w, default_duration_minutes, category)
                    VALUES (:name, :power_w, :duration, :category)
                """),
                {
                    "name": clean_name,
                    "power_w": power_w,
                    "duration": duration_minutes,
                    "category": category,
                },
            )
            return Appliance(int(result.lastrowid), clean_name, power_w, duration_minutes, category)
    except IntegrityError as exc:
        raise HTTPException(409, "Appliance name already exists") from exc


def _load_previous_day_readings(requested_date: date) -> list[float]:
    """Read the 24 hourly kWh values for the day before `requested_date` from TiDB."""
    prev_day = requested_date - timedelta(days=1)
    start_dt = datetime.combine(prev_day, time(0, 0))
    end_dt = start_dt + timedelta(days=1)

    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT reading_hour, kwh
                    FROM household_readings
                    WHERE reading_hour >= :start AND reading_hour < :end
                    ORDER BY reading_hour
                """),
                {"start": start_dt, "end": end_dt},
            ).fetchall()
    except Exception as exc:
        raise HTTPException(503, "Cannot read household_readings from TiDB.") from exc

    if len(rows) != 24 or any(r[0] != start_dt + timedelta(hours=i) for i, r in enumerate(rows)):
        raise ValueError(
            f"No complete 24-hour readings found for previous day {prev_day.isoformat()} in household_readings."
        )

    values = [float(r[1]) for r in rows]
    if any(not math.isfinite(v) or v < 0 for v in values):
        raise ValueError(f"Invalid household reading for {prev_day.isoformat()}.")
    return values


# ------------------------------------------------------------------------------
# Peak Optimization Engine (Branch-and-Bound Search)
# ------------------------------------------------------------------------------

def _apply_appliance(load: tuple[int, ...], appliance: Appliance, start_hour: int, sign: int = 1) -> tuple[int, ...]:
    """Add (sign=+1) or subtract (sign=-1) an appliance's hourly load starting at `start_hour`."""
    profile = appliance.profile()
    if start_hour < 0 or start_hour + len(profile) > 24:
        raise ValueError("Appliance operation must fit within the forecast day")

    updated = list(load)
    for offset, watt_mins in enumerate(profile):
        updated[start_hour + offset] += sign * watt_mins
    return tuple(updated)


def _valid_start_hours(appliance: Appliance, earliest: int, latest: int) -> tuple[int, ...]:
    """Return every start hour where the appliance finishes at or before `latest`."""
    appliance.profile()
    if type(earliest) is not int or type(latest) is not int or not 0 <= earliest < latest <= 24:
        raise ValueError("Invalid preferred window")

    return tuple(
        hour
        for hour in range(earliest, latest)
        if hour * 60 + appliance.duration_minutes <= latest * 60
    )


def _detect_peaks(load: tuple[int, ...], threshold: int) -> dict:
    """Summarize the maximum hourly load and which hours exceed the threshold."""
    maximum = max(load)
    return {
        "maximum_kw": _to_kw(maximum),
        "maximum_hours": [i for i, v in enumerate(load) if v == maximum],
        "above_threshold_hours": [i for i, v in enumerate(load) if v > threshold],
    }


def _optimize_schedule(forecast: tuple[int, ...], jobs: list, threshold_kw: float | None, mode: str) -> dict:
    """Find the start hour for each appliance that minimizes the day's highest hourly peak."""
    if mode not in ("new", "reschedule"):
        raise ValueError("Invalid scheduling mode")
    if threshold_kw is not None and (not math.isfinite(threshold_kw) or threshold_kw < 0):
        raise ValueError("Invalid threshold")
    if len(forecast) != 24 or any(type(v) is not int or v < 0 for v in forecast) or not jobs:
        raise ValueError("Require 24 nonnegative hourly values and at least one appliance")

    jobs = sorted(jobs, key=lambda job: job[0].id)
    if len({job[0].id for job in jobs}) != len(jobs):
        raise ValueError("Select each appliance at most once")
    if len(jobs) > 6:
        raise ValueError("At most six appliances per plan")

    # In 'reschedule' mode, first remove the appliances from their usual hours
    if mode == "reschedule":
        if any(type(job[1]) is not int or not 0 <= job[1] <= 23 for job in jobs):
            raise ValueError("Valid original start hours are required in reschedule mode")

        baseline = tuple(forecast)
        for appliance, original_hour, _, _ in jobs:
            baseline = _apply_appliance(baseline, appliance, original_hour, sign=-1)
        if min(baseline) < 0:
            raise ValueError("Original appliance usage exceeds forecast in at least one hour; check original schedules and power")
    else:
        baseline = tuple(forecast)

    added_energy = sum(sum(job[0].profile()) for job in jobs)
    expected_energy = sum(baseline) + added_energy

    # Build the list of allowed start hours for each appliance
    candidates = [_valid_start_hours(a, earliest, latest) for a, _, earliest, latest in jobs]
    if any(not slots for slots in candidates):
        raise ValueError("At least one appliance cannot fit its preferred window")

    # Schedule the most constrained / highest-energy appliances first so search prunes faster
    search_order = sorted(
        range(len(jobs)),
        key=lambda i: (len(candidates[i]), -sum(jobs[i][0].profile()), jobs[i][0].id),
    )

    best_peak = None
    best_starts = None
    best_load = None
    current_starts = [0] * len(jobs)
    theoretical_min_peak = max(max(baseline), (expected_energy + 23) // 24)

    def search(depth: int, load: tuple[int, ...]):
        nonlocal best_peak, best_starts, best_load

        # Prune: if this partial schedule is already as high as our best full schedule, stop
        if best_peak is not None and max(load) >= best_peak:
            return

        # Base case: all appliances have been placed
        if depth == len(search_order):
            best_peak = max(load)
            best_starts = tuple(current_starts)
            best_load = load
            return

        job_index = search_order[depth]
        appliance = jobs[job_index][0]

        # Try the lowest-peak start hours first
        options = [(_apply_appliance(load, appliance, hour), hour) for hour in candidates[job_index]]
        options.sort(key=lambda item: (max(item[0]), sum(v * v for v in item[0]), item[1]))

        for next_load, hour in options:
            current_starts[job_index] = hour
            search(depth + 1, next_load)
            if best_peak == theoretical_min_peak:
                return

    search(0, baseline)

    # Advisory threshold: user's value, or automatic (~top 3 hours of the original day)
    threshold = round(threshold_kw * 60000) if threshold_kw is not None else sorted(forecast)[21]

    def describe_slot(load: tuple[int, ...], appliance: Appliance, start_hour: int) -> dict:
        end_minutes = start_hour * 60 + appliance.duration_minutes
        slot_peak = max(load[start_hour : start_hour + len(appliance.profile())])
        return {
            "start": _time_label(start_hour * 60),
            "end": _time_label(end_minutes),
            "slot_peak_kw": _to_kw(slot_peak),
            "daily_peak_kw": _to_kw(max(load)),
            "exceeds_threshold": slot_peak > threshold,
            "creates_higher_daily_peak": max(load) > max(forecast),
        }

    # Build the recommendation list (best slot + up to 2 backup slots per appliance)
    recommendations = []
    for i, (appliance, original_hour, _, _) in enumerate(jobs):
        chosen_hour = best_starts[i]
        load_without_this = _apply_appliance(best_load, appliance, chosen_hour, sign=-1)

        alternatives = [
            (_apply_appliance(load_without_this, appliance, hour), hour)
            for hour in candidates[i]
            if hour != chosen_hour
        ]
        alternatives.sort(key=lambda item: (
            max(item[0]),
            max(item[0][item[1] : item[1] + len(appliance.profile())]),
            item[1],
        ))

        ranked_slots = [describe_slot(best_load, appliance, chosen_hour)] + [
            describe_slot(alt_load, appliance, alt_hour)
            for alt_load, alt_hour in alternatives[:2]
        ]

        recommendations.append({
            "appliance_id": appliance.id,
            "appliance_name": appliance.name,
            "power_w": appliance.power_w,
            "power_kw": appliance.power_w / 1000,
            "duration_minutes": appliance.duration_minutes,
            "energy_kwh": appliance.energy_kwh,
            "original_start": _time_label(original_hour * 60) if mode == "reschedule" else None,
            "recommended_start": ranked_slots[0]["start"],
            "recommended_end": ranked_slots[0]["end"],
            "recommended_slots": ranked_slots,
        })

    assert sum(best_load) == expected_energy

    return {
        "mode": mode,
        "peak_increase_kw": _to_kw(max(best_load) - max(forecast)),
        "peak_reduction_kw": _to_kw(max(forecast) - max(best_load)),
        "energy_accounting_valid": True,
        "threshold_kw": _to_kw(threshold),
        "threshold_mode": "manual" if threshold_kw is not None else "automatic",
        "threshold_is_advisory": True,
        "original": _detect_peaks(forecast, threshold),
        "planned": _detect_peaks(best_load, threshold),
        "rebound_peak": max(best_load) > max(forecast) if mode == "reschedule" else False,
        "new_daily_peak": max(best_load) > max(forecast),
        "new_threshold_exceedance_hours": [
            h for h in range(24) if best_load[h] > threshold >= forecast[h]
        ],
        "original_energy_kwh": _to_kw(sum(forecast)),
        "planned_energy_kwh": _to_kw(sum(best_load)),
        "selected_appliance_energy_kwh": sum(job[0].energy_kwh for job in jobs),
        "energy_conserved": sum(best_load) == sum(forecast),
        "appliances": recommendations,
        "hourly": [
            {
                "hour": _time_label(h * 60),
                "original_kw": _to_kw(forecast[h]),
                "background_kw": _to_kw(baseline[h]),
                "planned_kw": _to_kw(best_load[h]),
            }
            for h in range(24)
        ],
        "alternatives_note": (
            "Each alternative replaces only that appliance in the recommended combined plan. "
            "Replan when changing multiple slots."
        ),
    }


# ------------------------------------------------------------------------------
# API Routes
# ------------------------------------------------------------------------------

@router.get("/health")
def health():
    return {"status": "running"}


@router.get("/appliances")
def get_appliances():
    return [_serialize_appliance(a) for a in _list_appliances_from_db()]


@router.post("/appliances", status_code=201)
def add_appliance(request: CustomAppliance):
    try:
        created = _create_appliance_in_db(
            request.appliance_name,
            request.power_w,
            request.default_duration_minutes,
            request.category,
        )
        return _serialize_appliance(created)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, "Appliance database unavailable") from exc


@router.post("/plan")
def create_plan(request: PlanRequest):
    catalog_by_id = {a.id: a for a in _list_appliances_from_db()}

    try:
        jobs = []
        for item in request.appliances:
            if request.mode == "reschedule" and item.original_start_hour is None:
                raise ValueError("Reschedule mode requires original_start_hour")

            appliance = catalog_by_id[item.appliance_id]

            if request.mode == "reschedule" and (item.power_w is not None or item.duration_minutes is not None):
                raise ValueError("Overrides are supported in new mode only")

            appliance = replace(
                appliance,
                power_w=item.power_w if item.power_w is not None else appliance.power_w,
                duration_minutes=item.duration_minutes if item.duration_minutes is not None else appliance.duration_minutes,
            )
            jobs.append((appliance, item.original_start_hour, item.earliest_hour, item.latest_hour))

        # Use caller-supplied forecast if provided, otherwise load yesterday's readings from TiDB
        raw_forecast = (
            request.forecast_kw
            if request.forecast_kw is not None
            else _load_previous_day_readings(request.date)
        )
        forecast_wmin = _to_watt_minutes(raw_forecast)

        result = _optimize_schedule(forecast_wmin, jobs, request.threshold_kw, mode=request.mode)
        return {"date": request.date.isoformat(), **result}

    except HTTPException:
        raise
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/forecast")
def get_forecast_view(date: date):
    try:
        values = _to_watt_minutes(_load_previous_day_readings(date))
        return {
            "date": date.isoformat(),
            "forecast": [{"time": f"{h:02d}:00", "demand_kw": _to_kw(v)} for h, v in enumerate(values)],
        }
    except HTTPException:
        raise
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        raise HTTPException(422, str(exc)) from exc
