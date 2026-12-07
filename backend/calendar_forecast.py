"""
Calendar Forecast API
---------------------
Predicts 24 hours of household electricity demand for any chosen date:
  1. Finds the closest matching historical December day from TiDB
     (`historical_readings`) to use as the 24-hour input profile.
  2. Sends those 24 hourly values to our hosted ML model on Render
     (configured via RENDER_MODEL_URL in .env) to get the baseline forecast.
  3. Checks if the chosen date is a French public holiday or weekend.
     If so, fetches historical hourly adjustments from TiDB (`hourly_adjustments`)
     to produce the holiday/weekend scenario curve.
"""

import math
import os
import time as time_module
from datetime import date, datetime, time, timedelta

import httpx
import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from backend.db import get_engine


router = APIRouter()

DEFAULT_RENDER_MODEL_URL = "https://sdc-wtm0.onrender.com/predict"


# ------------------------------------------------------------------------------
# Request Schemas
# ------------------------------------------------------------------------------

class ForecastRequest(BaseModel):
    last_hour_timestamp: str
    previous_24_hours_kw: list[float]
    threshold_kw: float = Field(default=2.5, gt=0)


class DateForecastRequest(BaseModel):
    selected_date: date
    threshold_kw: float = Field(default=2.5, gt=0)


# ------------------------------------------------------------------------------
# Step 1: Remote Render ML Model Client
# ------------------------------------------------------------------------------

def _get_render_url() -> str:
    """Read RENDER_MODEL_URL from .env and ensure it points to /predict."""
    url = os.getenv("RENDER_MODEL_URL", DEFAULT_RENDER_MODEL_URL).strip().rstrip("/")
    if not url:
        return DEFAULT_RENDER_MODEL_URL
    if url.endswith("/docs"):
        url = url[:-5]
    if "/docs#" in url:
        url = url.split("/docs#", 1)[0]
    if not url.endswith("/predict"):
        url = f"{url}/predict"
    return url


def _extract_24_predictions(payload) -> np.ndarray:
    """Pull 24 hourly kW floats out of the JSON returned by the Render ML server."""
    values = None

    if isinstance(payload, dict):
        if isinstance(payload.get("forecast"), list):
            items = payload["forecast"]
            if items and isinstance(items[0], dict):
                for key in ("predicted_power_kw", "demand_kw", "kwh", "value", "prediction"):
                    if key in items[0]:
                        values = [float(row[key]) for row in items]
                        break
            else:
                values = [float(x) for x in items]
        else:
            for key in ("predictions", "forecast_kw", "predicted_power_kw", "values", "output"):
                if isinstance(payload.get(key), list):
                    values = [float(x) for x in payload[key]]
                    break
    elif isinstance(payload, list):
        values = [float(x) for x in payload]

    if values is None or len(values) != 24:
        raise RuntimeError(f"Render model did not return 24 hourly predictions (got: {type(payload).__name__}).")

    arr = np.asarray(values, dtype=float)
    if arr.shape != (24,) or not np.isfinite(arr).all():
        raise RuntimeError("Render model returned non-finite prediction values.")

    return np.maximum(arr, 0.0)


def _call_render_model(last_hour_timestamp: str, previous_24_hours_kw: list[float], threshold_kw: float = 2.5) -> np.ndarray:
    """POST the 24-hour input profile to the hosted Render ML server (with 1 automatic retry)."""
    url = _get_render_url()
    timeout = float(os.getenv("RENDER_MODEL_TIMEOUT", "90"))
    payload = {
        "last_hour_timestamp": str(last_hour_timestamp),
        "previous_24_hours_kw": [float(v) for v in previous_24_hours_kw],
        "threshold_kw": float(threshold_kw),
    }

    last_error = None
    for attempt in range(2):
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                response = client.post(url, json=payload)

            # Render free tier may briefly return 502/503/504 while waking up — retry once
            if response.status_code in (502, 503, 504) and attempt == 0:
                time_module.sleep(2.0)
                continue

            if response.status_code >= 400:
                raise RuntimeError(f"Render model returned HTTP {response.status_code}: {response.text[:300]}")

            return _extract_24_predictions(response.json())

        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc
            if attempt == 0:
                time_module.sleep(2.0)
                continue
            raise RuntimeError(f"Could not reach Render model at {url}: {exc}") from exc

    raise RuntimeError(f"Could not reach Render model at {url}: {last_error}")


# ------------------------------------------------------------------------------
# Step 2: Historical Analogue Lookup (TiDB: historical_readings)
# ------------------------------------------------------------------------------

def _get_historical_input_for_date(selected_date: date) -> dict:
    """Pick the closest matching complete 24-hour December day from TiDB as ML input."""
    with get_engine().connect() as conn:
        rows = conn.execute(
            text("""
                SELECT reading_timestamp, consumption_kw, observed_minutes
                FROM historical_readings
                WHERE YEAR(reading_timestamp) < :year
                  AND MONTH(reading_timestamp) = 12
                ORDER BY reading_timestamp
            """),
            {"year": selected_date.year},
        ).mappings().all()

    if not rows:
        raise ValueError("No valid historical December profiles exist in historical_readings.")

    df = pd.DataFrame([dict(r) for r in rows])
    df["reading_timestamp"] = pd.to_datetime(df["reading_timestamp"], errors="coerce")
    df = df.dropna(subset=["reading_timestamp"])
    df["date"] = df["reading_timestamp"].dt.date
    df["hour"] = df["reading_timestamp"].dt.hour

    # Keep only complete 24-hour days (hours 0..23 with 60 observed minutes each)
    valid_days = {}
    for hist_date, group in df.groupby("date"):
        group = group.sort_values("reading_timestamp")
        timestamps = group["reading_timestamp"].tolist()

        if len(group) != 24 or group["hour"].tolist() != list(range(24)):
            continue
        if group["observed_minutes"].ne(60).any():
            continue
        if not all(timestamps[i + 1] - timestamps[i] == pd.Timedelta(hours=1) for i in range(23)):
            continue

        values = group["consumption_kw"].astype(float).tolist()
        if all(math.isfinite(v) and v >= 0 for v in values):
            valid_days[hist_date] = values

    if not valid_days:
        raise ValueError("No valid historical December profiles exist in historical_readings.")

    # Rank candidate days: same weekday first, then same weekend/weekday type, then closest day
    reference_date = selected_date - timedelta(days=1)
    ref_is_weekend = reference_date.weekday() >= 5
    candidates = []

    for hist_date, values in valid_days.items():
        if hist_date.weekday() == reference_date.weekday():
            priority, rule = 0, "Same weekday"
        elif (hist_date.weekday() >= 5) == ref_is_weekend:
            priority, rule = 1, "Same weekend/weekday category"
        else:
            priority, rule = 2, "Nearest complete December day"

        day_gap = abs(hist_date.day - reference_date.day)
        year_gap = abs(hist_date.year - reference_date.year)
        candidates.append(((priority, day_gap, year_gap), hist_date, values, rule))

    candidates.sort(key=lambda item: item[0])
    _, source_date, profile, matching_rule = candidates[0]

    last_hour_timestamp = datetime.combine(reference_date, time(23, 0)).strftime("%Y-%m-%d %H:%M")

    return {
        "values": profile,
        "last_hour_timestamp": last_hour_timestamp,
        "source_date": source_date.isoformat(),
        "matching_rule": matching_rule,
    }


# ------------------------------------------------------------------------------
# Step 3: French Calendar Classification & TiDB Holiday Adjustments
# ------------------------------------------------------------------------------

def _french_public_holidays(year: int) -> set[date]:
    """Calculate all fixed and Easter-based French national public holidays for a year."""
    # Standard Gregorian Easter formula (Meeus/Jones/Butcher)
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    easter = date(year, month, day)

    return {
        date(year, 1, 1),    # New Year's Day
        date(year, 5, 1),    # Labour Day
        date(year, 5, 8),    # Victory in Europe Day
        date(year, 7, 14),   # Bastille Day
        date(year, 8, 15),   # Assumption Day
        date(year, 11, 1),   # All Saints' Day
        date(year, 11, 11),  # Armistice Day
        date(year, 12, 25),  # Christmas Day
        easter + timedelta(days=1),   # Easter Monday
        easter + timedelta(days=39),  # Ascension Day
        easter + timedelta(days=50),  # Whit Monday
    }


def _classify_date(target_date: date) -> str:
    """Classify a date as PUBLIC_HOLIDAY, WEEKEND, or NORMAL_WORKING_DAY (France)."""
    if target_date in _french_public_holidays(target_date.year):
        return "PUBLIC_HOLIDAY"
    if target_date.weekday() >= 5:
        return "WEEKEND"
    return "NORMAL_WORKING_DAY"


def _load_adjustment_profile(category: str, month: int) -> tuple[np.ndarray, str]:
    """Load 24 hourly kW adjustments for WEEKEND or PUBLIC_HOLIDAY from TiDB."""
    with get_engine().connect() as conn:
        rows = conn.execute(
            text("""
                SELECT month_value AS month, hour_value AS hour, adjustment_kw, reliability
                FROM hourly_adjustments
                WHERE scenario_category = :cat
                ORDER BY month_value, hour_value
            """),
            {"cat": category},
        ).mappings().all()

    df = pd.DataFrame([dict(r) for r in rows])
    if df.empty:
        raise ValueError(f"No stored adjustment rows for {category} in hourly_adjustments.")

    # Prefer the specific month's profile if reliable; otherwise fall back to annual (month = 0)
    monthly = df[df["month"] == month].sort_values("hour")
    if len(monthly) == 24 and monthly["hour"].tolist() == list(range(24)) and monthly["reliability"].eq("SUFFICIENT").all():
        return monthly["adjustment_kw"].to_numpy(float), "MONTHLY"

    annual = df[df["month"] == 0].sort_values("hour")
    if len(annual) == 24 and annual["hour"].tolist() == list(range(24)) and annual["reliability"].eq("SUFFICIENT").all():
        return annual["adjustment_kw"].to_numpy(float), "ANNUAL_FALLBACK"

    raise ValueError(f"Insufficient reliable historical data for {category} in month {month}.")


# ------------------------------------------------------------------------------
# Step 4: Peak & Risk Calculation Helpers
# ------------------------------------------------------------------------------

def _metrics_24(values: np.ndarray) -> dict:
    peak_idx = int(np.argmax(values))
    return {
        "daily_energy_kwh": float(values.sum()),
        "peak_demand_kw": float(values[peak_idx]),
        "peak_hour": peak_idx,
    }


def _compare_curves(baseline: np.ndarray, scenario: np.ndarray) -> dict:
    b = _metrics_24(baseline)
    s = _metrics_24(scenario)
    diff_kwh = s["daily_energy_kwh"] - b["daily_energy_kwh"]
    diff_pct = None if b["daily_energy_kwh"] == 0 else (100 * diff_kwh / b["daily_energy_kwh"])

    return {
        "baseline": b,
        "scenario": s,
        "daily_energy_difference_kwh": diff_kwh,
        "daily_energy_difference_percent": diff_pct,
        "peak_demand_difference_kw": s["peak_demand_kw"] - b["peak_demand_kw"],
        "peak_hour_changed": b["peak_hour"] != s["peak_hour"],
    }


def _peak_risk(predictions: np.ndarray, last_hour_timestamp: str, threshold_kw: float) -> dict:
    peak_idx = int(np.argmax(predictions))
    peak_kw = float(predictions[peak_idx])
    last_dt = datetime.strptime(last_hour_timestamp, "%Y-%m-%d %H:%M")
    peak_time = (last_dt + timedelta(hours=peak_idx + 1)).strftime("%Y-%m-%d %H:%M")

    if peak_kw >= threshold_kw:
        risk = "HIGH"
    elif peak_kw >= threshold_kw * 0.8:
        risk = "MEDIUM"
    else:
        risk = "LOW"

    return {
        "peak_load": {
            "predicted_power_kw": round(peak_kw, 3),
            "peak_timestamp": peak_time,
        },
        "risk_assessment": {
            "risk_level": risk,
            "threshold_kw": threshold_kw,
            "medium_risk_threshold_kw": round(threshold_kw * 0.8, 3),
        },
    }


# ------------------------------------------------------------------------------
# API Routes
# ------------------------------------------------------------------------------

@router.get("/health")
def health():
    db_ok = False
    try:
        with get_engine().connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        db_ok = True
    except Exception:
        pass

    return {
        "status": "healthy",
        "model_source": "render",
        "render_model_url": _get_render_url(),
        "database_connected": db_ok,
    }


@router.post("/predict")
def predict(request: ForecastRequest):
    values = request.previous_24_hours_kw
    if len(values) != 24 or not np.isfinite(values).all() or any(v < 0 for v in values):
        raise HTTPException(400, "Provide exactly 24 valid, non-negative hourly readings.")

    try:
        last_dt = datetime.strptime(request.last_hour_timestamp, "%Y-%m-%d %H:%M")
    except ValueError:
        raise HTTPException(400, "Timestamp must look like 2007-01-01 23:00.")

    if last_dt.hour != 23 or last_dt.minute != 0:
        raise HTTPException(400, "The last input reading must be at 23:00.")

    try:
        pred = _call_render_model(request.last_hour_timestamp, values, request.threshold_kw)
    except Exception as exc:
        raise HTTPException(502, f"Render model prediction failed: {exc}") from exc

    risk_info = _peak_risk(pred, request.last_hour_timestamp, request.threshold_kw)

    return {
        "forecast": [
            {
                "timestamp": (last_dt + timedelta(hours=i + 1)).strftime("%Y-%m-%d %H:%M"),
                "predicted_power_kw": float(pred[i]),
            }
            for i in range(24)
        ],
        **risk_info,
    }


@router.post("/forecast-by-date")
def forecast_by_date(request: DateForecastRequest):
    """Fallback forecast: Render ML prediction only (without holiday scenario overlay)."""
    try:
        hist = _get_historical_input_for_date(request.selected_date)
        result = predict(
            ForecastRequest(
                last_hour_timestamp=hist["last_hour_timestamp"],
                previous_24_hours_kw=hist["values"],
                threshold_kw=request.threshold_kw,
            )
        )
        result["input_generation"] = {
            "selected_date": request.selected_date.isoformat(),
            "historical_source_date": hist["source_date"],
            "input_count": len(hist["values"]),
            "input_values_kw": hist["values"],
            "matching_rule": hist["matching_rule"],
            "generation_method": "Historical analogue",
        }
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Automatic forecast failed: {exc}") from exc


@router.post("/forecast-by-date-with-scenario")
def forecast_by_date_with_scenario(request: DateForecastRequest):
    """Main Calendar Forecast endpoint: Render ML baseline + French holiday/weekend scenario."""
    try:
        hist = _get_historical_input_for_date(request.selected_date)
        baseline = _call_render_model(hist["last_hour_timestamp"], hist["values"], request.threshold_kw)
        category = _classify_date(request.selected_date)

        # Apply historical holiday/weekend adjustment if applicable
        scenario = baseline.copy()
        extra = {"warning": "Normal working day: no day-type adjustment applied."}

        if category in ("WEEKEND", "PUBLIC_HOLIDAY"):
            adjustments, source = _load_adjustment_profile(category, request.selected_date.month)
            scenario = np.maximum(0.0, baseline + adjustments)
            extra = {
                "profile_source": source,
                "source_analysis_run_id": None,
                "warning": "Historical scenario estimate.",
            }

        return {
            "forecast_date": request.selected_date.isoformat(),
            "day_category": category,
            "holiday_calendar": "FR",
            "baseline_kw": baseline.tolist(),
            "scenario_kw": scenario.tolist(),
            "baseline_metrics": _metrics_24(baseline),
            "comparison": _compare_curves(baseline, scenario),
            "baseline_peak_risk": _peak_risk(baseline, hist["last_hour_timestamp"], request.threshold_kw),
            "scenario_peak_risk": _peak_risk(scenario, hist["last_hour_timestamp"], request.threshold_kw),
            "input_generation": {
                "selected_date": request.selected_date.isoformat(),
                "historical_source_date": hist["source_date"],
                "input_count": len(hist["values"]),
                "input_values_kw": hist["values"],
                "matching_rule": hist["matching_rule"],
                "generation_method": "Historical analogue",
            },
            **extra,
        }
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, f"Combined forecast service unavailable: {exc}") from exc
