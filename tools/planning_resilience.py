"""
旅遊規劃 API 的錯誤處理：友善中文訊息、可重試錯誤判斷、訂票連結、可選 query 改寫。
"""
from __future__ import annotations

import os
import re
import random
from typing import Any, Dict, Optional


def booking_resources_footer_zh() -> str:
    """使用者可自行比價的常用連結（繁中說明）。"""
    return (
        "── 可自行比價／訂位 ──\n"
        "• Google Flights：https://www.google.com/travel/flights\n"
        "• Skyscanner（台灣）：https://www.skyscanner.com.tw/\n"
        "• Trip.com（台灣）：https://tw.trip.com/\n"
        "• Booking.com：https://www.booking.com/\n"
        "• Agoda：https://www.agoda.com/zh-tw/\n"
        "• Expedia：https://www.expedia.com/\n"
        "若 AI 暫時無法完成，可先依上方連結鎖定機票與飯店，再回到本頁用「僅景點／不查飯店」等選項產生行程草稿。"
    )


def _truncate(s: str, n: int = 220) -> str:
    s = (s or "").strip()
    if len(s) <= n:
        return s
    return s[: n - 3] + "…"


def classify_planning_exception(exc: BaseException) -> Dict[str, Any]:
    """
    回傳：
      user_message: 給終端使用者的繁中文說明（不含長 JSON）
      should_retry: 是否值得自動重試（退避後再跑同一管線）
      sleep_seconds: 建議等待秒數（僅在 should_retry 時有意義）
      allow_llm_rewrite: 是否可再耗一次小模型改寫需求（額度用盡時為 False）
    """
    raw = str(exc)
    low = raw.lower()

    if "insufficient_quota" in low or ("billing" in low and "quota" in low):
        return {
            "user_message": (
                "目前 AI 帳戶額度不足或尚未開通付費方案，無法完成自動規劃。\n"
                "請至 OpenAI 後台檢查方案與帳單；修正後再試一次即可。"
            ),
            "should_retry": False,
            "sleep_seconds": 0,
            "allow_llm_rewrite": False,
        }

    if "invalid_api_key" in low or "incorrect api key" in low:
        return {
            "user_message": "API 金鑰無效或未設定，請檢查環境變數 OPENAI_API_KEY。",
            "should_retry": False,
            "sleep_seconds": 0,
            "allow_llm_rewrite": False,
        }

    if "rate_limit" in low or "429" in raw or "too many requests" in low:
        ra = _parse_retry_after_seconds(raw)
        return {
            "user_message": "目前 AI 服務流量較高，系統會自動稍候再重試。",
            "should_retry": True,
            "sleep_seconds": ra if ra is not None else min(25, 4 + random.randint(0, 4)),
            "allow_llm_rewrite": True,
        }

    if "timeout" in low or "timed out" in low or "connection" in low or "temporarily" in low:
        return {
            "user_message": "連線逾時或服務暫時無法回應，系統會自動重試。",
            "should_retry": True,
            "sleep_seconds": min(20, 2 + random.randint(0, 3)),
            "allow_llm_rewrite": True,
        }

    if "context_length_exceeded" in low or "maximum context" in low:
        return {
            "user_message": "這次需求或搜尋結果過長，超過模型上限。請縮短描述或改選較短天數後再試。",
            "should_retry": False,
            "sleep_seconds": 0,
            "allow_llm_rewrite": True,
        }

    # 預設：不暴露長串 JSON／堆疊
    snippet = _truncate(re.sub(r"\s+", " ", raw), 180)
    return {
        "user_message": (
            "規劃過程發生未預期的錯誤，系統會視情況自動重試。\n"
            f"（摘要：{snippet if snippet else type(exc).__name__}）"
        ),
        "should_retry": True,
        "sleep_seconds": min(12, 2 + random.randint(0, 2)),
        "allow_llm_rewrite": True,
    }


def _parse_retry_after_seconds(text: str) -> Optional[int]:
    m = re.search(r"try again in\s+([0-9.]+)s", text, re.I)
    if m:
        try:
            return int(float(m.group(1))) + 1
        except ValueError:
            return None
    m2 = re.search(r"retry[_-]?after[:\s]+([0-9]+)", text, re.I)
    if m2:
        try:
            return int(m2.group(1))
        except ValueError:
            return None
    return None


def static_query_relaxation_suffix(attempt_index: int) -> str:
    """
    attempt_index: 第幾次「重試」（1 = 第一次重試，在第二次呼叫時傳入）
    以規則補強 human 訊息，不依賴額外 LLM。
    """
    hints = [
        "\n\n【系統提示】請用明確的「城市名」與「YYYY-MM-DD」未來日期產生工具計畫；若該航線常無報價，可改用相近週間日期。",
        "\n\n【系統提示】請以「能搜到結果」為優先：機票／飯店日期可在同月份內微調；仍須遵守使用者選項中的國內外與是否查飯店。",
        "\n\n【系統提示】若即時報價仍難取得，請仍產出景點搜尋步驟並盡量讓後續能以景點完成行程草稿（不要留空計畫）。",
    ]
    if attempt_index <= 0:
        return ""
    return hints[min(attempt_index - 1, len(hints) - 1)]


def maybe_rewrite_query_with_mini(
    api_key: str,
    original_query: str,
    failure_hint: str,
    model: str = "gpt-4o-mini",
) -> Optional[str]:
    """
    以便宜模型將需求改寫成較利於工具檢索的一句話；失敗則回傳 None。
    failure_hint 可為前次錯誤摘要或 final_itinerary 的 error 字串。
    """
    if os.getenv("PLAN_USE_LLM_QUERY_REWRITE", "1").strip().lower() in ("0", "false", "no"):
        return None
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        hint = _truncate(failure_hint, 400)
        msg = (
            "你是旅遊搜尋助理。將使用者的自由行需求改寫成「一句」繁體中文，"
            "必須保留：目的地城市、大約天數或夜數、大概月份或西元年、興趣關鍵字。\n"
            "不要加引號或解釋，不要 markdown。\n\n"
            f"使用者原句：{original_query.strip()}\n\n"
            f"前一次失敗或缺資料摘要：{hint or '（無）'}\n\n"
            "只輸出改寫後的一句話。"
        )
        r = client.chat.completions.create(
            model=model,
            max_tokens=180,
            temperature=0.2,
            messages=[{"role": "user", "content": msg}],
        )
        out = (r.choices[0].message.content or "").strip()
        out = out.replace("\n", " ").strip()
        if len(out) < 4:
            return None
        return out
    except Exception:
        return None


def compose_error_response_message(
    headline: str,
    include_booking_links: bool = True,
) -> str:
    parts = [headline.strip()]
    if include_booking_links:
        parts.append(booking_resources_footer_zh())
    return "\n\n".join(parts)


def should_retry_final_itinerary_error(err_msg: str) -> bool:
    """商業邏輯上的失敗（找不到航班飯店組合）是否值得再試。"""
    if not err_msg:
        return False
    if "找不到有效的航班和飯店組合" in err_msg:
        return True
    return False
