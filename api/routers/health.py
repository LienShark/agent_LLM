"""Health-check routes."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/api/health")
# 回傳後端服務是否可用，給前端或監控做健康檢查。
async def health_check():
    return {"status": "ok"}
