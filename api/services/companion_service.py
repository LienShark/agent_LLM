"""Lightweight chat companion service."""

import os

from api.schemas import ChatCompanionRequest, ChatCompanionResponse


# 產生主對話用的短回覆，只陪跑與確認狀態，不修改正式行程。
async def chat_companion_response(request: ChatCompanionRequest) -> ChatCompanionResponse:
    """輕量對話代理：短回覆主對話，不直接改行程。"""
    import openai

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return ChatCompanionResponse(reply="收到，我先幫你整理需求。")

    client = openai.OpenAI(api_key=api_key)
    query = (request.query or "").strip()
    itinerary = request.itinerary or []
    day_count = len(itinerary)
    itinerary_head = ", ".join(f"Day {day.day}:{day.title}" for day in itinerary[:4]) if itinerary else "尚無行程"
    history = request.history[-8:] if isinstance(request.history, list) else []
    history_text = "\n".join(f"{item.role}: {item.text}" for item in history if item.text)

    prompt = f"""你是旅遊規劃流程中的「對話陪跑小助手」。
任務：只用 1~2 句繁體中文短回覆，語氣像 ChatGPT 的即時回應，告知你正在處理、或確認下一步。
限制：
- 不要輸出長篇建議，不要重述完整行程。
- 不要直接改行程內容；你只是主對話回覆層。
- 盡量包含「正在幫你處理／查詢／調整」的語意。

已知上下文：
- 原始需求：{query or "（未提供）"}
- 行程天數：{day_count}
- 行程摘要：{itinerary_head}
- 最近主對話：
{history_text if history_text else "（無）"}

使用者最新訊息：{request.message}
"""
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=120,
        )
        text = (response.choices[0].message.content or "").strip()
        return ChatCompanionResponse(reply=text or "收到，我正在幫你處理這個調整。")
    except Exception:
        return ChatCompanionResponse(reply="收到，我正在幫你處理這個調整。")
