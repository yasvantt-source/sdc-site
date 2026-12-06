"""
Supplier Comparison API  (mounted at /suppliers)
------------------------------------------------
Reads French electricity supplier tariffs from the TiDB `suppliers` table,
calculates each supplier's estimated monthly bill for the user's consumption:
    Monthly Bill = (monthly_kwh * price_per_kwh) + monthly_subscription
and sorts them from cheapest to most expensive.
"""

import math
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from backend.db import get_engine


router = APIRouter()


class SupplierComparisonRequest(BaseModel):
    monthly_consumption_kwh: float = Field(ge=0)

    @field_validator("monthly_consumption_kwh")
    @classmethod
    def check_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("monthly_consumption_kwh must be a finite number.")
        return value


# ------------------------------------------------------------------------------
# Database & Calculation Helpers
# ------------------------------------------------------------------------------

def _load_suppliers_from_db() -> list[dict]:
    """Fetch all supplier pricing rows from TiDB and validate them."""
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(
                text("""
                    SELECT supplier_name, major_energy_source, monthly_subscription, price_per_kwh
                    FROM suppliers
                    ORDER BY supplier_id
                """)
            ).fetchall()
    except Exception as exc:
        raise HTTPException(503, f"Supplier pricing data unavailable from TiDB: {exc}") from exc

    suppliers = []
    for index, row in enumerate(rows, start=1):
        name = str(row[0]).strip()
        source = str(row[1]).strip()
        subscription = float(row[2])
        price_per_kwh = float(row[3])

        valid = (
            bool(name)
            and bool(source)
            and math.isfinite(subscription) and subscription >= 0
            and math.isfinite(price_per_kwh) and price_per_kwh >= 0
        )
        if not valid:
            raise HTTPException(503, f"Supplier row {index} contains invalid tariff data.")

        suppliers.append({
            "supplier_name": name,
            "major_energy_source": source,
            "monthly_subscription": subscription,
            "price_per_kwh": price_per_kwh,
        })

    if not suppliers:
        raise HTTPException(503, "No supplier records found in TiDB.")

    return suppliers


def _build_comparison(monthly_kwh: float) -> dict:
    """Compute estimated monthly bills for all suppliers and sort lowest first."""
    if not math.isfinite(monthly_kwh) or monthly_kwh < 0:
        raise HTTPException(422, "Monthly consumption must be a finite number >= 0.")

    suppliers = _load_suppliers_from_db()

    ranked = []
    for s in suppliers:
        energy_cost = monthly_kwh * s["price_per_kwh"]
        total_bill = energy_cost + s["monthly_subscription"]

        ranked.append((
            total_bill,
            s["supplier_name"].lower(),
            {
                "supplier_name": s["supplier_name"],
                "major_energy_source": s["major_energy_source"],
                "monthly_subscription": round(s["monthly_subscription"], 2),
                "price_per_kwh": round(s["price_per_kwh"], 4),
                "energy_cost": round(energy_cost, 2),
                "estimated_monthly_bill": round(total_bill, 2),
            },
        ))

    # Sort by lowest total bill first (tie-break alphabetically by supplier name)
    ranked.sort(key=lambda entry: (entry[0], entry[1]))
    sorted_suppliers = [entry[2] for entry in ranked]

    return {
        "monthly_consumption_kwh": round(monthly_kwh, 2),
        "currency": "EUR",
        "data_source": "tidb",
        "supplier_count": len(sorted_suppliers),
        "cheapest_supplier": sorted_suppliers[0]["supplier_name"] if sorted_suppliers else None,
        "suppliers": sorted_suppliers,
    }


# ------------------------------------------------------------------------------
# API Routes
# ------------------------------------------------------------------------------

@router.get("/health")
def health():
    suppliers = _load_suppliers_from_db()
    return {
        "status": "running",
        "data_source": "tidb",
        "supplier_count": len(suppliers),
    }


@router.get("/list")
def list_suppliers():
    suppliers = _load_suppliers_from_db()
    return {
        "data_source": "tidb",
        "supplier_count": len(suppliers),
        "suppliers": suppliers,
    }


@router.get("/compare")
def compare_get(monthly_kwh: float = Query(..., ge=0)):
    return _build_comparison(monthly_kwh)


@router.post("/compare")
def compare_post(request: SupplierComparisonRequest):
    return _build_comparison(request.monthly_consumption_kwh)
