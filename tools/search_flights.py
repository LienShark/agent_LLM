import os
import json
import re
import requests
from datetime import date
from typing import Any, Optional
from dateutil.parser import parse
from serpapi.google_search import GoogleSearch
from langchain.tools import tool
from pydantic import BaseModel, Field
from dotenv import load_dotenv
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MIN_DAYS_FROM_TODAY = 1 


def _duration_to_minutes(dur) -> int:
    """將 API 的 duration（可能是分鐘數或 "5h 30m" 字串）轉成分鐘數，供排序用。"""
    if dur is None:
        return 999999
    if isinstance(dur, (int, float)):
        return int(dur)
    s = str(dur).strip()
    total = 0
    import re
    h = re.search(r"(\d+)\s*h", s, re.I)
    if h:
        total += int(h.group(1)) * 60
    m = re.search(r"(\d+)\s*m", s, re.I)
    if m:
        total += int(m.group(1))
    if total == 0 and re.match(r"^\d+$", s):
        total = int(s)
    return total if total > 0 else 999999


CITY_TO_AIRPORT_CODE = {
    "台北": "TPE",
    "東京": "NRT",
    "大阪": "KIX",
    "沖繩": "OKA",
    "福岡": "FUK",
    "札幌": "CTS",
    "北海道": "CTS",
    "新千歲": "CTS",
    "名古屋": "NGO",
    "仙台": "SDJ",
    "宮城": "SDJ",
    "首爾": "ICN",
    "首尔": "ICN",
    "香港": "HKG",
    "新加坡": "SIN",
    "曼谷": "BKK",
    "釜山": "PUS",
    "PUS": "PUS",
    "ICN": "ICN",
}


def _normalize_city_name(name: str) -> str:
    """將口語／英文對應到字典鍵，避免 LLM 回傳「韓國」「Busan」導致查無機場代碼。"""
    if not name:
        return name
    s = name.strip()
    low = s.lower().replace(" ", "")
    if "釜山" in s or "busan" in low or s.upper() == "PUS":
        return "釜山"
    if "仙台" in s or "sendai" in low or s.upper() == "SDJ":
        return "仙台"
    if "宮城" in s or "miyagi" in low:
        return "仙台"
    if "北海道" in s or "札幌" in s or "新千歲" in s or "sapporo" in low or "chitose" in low or s.upper() == "CTS":
        return "札幌"
    if "首爾" in s or "首尔" in s or "seoul" in low or "仁川" in s or s.upper() in ("ICN", "SEL", "GMP"):
        return "首爾"
    return s


def _coerce_price_twd(raw_price: Any) -> Optional[float]:
    """
    SerpApi Google Flights 的 price 可能是 int、float、字串（含貨幣符號）、或巢狀 dict。
    盡量轉成 TWD 數字供比價；無法辨識時回傳 None。
    """
    if raw_price is None:
        return None
    v: Any = raw_price
    if isinstance(v, dict):
        v = v.get("price") or v.get("value") or v.get("extracted_value")
        if v is None:
            return None
    if isinstance(v, (int, float)):
        num = float(v)
        return num if num >= 2500 else num * 30
    s = str(v).strip()
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)", s.replace(" ", ""))
    if not m:
        return None
    num = float(m.group(1).replace(",", ""))
    return num if num >= 2500 else num * 30


def _first_segment_summary(flight: dict) -> dict:
    flights_list = flight.get("flights") or []
    if not flights_list:
        return {
            "airline": None,
            "flight_number": None,
            "departure_time": None,
            "arrival_time": None,
        }
    seg0 = flights_list[0] or {}
    dep_airport = seg0.get("departure_airport") or {}
    arr_airport = seg0.get("arrival_airport") or {}
    return {
        "airline": seg0.get("airline"),
        "flight_number": seg0.get("flight_number"),
        "departure_time": dep_airport.get("time"),
        "arrival_time": arr_airport.get("time"),
    }


def _simplify_flight_result(flight: dict) -> dict:
    segment = _first_segment_summary(flight)
    raw_duration = flight.get("total_duration")
    return {
        "airline": segment["airline"],
        "flight_number": segment["flight_number"],
        "price": _coerce_price_twd(flight.get("price")),
        "duration": raw_duration,
        "duration_minutes": _duration_to_minutes(raw_duration),
        "stops": len(flight.get("layovers", [])),
        "departure_time": segment["departure_time"],
        "arrival_time": segment["arrival_time"],
    }


def _time_minutes(value: Any, default: int = 12 * 60) -> int:
    match = re.search(r"(\d{1,2}):(\d{2})", str(value or ""))
    if not match:
        return default
    return int(match.group(1)) * 60 + int(match.group(2))


def _best_return_flight(return_options: list[dict]) -> Optional[dict]:
    if not return_options:
        return None
    return min(
        return_options,
        key=lambda item: abs(_time_minutes(item.get("departure_time"), default=16 * 60) - 16 * 60),
    )


class FlightSearchInput(BaseModel):
    departure_city: str = Field(description="出發城市，例如 '台北'")
    destination_city: str = Field(description="目的地城市，例如 '東京'")
    departure_date: str = Field(description="出發日期，格式為 YYYY-MM-DD 或其他可解析格式")
    return_date: str = Field(description="回程日期，格式為 YYYY-MM-DD 或其他可解析格式，選填", default=None)

@tool(args_schema=FlightSearchInput)
def search_flights(departure_city: str, destination_city: str, departure_date: str, return_date: str = None) -> str:
    """
    根據出發城市、目的地城市、出發日期和回程日期（可選）搜尋航班資訊。
    日期格式應為 YYYY-MM-DD；出發與回程日期必須為**今日之後**（過去或當日常會查無結果）。
    回傳包含前5個最相關航班資訊的JSON字串。
    """
    load_dotenv(override=True)
    logger.info(f"正在執行搜尋航班工具：從 {departure_city} 到 {destination_city}, 出發日期 {departure_date}, 回程日期 {return_date}")

    try:
        dep_dt = parse(departure_date).date()
        departure_date = dep_dt.strftime("%Y-%m-%d")
        ret_dt = parse(return_date).date() if return_date else None
        if return_date:
            return_date = ret_dt.strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return json.dumps({"error": "無法解析日期格式，請使用 YYYY-MM-DD 或其他有效格式"})

    today = date.today()
    if dep_dt < today:
        return json.dumps({
            "error": f"出發日期 {departure_date} 已過期，無法查詢。請使用今日之後的日期（例如 {today.isoformat()} 起）。"
        })
    if ret_dt is not None and ret_dt < today:
        return json.dumps({
            "error": f"回程日期 {return_date} 已過期，無法查詢。請使用今日之後的日期。"
        })
    if dep_dt == today:
        logger.warning("出發日期為今日，Google Flights API 有時對當日查詢無結果，若失敗可建議改用明日以後。")

    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        return json.dumps({"error": "找不到 SERPAPI_API_KEY"})

    departure_city = _normalize_city_name(departure_city)
    destination_city = _normalize_city_name(destination_city)
    departure_id = CITY_TO_AIRPORT_CODE.get(departure_city, departure_city)
    arrival_id = CITY_TO_AIRPORT_CODE.get(destination_city, destination_city)

    base_params = {
        "engine": "google_flights",
        "api_key": api_key,
        "hl": "zh-tw",
        "bags":"1",
        #"carrier": carrier
    }
    params = {
        **base_params,
        "departure_id": departure_id,
        "arrival_id": arrival_id,
        "outbound_date": departure_date,
        "return_date": return_date,
        "type": "1" if return_date else "2",
    }
    if return_date:
        params["return_date"] = return_date

    try:
        search = GoogleSearch(params)
        results = search.get_dict()
        logger.debug(f"API 回傳結果: {json.dumps(results, ensure_ascii=False, indent=2)}")

        if "error" in results:
            return json.dumps({"error": f"API 錯誤: {results['error']}"})
        if "best_flights" not in results and "other_flights" not in results:
            hint = ""
            if dep_dt == today or (ret_dt is not None and ret_dt == today):
                hint = " 查詢「當天」出發或回程時，Google Flights 常無結果，請改用明日以後的日期再試。"
            return json.dumps({
                "error": f"找不到從 {departure_id} 到 {arrival_id} 在 {departure_date} 的航班資訊。{hint}".strip()
            })

        flights_to_process = (results.get("best_flights", []) + results.get("other_flights", []))[:5]
        return_options = []
        return_lookup_error = None
        if return_date:
            try:
                return_params = {
                    **base_params,
                    "departure_id": arrival_id,
                    "arrival_id": departure_id,
                    "outbound_date": return_date,
                    "type": "2",
                }
                return_results = GoogleSearch(return_params).get_dict()
                if "error" in return_results:
                    return_lookup_error = return_results.get("error")
                else:
                    return_rows = (return_results.get("best_flights", []) + return_results.get("other_flights", []))[:5]
                    return_options = [_simplify_flight_result(item) for item in return_rows]
            except Exception as exc:
                return_lookup_error = str(exc)

        simplified_results = []
        for flight in flights_to_process:
            simplified = _simplify_flight_result(flight)
            simplified["search_mode"] = "round_trip" if return_date else "one_way"
            simplified["outbound_date"] = departure_date
            simplified["return_date"] = return_date
            if return_options:
                selected_return = _best_return_flight(return_options)
                simplified["return_options"] = return_options
                simplified["return_flight"] = selected_return
                simplified["return_departure_time"] = (selected_return or {}).get("departure_time")
                simplified["return_arrival_time"] = (selected_return or {}).get("arrival_time")
            elif return_lookup_error:
                simplified["return_lookup_error"] = return_lookup_error
            simplified_results.append(simplified)

        return json.dumps(simplified_results, ensure_ascii=False)

    except requests.RequestException as e:
        return json.dumps({"error": f"網路錯誤: {str(e)}"})
    except json.JSONDecodeError:
        return json.dumps({"error": "無法解析 API 回傳的 JSON 資料"})

from dotenv import load_dotenv
import json
from pprint import pprint

def test_flight_search():
    load_dotenv()

    print("=== 測試案例 1：單程航班（台北 -> 東京） ===")
    result = search_flights.run({"departure_city": "台北", "destination_city": "東京", "departure_date": "2025-10-20"})
    flights = json.loads(result) if isinstance(result, str) else result
    if "error" in flights:
        print(flights["error"])
    else:
        for i, flight in enumerate(flights, 1):
            print(f"航班 {i}: 航空公司={flight['airline']}, 航班號={flight['flight_number']}, 價格={flight['price']}元, 時間={flight['duration']}分鐘, 中轉={flight['stops']}, 出發={flight['departure_time']}, 抵達={flight['arrival_time']}")

    print("\n=== 測試案例 2：來回航班（台北 <-> 大阪） ===")
    result = search_flights.run({
        "departure_city": "台北",
        "destination_city": "大阪",
        "departure_date": "2025-10-20",
        "return_date": "2025-10-27"
    })
    flights = json.loads(result) if isinstance(result, str) else result
    if "error" in flights:
        print(flights["error"])
    else:
        for i, flight in enumerate(flights, 1):
            print(f"航班 {i}: 航空公司={flight['airline']}, 航班號={flight['flight_number']}, 價格={flight['price']}元, 時間={flight['duration']}分鐘, 中轉={flight['stops']}, 出發={flight['departure_time']}, 抵達={flight['arrival_time']}")

def flight_search(de_city="台北" , arr_city="東京" , de_date="2025-10-08" , re_date="2025-10-12"):
    load_dotenv()
    tool_input = {
        "departure_city": de_city,
        "destination_city": arr_city,
        "departure_date": de_date,
        "return_date": re_date
    }
    result = search_flights.invoke(tool_input)
    flights = json.loads(result) if isinstance(result, str) else result
    if "error" in flights:
        print(flights["error"])
    else:
        for i, flight in enumerate(flights, 1):
            print(f"航班 {i}: 航空公司={flight['airline']}, 航班號={flight['flight_number']}, 價格={flight['price']}元, 時間={flight['duration']}分鐘, 中轉={flight['stops']}, 出發={flight['departure_time']}, 抵達={flight['arrival_time']}")


if __name__ == "__main__":
    flight_search()
