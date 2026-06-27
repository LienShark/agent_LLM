"""
航班：Amadeus Flight Offers API（免費 sandbox，需 client_id/secret）
輸出格式與 SerpApi 版相容，供 find_best_option 使用。
"""
import json
import re
import logging
from datetime import date
from dateutil.parser import parse
from langchain.tools import tool
from pydantic import BaseModel, Field

from tools.search_flights import CITY_TO_AIRPORT_CODE
from tools.amadeus_auth import get_amadeus_token

import requests

logger = logging.getLogger(__name__)


def _parse_iso_duration(s: str) -> int:
    """PT2H30M -> minutes"""
    if not s:
        return 0
    h = re.search(r"(\d+)H", s)
    m = re.search(r"(\d+)M", s)
    return (int(h.group(1)) * 60 if h else 0) + (int(m.group(1)) if m else 0)


class FlightSearchInput(BaseModel):
    departure_city: str = Field(description="出發城市，例如 '台北'")
    destination_city: str = Field(description="目的地城市，例如 '東京'")
    departure_date: str = Field(description="出發日期 YYYY-MM-DD")
    return_date: str = Field(default=None, description="回程日期 YYYY-MM-DD，選填")


@tool(args_schema=FlightSearchInput)
def search_flights(departure_city: str, destination_city: str, departure_date: str, return_date: str = None) -> str:
    """
    （Amadeus 免費 API）搜尋航班報價。需設定 AMADEUS_CLIENT_ID / AMADEUS_CLIENT_SECRET。
    """
    try:
        dep_dt = parse(departure_date).date()
        departure_date = dep_dt.strftime("%Y-%m-%d")
        ret_dt = parse(return_date).date() if return_date else None
        if return_date:
            return_date = ret_dt.strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return json.dumps({"error": "日期格式錯誤，請用 YYYY-MM-DD"})

    today = date.today()
    if dep_dt < today:
        return json.dumps({"error": f"出發日期已過期，請使用 {today.isoformat()} 之後的日期"})

    try:
        token = get_amadeus_token()
    except Exception as e:
        return json.dumps({"error": f"Amadeus 認證失敗：{str(e)}。請至 developers.amadeus.com 註冊並設定環境變數。"})

    origin = CITY_TO_AIRPORT_CODE.get(departure_city, departure_city)
    dest = CITY_TO_AIRPORT_CODE.get(destination_city, destination_city)

    params = {
        "originLocationCode": origin,
        "destinationLocationCode": dest,
        "departureDate": departure_date,
        "adults": 1,
        "currencyCode": "TWD",
        "max": 5,
    }
    if return_date:
        params["returnDate"] = return_date

    try:
        r = requests.get(
            "https://test.api.amadeus.com/v2/shopping/flight-offers",
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=45,
        )
        if r.status_code != 200:
            return json.dumps({"error": f"Amadeus API 錯誤 {r.status_code}: {r.text[:300]}"})
        data = r.json()
        offers = data.get("data") or []
        if not offers:
            return json.dumps({"error": f"Amadeus 查無 {origin}->{dest} 在 {departure_date} 的航班（測試環境資料可能較少）"})

        simplified = []
        for offer in offers[:5]:
            itin = (offer.get("itineraries") or [{}])[0]
            segs = itin.get("segments") or []
            if not segs:
                continue
            s0 = segs[0]
            carrier = s0.get("carrierCode", "")
            num = s0.get("number", "")
            dep_at = s0.get("departure", {}).get("at", "")  # ISO
            arr_at = (segs[-1].get("arrival") or {}).get("at", "")
            dur_str = itin.get("duration", "")
            dur_min = _parse_iso_duration(dur_str)
            price_obj = offer.get("price") or {}
            total = price_obj.get("grandTotal") or price_obj.get("total")
            try:
                price = float(total) if total is not None else None
            except (TypeError, ValueError):
                price = None

            simplified.append({
                "airline": carrier,
                "flight_number": f"{carrier}{num}",
                "price": price,
                "duration": dur_min,
                "duration_minutes": dur_min,
                "stops": max(0, len(segs) - 1),
                "departure_time": dep_at[:16].replace("T", " ") if dep_at else None,
                "arrival_time": arr_at[:16].replace("T", " ") if arr_at else None,
            })

        if not simplified:
            return json.dumps({"error": "無法解析 Amadeus 航班資料"})
        return json.dumps(simplified, ensure_ascii=False)
    except requests.RequestException as e:
        return json.dumps({"error": f"網路錯誤: {str(e)}"})
