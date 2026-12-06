"""
Monthly Usage & Regional Comparison API
---------------------------------------
1. GET /monthly/december  -> Returns 31 daily kWh totals for December 2026
                             (used by Bill Calculator, Regional Comparison,
                             and Supplier Comparison).
2. GET /regional/averages -> Returns average monthly kWh for French regions
                             and the France national average.
"""

from datetime import datetime, timedelta
from math import isfinite

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from backend.db import get_engine


router = APIRouter()

DEC_START = datetime(2026, 12, 1)
DEC_END = datetime(2027, 1, 1)


# ------------------------------------------------------------------------------
# Route 1: December 2026 Daily Consumption
# ------------------------------------------------------------------------------

@router.get("/monthly/december")
def get_december_usage(completed: int = Query(ge=0, le=31)):
    """Load all 744 hourly December readings from TiDB and group them into 31 daily totals."""
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT reading_hour, kwh, is_demo
                    FROM household_readings
                    WHERE reading_hour >= :start AND reading_hour < :end
                    ORDER BY reading_hour
                """),
                {"start": DEC_START, "end": DEC_END},
            ).fetchall()
    except Exception as exc:
        raise HTTPException(503, "Cannot read household_readings from TiDB.") from exc

    # Verify we have all 744 consecutive hours (31 days x 24 hours)
    expected_hours_ok = (
        len(rows) == 744
        and all(row[0] == DEC_START + timedelta(hours=i) for i, row in enumerate(rows))
    )
    if not expected_hours_ok:
        raise HTTPException(409, "Incomplete December 2026 hourly readings in household_readings.")

    hourly_kwh = [float(row[1]) for row in rows]
    if any(not isfinite(v) or v < 0 for v in hourly_kwh):
        raise HTTPException(409, "Invalid household reading in household_readings.")

    # Sum every 24 hourly values into 1 daily total (31 days total)
    daily_totals = [sum(hourly_kwh[i : i + 24]) for i in range(0, 744, 24)]
    is_demo = any(bool(row[2]) for row in rows)

    return {"demo": is_demo, "days": daily_totals}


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
