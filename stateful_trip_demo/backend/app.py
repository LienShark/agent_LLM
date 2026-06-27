"""FastAPI app for the isolated state-driven planner demo."""

from __future__ import annotations

import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

if __package__ in {None, ""}:
    sys.path.append(str(Path(__file__).resolve().parents[2]))

from stateful_trip_demo.backend.agents import run_stateful_demo_pipeline
from stateful_trip_demo.backend.models import DemoPlanRequest, DemoPlanResponse

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_INDEX = ROOT / "frontend" / "index.html"

app = FastAPI(title="Stateful Trip Planner Demo")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def index():
    return FileResponse(FRONTEND_INDEX)


@app.get("/api/demo/health")
async def health():
    return {"status": "ok", "app": "stateful_trip_demo"}


@app.post("/api/demo/plan", response_model=DemoPlanResponse)
async def plan(request: DemoPlanRequest):
    if not request.query.strip():
        return DemoPlanResponse(
            status="error",
            state={"user_query": request.query},
            message="請輸入旅遊需求。",
        )
    try:
        state = run_stateful_demo_pipeline(
            request.query.strip(),
            model=request.model,
            auto_repair=request.auto_repair,
        )
        return DemoPlanResponse(status="ok", state=state)
    except Exception as exc:
        return DemoPlanResponse(
            status="error",
            state={"user_query": request.query},
            message=f"{type(exc).__name__}: {exc}",
        )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8010)
