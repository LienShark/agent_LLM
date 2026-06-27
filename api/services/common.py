"""Shared helpers for API services."""

import re
from typing import Any, Optional


# 將活動列表統一轉成每日行程 content 使用的「• 」條列文字。
def activities_to_day_content(activities: list[Any]) -> str:
    lines: list[str] = []
    for activity in activities:
        text = str(activity).strip()
        if not text:
            continue
        lines.append(text if text.startswith("•") else f"• {text}")
    return "\n".join(lines)


# 從 API 回傳的價格欄位中安全抽出 float，支援數字與含逗號的文字價格。
def safe_float_price(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)):
        try:
            parsed = float(value)
            return parsed if parsed == parsed else None
        except Exception:
            return None
    if isinstance(value, str):
        match = re.search(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)", value.replace(" ", ""))
        if match:
            try:
                return float(match.group(1).replace(",", ""))
            except Exception:
                return None
    return None
