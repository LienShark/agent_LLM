"""Revision-proposal routes."""

from fastapi import APIRouter

from api.schemas import TripAdjustRequest, TripAdjustResponse
from api.services.revision_service import trip_adjust_response

router = APIRouter()


@router.post("/api/trip_adjust", response_model=TripAdjustResponse)
# 接收自然語言修改需求，回傳需使用者確認的 revision proposal。
async def trip_adjust(request: TripAdjustRequest):
    return await trip_adjust_response(request)
