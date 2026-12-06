"""
WattWise Main Server
--------------------
Run this file to start the entire website and all backend APIs:
    python -m uvicorn server:app --port 8000

Then open: http://localhost:8000

Routes connected here:
  /                                 -> Frontend website (HTML, CSS, JS)
  /health                           -> Server, ML, and database health check
  /predict, /forecast-by-date,
  /forecast-by-date-with-scenario   -> Calendar Forecast + Render ML server
  /monthly/december                 -> December 2026 daily usage (TiDB)
  /regional/averages                -> French regional usage averages (TiDB)
  /peak/...                         -> Peak Butterfly appliance scheduler (TiDB)
  /suppliers/...                    -> Electricity supplier comparison (TiDB)
"""

from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.calendar_forecast import router as calendar_router
from backend.monthly_and_regional import router as monthly_regional_router
from backend.peak_butterfly import router as peak_router
from backend.suppliers import router as suppliers_router


# Create the single FastAPI app that powers everything
app = FastAPI(title="WattWise", version="2.2")

# Allow frontend browser requests from any origin during local dev or hosting
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# Tell the browser not to cache HTML, JS, or CSS files so edits show up immediately
@app.middleware("http")
async def disable_frontend_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-store"
    return response


# Plug in each feature's API routes
app.include_router(calendar_router)
app.include_router(monthly_regional_router)
app.include_router(peak_router, prefix="/peak")
app.include_router(suppliers_router, prefix="/suppliers")


# Serve the frontend folder at "/" LAST so API routes always match first
FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
