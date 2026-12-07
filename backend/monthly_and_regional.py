"""
Monthly Usage & Regional Comparison API
---------------------------------------
1. GET /monthly/december  -> Returns 31 daily kWh totals for December 2026:
                             - Completed days (1..completed) come from TiDB `household_readings`.
                             - Remaining days (completed+1..31) are predicted by the hosted
                               Render ML model via `calendar_forecast.forecast_by_date`.
                             (Used by Bill Calculator, Regional Comparison, and Supplier Comparison.)
2. GET /regional/averages -> Returns average monthly kWh for French regions
                             and the France national average from TiDB.
"""

from datetime import date, datetime, timedelta
from functools import lru_cache
from math import isfinite

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from backend.calendar_forecast import DateForecastRequest, forecast_by_date
from backend.db import get_engine


router = APIRouter()

DEC_START = datetime(2026, 12, 1)


@lru_cache(maxsize=31)
def _predict_december_day(day: int) -> float:
    """Predict total kWh for a single December 2026 day using the hosted Render ML model."""
    result = forecast_by_date(DateForecastRequest(selected_date=date(2026, 12, day)))
    rows = result.get("forecast", [])
    if len(rows) != 24:
        raise HTTPException(503, f"Incomplete 24-hour ML forecast for 2026-12-{day:02d}.")
    values = [float(row["predicted_power_kw"]) for row in rows]
    if any(not isfinite(v) or v < 0 for v in values):
        raise HTTPException(503, f"Invalid ML forecast values for 2026-12-{day:02d}.")
    return sum(values)


def _load_completed_readings(completed: int) -> tuple[list[float], bool]:
    """Load hourly readings for completed December days (1..completed) from TiDB."""
    if completed <= 0:
        return [], False

    end_dt = DEC_START + timedelta(days=completed)
    expected_hours = 24 * completed

    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT reading_hour, kwh, is_demo
                    FROM household_readings
                    WHERE reading_hour >= :start AND reading_hour < :end
                    ORDER BY reading_hour
                """),
                {"start": DEC_START, "end": end_dt},
            ).fetchall()
    except Exception as exc:
        raise HTTPException(503, "Cannot read household_readings from TiDB.") from exc

    expected_hours_ok = (
        len(rows) == expected_hours
        and all(row[0] == DEC_START + timedelta(hours=i) for i, row in enumerate(rows))
    )
    if not expected_hours_ok:
        raise HTTPException(
            409,
            "Missing hourly readings for completed December 2026 days in household_readings.",
        )

    hourly_kwh = [float(row[1]) for row in rows]
    if any(not isfinite(v) or v < 0 for v in hourly_kwh):
        raise HTTPException(409, "Invalid household reading in household_readings.")

    daily_totals = [sum(hourly_kwh[i : i + 24]) for i in range(0, expected_hours, 24)]
    is_demo = any(bool(row[2]) for row in rows)
    return daily_totals, is_demo


# ------------------------------------------------------------------------------
# Route 1: December 2026 Daily Consumption (TiDB recorded + Render ML forecast)
# ------------------------------------------------------------------------------

@router.get("/monthly/december")
def get_december_usage(completed: int = Query(ge=0, le=31)):
    """Return 31 daily kWh totals: TiDB readings for completed days + Render ML predictions for the rest."""
    recorded_days, is_demo = _load_completed_readings(completed)
    predicted_days = [_predict_december_day(day) for day in range(completed + 1, 32)]
    return {"demo": is_demo, "days": recorded_days + predicted_days}


# ------------------------------------------------------------------------------
# Route 2: French Regional Monthly Averages
# ------------------------------------------------------------------------------

@router.get("/regional/averages")
def get_regional_averages():
    """Fetch average monthly kWh for each French region from TiDB."""
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT region_name, average_monthly_kwh, data_year
                    FROM regional_averages
                    ORDER BY region_name
                """)
            ).fetchall()
    except Exception as exc:
        raise HTTPException(503, "Cannot read regional_averages from TiDB.") from exc

    if not rows:
        raise HTTPException(503, "No regional averages found in TiDB.")

    return {
        "data_source": "tidb",
        "averages": {str(row[0]): float(row[1]) for row in rows},
        "regions": [
            {
                "region_name": str(row[0]),
                "average_monthly_kwh": float(row[1]),
                "data_year": int(row[2]),
            }
            for row in rows
        ],
    }
