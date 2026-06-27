"""PDF export routes."""

from fastapi import APIRouter
from fastapi.responses import Response

from api.schemas import GuidelinePdfRequest
from api.services.pdf_service import export_guideline_pdf_response

router = APIRouter()


@router.post("/api/export_guideline_pdf", response_class=Response)
# 接收目前行程資料，交給 PDF service 匯出旅遊指南 PDF。
async def export_guideline_pdf(request: GuidelinePdfRequest):
    return await export_guideline_pdf_response(request)
