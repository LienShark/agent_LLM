"""Lodging routes."""

from fastapi import APIRouter

from api.schemas import PlanLodgingRequest, PlanLodgingResponse
from api.services.lodging_service import plan_lodging_after_finalize_response

router = APIRouter()


@router.post("/api/plan_lodging", response_model=PlanLodgingResponse)
# 接收已定稿行程，交給 lodging service 規劃住宿方案。
async def plan_lodging_after_finalize(request: PlanLodgingRequest):
    return await plan_lodging_after_finalize_response(request)
