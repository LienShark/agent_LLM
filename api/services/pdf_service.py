"""PDF export service."""

from fastapi import HTTPException
from fastapi.responses import Response

from api.schemas import GuidelinePdfRequest


# 驗證行程資料並在需要時產生旅遊指南 PDF 回應。
async def export_guideline_pdf_response(request: GuidelinePdfRequest) -> Response:
    if not isinstance(request.plan, dict) or not request.plan.get("itinerary"):
        raise HTTPException(status_code=400, detail="請先提供已產生的行程內容")
    try:
        from planner.travel_guideline_pdf import build_travel_guideline_pdf

        pdf_bytes = build_travel_guideline_pdf(request.plan, user_query=request.query)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"PDF 產生失敗：{exc}") from exc
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="travel-guideline.pdf"'},
    )
