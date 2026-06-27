"""Lightweight chat companion routes."""

from fastapi import APIRouter

from api.schemas import ChatCompanionRequest, ChatCompanionResponse
from api.services.companion_service import chat_companion_response

router = APIRouter()


@router.post("/api/chat_companion", response_model=ChatCompanionResponse)
# 接收主對話訊息，回傳不改行程的輕量陪跑回覆。
async def chat_companion(request: ChatCompanionRequest):
    return await chat_companion_response(request)
