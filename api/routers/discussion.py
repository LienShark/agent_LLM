"""Legacy itinerary discussion routes."""

from fastapi import APIRouter

from api.schemas import (
    DiscussGlobalRequest,
    DiscussRequest,
    DiscussResponse,
    RegenerateFollowingRequest,
    RegenerateFollowingResponse,
)
from api.services.discussion_service import (
    discuss_day_response,
    discuss_global_response,
    regenerate_following_response,
)

router = APIRouter()


@router.post("/api/discuss", response_model=DiscussResponse)
# 處理單日討論或帶完整行程的跨日調整，屬於舊版直接改表流程。
async def discuss_day(request: DiscussRequest):
    return await discuss_day_response(request)


@router.post("/api/discuss_global", response_model=DiscussResponse)
# 處理整份行程的大方向調整，回傳可能被直接套用的更新天數。
async def discuss_global(request: DiscussGlobalRequest):
    return await discuss_global_response(request)


@router.post("/api/regenerate_following", response_model=RegenerateFollowingResponse)
# 依指定天數之後的語意，重新產生後續行程。
async def regenerate_following(request: RegenerateFollowingRequest):
    return await regenerate_following_response(request)
