"""從自然語句抽粗標籤，供檢索文字加權與未來小型分類器當 pseudo-label。"""
from __future__ import annotations

from typing import List, Tuple

# (標籤, 關鍵字列表)
_TAG_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("親子", ("親子", "小孩", "兒童", "寶寶", "幼兒", "帶孩", "kids")),
    ("長輩", ("長輩", "父母", "老人家", "銀髮", "慢節奏")),
    ("美食", ("美食", "餐廳", "小吃", "夜市", "米其林", "甜點", "咖啡")),
    ("自然", ("自然", "國家公園", "步道", "登山", "海邊", "沙灘", "湖")),
    ("文化", ("博物館", "美術館", "古蹟", "寺廟", "文化", "歷史")),
    ("購物", ("購物", "百貨", "Outlet", "商圈", "伴手禮")),
    ("夜景", ("夜景", "夜色", "展望", "塔", "摩天")),
    ("溫泉", ("溫泉", "泡湯")),
    ("鐵道", ("鐵道", "火車", "高鐵", "台鐵")),
]


def infer_heuristic_tags(text: str) -> List[str]:
    if not text:
        return []
    out: List[str] = []
    for tag, kws in _TAG_RULES:
        if any(k in text for k in kws):
            out.append(tag)
    return out


def tags_to_space_separated(text: str) -> str:
    return " ".join(infer_heuristic_tags(text))
