"""
飯店：Amadeus Hotel List by city + Hotel Offers v3（免費 sandbox）
"""
import json
import logging
from datetime import date, datetime
from langchain.tools import tool
from pydantic import BaseModel, Field
import requests

from tools.amadeus_auth import get_amadeus_token

logger = logging.getLogger(__name__)

# Amadeus「飯店搜尋用」城市代碼（與機場代碼可能不同）
CITY_TO_AMADEUS_HOTEL_CITY = {
    "東京": "TYO",
    "大阪": "OSA",
    "台北": "TPE",
    "沖繩": "OKA",
    "福岡": "FUK",
    "札幌": "SPK",
    "名古屋": "NGO",
    "首爾": "SEL",
    "香港": "HKG",
    "新加坡": "SIN",
    "曼谷": "BKK",
    "釜山": "PUS",
}


class HotelSearchInput(BaseModel):
    destination: str = Field(description="目的地城市，例如 '東京'")
    checkin_date: str = Field(description="入住 YYYY-MM-DD")
    checkout_date: str = Field(description="退房 YYYY-MM-DD")
    sort_by: str = Field(default="price", description="保留相容，Amadeus 端由 Python 再排序")
    sort_order: str = Field(default="asc", description="保留相容")


@tool(args_schema=HotelSearchInput)
def search_hotels(destination: str, checkin_date: str, checkout_date: str, sort_by: str = "price", sort_order: str = "asc") -> str:
    """
    （Amadeus 免費 API）依城市搜尋飯店與報價。需設定 AMADEUS_CLIENT_ID / AMADEUS_CLIENT_SECRET。
    """
    try:
        checkin = datetime.strptime(checkin_date, "%Y-%m-%d").date()
        checkout = datetime.strptime(checkout_date, "%Y-%m-%d").date()
    except ValueError:
        return json.dumps({"error": "日期格式必須為 YYYY-MM-DD"})

    if checkin < date.today():
        return json.dumps({"error": "入住日期必須為今日之後"})
    if checkout <= checkin:
        return json.dumps({"error": "退房必須晚於入住"})

    city_code = CITY_TO_AMADEUS_HOTEL_CITY.get(destination, destination[:3].upper() if len(destination) == 3 else None)
    if not city_code or len(city_code) != 3:
        city_code = CITY_TO_AMADEUS_HOTEL_CITY.get(destination.replace("市", ""))
    if not city_code:
        return json.dumps({"error": f"不支援的目的地飯店代碼：{destination}，請用東京、大阪、首爾等"})

    try:
        token = get_amadeus_token()
    except Exception as e:
        return json.dumps({"error": f"Amadeus 認證失敗：{str(e)}"})

    headers = {"Authorization": f"Bearer {token}"}

    try:
        r1 = requests.get(
            "https://test.api.amadeus.com/v1/reference-data/locations/hotels/by-city",
            headers=headers,
            params={"cityCode": city_code, "radius": 5, "radiusUnit": "KM", "page[size]": 10},
            timeout=30,
        )
        if r1.status_code != 200:
            return json.dumps({"error": f"飯店列表 API 錯誤 {r1.status_code}: {r1.text[:200]}"})
        hotels_meta = (r1.json().get("data") or [])[:5]
        if not hotels_meta:
            return json.dumps({"error": f"Amadeus 在 {city_code} 查無飯店（測試環境可能無資料）"})

        ids = [h.get("hotelId") for h in hotels_meta if h.get("hotelId")]
        if not ids:
            return json.dumps({"error": "無有效 hotelId"})

        r2 = requests.get(
            "https://test.api.amadeus.com/v3/shopping/hotel-offers",
            headers=headers,
            params={
                "hotelIds": ",".join(ids[:5]),
                "checkInDate": checkin_date,
                "checkOutDate": checkout_date,
                "adults": 1,
                "currency": "TWD",
                "roomQuantity": 1,
            },
            timeout=45,
        )
        if r2.status_code != 200:
            # 若 offers 失敗，至少回傳飯店名稱（無價格）
            fallback = []
            for h in hotels_meta[:5]:
                fallback.append({
                    "name": h.get("name", "-"),
                    "price": None,
                    "rating": "-",
                    "reviews": "-",
                    "description": "（Amadeus 報價 API 無回應，僅列飯店名）",
                    "address": str(h.get("geoCode", {})),
                })
            return json.dumps(fallback, ensure_ascii=False)

        offers_data = r2.json().get("data") or []
        simplified = []
        for item in offers_data[:5]:
            hid = item.get("hotel", {}).get("hotelId", "")
            name = item.get("hotel", {}).get("name", "-")
            offers = item.get("offers") or []
            if not offers:
                continue
            o0 = offers[0]
            price_obj = o0.get("price") or {}
            total = price_obj.get("total") or price_obj.get("base")
            try:
                price = float(total) if total is not None else None
            except (TypeError, ValueError):
                price = None
            simplified.append({
                "name": name,
                "price": price,
                "rating": "-",
                "reviews": "-",
                "description": o0.get("room", {}).get("description", {}).get("text", "-"),
                "address": hid,
            })

        if not simplified:
            return json.dumps({"error": "Amadeus 飯店有列表但無可用報價"})

        def sort_key(h):
            p = h.get("price")
            if sort_by == "price" and isinstance(p, (int, float)):
                return p if sort_order == "asc" else -p
            return p or 999999

        simplified.sort(key=lambda x: x.get("price") or 999999)
        return json.dumps(simplified[:5], ensure_ascii=False)
    except requests.RequestException as e:
        return json.dumps({"error": f"網路錯誤: {str(e)}"})
