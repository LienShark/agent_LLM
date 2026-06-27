"""Manual attraction routes."""

from fastapi import APIRouter

from api.schemas import ManualAttractionRequest, ManualAttractionResponse
from api.services.manual_attraction_service import manual_attraction_response

router = APIRouter()


@router.post("/api/manual_attraction", response_model=ManualAttractionResponse)
# 接收手動新增景點名稱，回傳補過 Google Maps metadata 的活動資料。
async def manual_attraction(request: ManualAttractionRequest):
    return await manual_attraction_response(request)
