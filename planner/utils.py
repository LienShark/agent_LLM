import re
import os
from datetime import datetime
from typing import List
from dotenv import load_dotenv
from openai import OpenAI
load_dotenv()  # Load environment variables from .env file


def extract_destination_from_query(query: str) -> str:
    """
    Use OpenAI API to extract the destination from the user's query.
    """
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    prompt = f"從接下來輸入的query中找出使用者真的想去的旅行目的地: '{query}'. 如果無法找到, 請return an empty string."
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "你是一個專為旅遊而生的文意理解器，請從使用者的query中找出他們想去的旅行目的地。"},
            {"role": "user", "content": prompt}
        ],
        max_tokens=50
    )
    destination = response.choices[0].message.content.strip()
    print(f"=====================================================================")
    print(f"Extracted destination from query '{query}': '{destination}'")
    print(f"=====================================================================")
    return destination

def normalize_planner_tool_name(raw: str) -> str:
    """
    Normalize occasional tool-call namespaces emitted by LLM tool binding.
    """
    name = (raw or "").strip()
    if name.startswith("functions."):
        name = name[len("functions.") :]
    known = ("search_flights", "search_hotels", "search_attractions", "search_attractions_v2")
    if "." in name:
        tail = name.rsplit(".", 1)[-1]
        if tail in known:
            name = tail
    return name


def nights_from_hotel_params(checkin_date: str, checkout_date: str, default: int = 4) -> int:
    if not checkin_date or not checkout_date:
        return default
    try:
        n = (datetime.strptime(checkout_date, "%Y-%m-%d") - datetime.strptime(checkin_date, "%Y-%m-%d")).days
        if n <= 0:
            return default
        return n
    except ValueError:
        return default


def is_valid_date_string(date_str: str) -> bool:
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def extract_title_from_activity(activity: str) -> str:
    if not isinstance(activity, str):
        return ""
    text = re.sub(r"^•\s*", "", activity).strip()
    text = re.sub(r"^(上午|中午|下午|傍晚|晚上|早餐|午餐|晚餐|早上)\s*\d{0,2}:?\d{0,2}\s*", "", text)
    text = re.sub(
        r"(?i)^(morning|noon|afternoon|evening|night)\s*[:：]?\s*\d{0,2}:?\d{0,2}\s*",
        "",
        text,
    )
    text = re.sub(r"^[^：:]*[：:]\s*", "", text)
    text = re.sub(r"（.*?）", "", text).strip()
    return text


# def extract_destination_from_query(query: str) -> str:
#     q = query or ""
#     if re.search(r"(?i)\bsingapore\b", q) or "星洲" in q or "星國" in q or "獅城" in q:
#         return "新加坡"
#     if "新加波" in q:
#         return "新加坡"
#     if "北海道" in q:
#         return "北海道"
#     cities = [
#         "台北", "新北", "桃園", "台中", "臺中", "台南", "臺南", "高雄", "基隆", "新竹", "嘉義",
#         "花蓮", "台東", "澎湖", "金門", "馬祖",
#         "東京", "大阪", "京都", "奈良", "神戶", "仙台", "沖繩", "福岡", "札幌", "名古屋", "首爾", "首尔", "香港", "新加坡", "曼谷", "釜山",
#     ]
#     for city in cities:
#         if city in q:
#             return city.replace("臺", "台")
#     if "台灣" in q:
#         return "台北"
#     return ""


def looks_like_domestic_taiwan_trip(query: str) -> bool:
    """
    Best-effort guard for callers/tests that forget to set trip_scope=domestic.

    It intentionally avoids classifying airport-to-foreign-city queries as
    domestic just because they mention 台北/桃園 as the departure city.
    """
    q = query or ""
    domestic_markers = ("國內", "台灣", "臺灣", "不要搭飛機", "不搭飛機", "不查機票", "自行開車", "自行駕駛", "自駕")
    if any(k in q for k in domestic_markers):
        return True

    taiwan_cities = (
        "台北", "新北", "桃園", "新竹", "苗栗", "台中", "臺中", "彰化", "南投", "雲林",
        "嘉義", "台南", "臺南", "高雄", "屏東", "宜蘭", "花蓮", "台東", "臺東",
        "澎湖", "金門", "馬祖", "基隆",
    )
    foreign_markers = (
        "日本", "東京", "大阪", "京都", "奈良", "神戶", "仙台", "沖繩", "福岡", "札幌", "名古屋",
        "韓國", "首爾", "首尔", "釜山", "香港", "新加坡", "曼谷", "泰國",
        "越南", "峴港", "胡志明", "河內", "美國", "歐洲", "紐約",
    )
    has_taiwan_city = any(c in q for c in taiwan_cities)
    has_foreign = any(c in q for c in foreign_markers)
    return has_taiwan_city and not has_foreign


def strip_flight_steps(plan: List[str]) -> List[str]:
    return [s for s in plan if "search_flights" not in s and "functions.search_flights" not in s]


def has_tool_step(plan: List[str], tool_name: str) -> bool:
    return any(tool_name in s for s in plan)


def content_lines_to_activities(content: str) -> List[str]:
    out: List[str] = []
    for line in (content or "").split("\n"):
        s = line.strip()
        if s:
            out.append(s)
    return out
