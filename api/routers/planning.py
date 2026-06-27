"""Initial trip-planning routes."""

from fastapi import APIRouter

from api.schemas import PlanRequest, PlanResponse
from api.services.planning_service import plan_trip_response

router = APIRouter()


@router.post("/api/plan", response_model=PlanResponse)
# 接收初始旅遊需求，交給 planning service 產生第一版行程。
async def plan_trip(request: PlanRequest):
    return await plan_trip_response(request)
