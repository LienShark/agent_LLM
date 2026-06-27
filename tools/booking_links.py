"""
為機票／飯店產生可點的搜尋連結（Google Flights、Skyscanner、訂房站），不需 SerpApi 額外欄位。
日期優先使用 execute_plan 的參數（與實際搜尋一致），否則從 date_range 字串解析。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

# 與 search_flights 對齊（避免循環 import，少量複製）
_CITY_IATA = {
    "台北": "TPE",
    "東京": "NRT",
    "大阪": "KIX",
    "沖繩": "OKA",
    "福岡": "FUK",
    "札幌": "CTS",
    "名古屋": "NGO",
    "首爾": "ICN",
    "首尔": "ICN",
    "香港": "HKG",
    "新加坡": "SIN",
    "曼谷": "BKK",
    "釜山": "PUS",
}


def _parse_date_range(date_range: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """從「2026-03-15 至 2026-03-19」取出 check-in / check-out 風格字串。"""
    if not date_range:
        return None, None
    m = re.search(
        r"(\d{4}-\d{2}-\d{2})\s*(?:至|到|-|~)\s*(\d{4}-\d{2}-\d{2})",
        date_range.replace("－", "-"),
    )
    if m:
        return m.group(1), m.group(2)
    m2 = re.search(r"(\d{4}-\d{2}-\d{2})", date_range)
    if m2:
        d0 = m2.group(1)
        return d0, d0
    return None, None


def _dates_from_execution_history(
    execution_history: Optional[List[Dict[str, Any]]],
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """從 Planner 執行紀錄取出航班去程／回程、飯店入住／退房（YYYY-MM-DD）。"""
    dep = ret = cin = cout = None
    for r in execution_history or []:
        if not isinstance(r, dict):
            continue
        if r.get("tool") == "search_flights" and isinstance(r.get("params"), dict):
            p = r["params"]
            dep = dep or p.get("departure_date")
            ret = ret or p.get("return_date")
        if r.get("tool") == "search_hotels" and isinstance(r.get("params"), dict):
            p = r["params"]
            cin = cin or p.get("checkin_date")
            cout = cout or p.get("checkout_date")
    return dep, ret, cin, cout


def _google_flights_url(dep_iata: str, arr_iata: str, d0: Optional[str], d1: Optional[str]) -> str:
    """
    Google Travel Flights：#flt= 片段較能帶入去／回程日期（中文自然語句 q= 常無法套日期）。
    格式：ORIGIN.DEST.YYYY-MM-DD 或 來回 ORIGIN.DEST.d0*DEST.ORIGIN.d1
    """
    base = "https://www.google.com/travel/flights?hl=zh-TW"
    if not d0:
        q = f"從 {dep_iata} 到 {arr_iata}"
        return base + "&q=" + quote_plus(q)
    dep_iata = (dep_iata or "TPE").upper()
    arr_iata = (arr_iata or "ICN").upper()
    if d1 and str(d1) != str(d0):
        flt = f"{dep_iata}.{arr_iata}.{d0}*{arr_iata}.{dep_iata}.{d1}"
    else:
        flt = f"{dep_iata}.{arr_iata}.{d0}"
    return f"{base}#flt={flt};c:TWD;e:1;s:0;sd:1;t:b"


def _trip_com_flights_url(dep_iata: str, arr_iata: str, d0: Optional[str], d1: Optional[str]) -> str:
    """Trip.com 台灣站：passenger 頁以 dcity/acity/ddate（來回加 rdate）。"""
    if not d0:
        return "https://tw.trip.com/flights/?keyword=" + quote_plus(f"{dep_iata} {arr_iata}")
    dc = (dep_iata or "tpe").lower()
    ac = (arr_iata or "icn").lower()
    u = f"https://tw.trip.com/flights/passenger?dcity={dc}&acity={ac}&ddate={d0}"
    if d1 and str(d1) != str(d0):
        u += f"&rdate={d1}&flighttype=rt"
    else:
        u += "&flighttype=ow"
    return u


def _skyscanner_path_segment(dep_iata: str, arr_iata: str, ymd: str) -> str:
    """Skyscanner 路徑用 yymmdd（西元年後兩位+月+日）。"""
    try:
        y, mo, d = ymd.split("-")
        return f"{dep_iata.lower()}/{arr_iata.lower()}/{y[2:]}{mo}{d}"
    except Exception:
        return f"{dep_iata.lower()}/{arr_iata.lower()}"


def build_flight_booking_urls(
    user_query: str,
    date_range: Optional[str],
    departure_city_guess: str = "台北",
    outbound_date: Optional[str] = None,
    return_date: Optional[str] = None,
) -> Dict[str, str]:
    """依使用者需求與日期區間產生搜尋連結（無單一航班 IATA 時仍可用城市搜尋）。"""
    out: Dict[str, str] = {}
    qtext = user_query or ""
    dest = "首爾"
    for c in ("釜山", "首爾", "首尔", "東京", "大阪", "沖繩", "福岡", "札幌", "名古屋", "曼谷", "新加坡", "香港"):
        if c in qtext:
            dest = "首尔" if c == "首尔" else c
            break
    dep = departure_city_guess or "台北"
    for c in ("台北", "台中", "高雄", "桃園", "香港"):
        if c in qtext:
            dep = c
            break
    dep_i = _CITY_IATA.get(dep, "TPE")
    arr_i = _CITY_IATA.get(dest.replace("首尔", "首爾"), "ICN")
    pd0, pd1 = _parse_date_range(date_range)
    d0 = outbound_date or pd0
    d1 = return_date if return_date is not None else pd1
    if d0:
        seg = _skyscanner_path_segment(dep_i, arr_i, d0)
        if d1 and d1 != d0:
            seg2 = _skyscanner_path_segment(arr_i, dep_i, d1)
            out["skyscanner"] = f"https://www.skyscanner.com.tw/transport/flights/{seg}/{seg2}/"
        else:
            out["skyscanner"] = f"https://www.skyscanner.com.tw/transport/flights/{seg}/"
    out["google_flights"] = _google_flights_url(dep_i, arr_i, d0, d1)
    out["trip_com"] = _trip_com_flights_url(dep_i, arr_i, d0, d1)
    return out


def build_hotel_booking_urls(
    hotel_name: str,
    destination_city: str,
    date_range: Optional[str],
    checkin_date: Optional[str] = None,
    checkout_date: Optional[str] = None,
) -> Dict[str, str]:
    name = (hotel_name or "").strip()
    city = (destination_city or "").strip() or "當地"
    pcin, pcout = _parse_date_range(date_range)
    checkin = checkin_date or pcin
    checkout = checkout_date or pcout
    out: Dict[str, str] = {}
    q = f"{name} {city}".strip()
    gh_parts = [q]
    if checkin and checkout:
        gh_parts.append(f"入住 {checkin} 退房 {checkout}")
    out["google_hotels"] = "https://www.google.com/travel/hotels?q=" + quote_plus(" ".join(gh_parts))
    out["booking_com"] = "https://www.booking.com/searchresults.html?ss=" + quote_plus(name or city)
    if checkin and checkout:
        out["booking_com"] += f"&checkin={checkin}&checkout={checkout}"
    ag = "https://www.agoda.com/zh-tw/search?textToSearch=" + quote_plus(name or city)
    if checkin and checkout:
        ag += f"&checkIn={checkin}&checkOut={checkout}"
    out["agoda"] = ag
    return out


def enrich_flight_dict_in_place(
    flight: Dict[str, Any],
    user_query: str,
    date_range: Optional[str],
    outbound_date: Optional[str] = None,
    return_date: Optional[str] = None,
) -> None:
    if not flight or not isinstance(flight, dict):
        return
    if flight.get("flight_number") in (None, "", "（國內／不查機票）"):
        return
    urls = build_flight_booking_urls(
        user_query, date_range, outbound_date=outbound_date, return_date=return_date
    )
    flight["booking_urls"] = urls


def enrich_hotel_dict_in_place(
    hotel: Dict[str, Any],
    user_query: str,
    date_range: Optional[str],
    checkin_date: Optional[str] = None,
    checkout_date: Optional[str] = None,
) -> None:
    if not hotel or not isinstance(hotel, dict):
        return
    name = hotel.get("name") or hotel.get("hotel_name") or ""
    if not name or name.startswith("（"):
        return
    dest = "首爾"
    for c in ("釜山", "首爾", "首尔", "東京", "大阪", "沖繩", "福岡", "札幌", "名古屋", "曼谷", "新加坡", "香港", "台北", "台中", "高雄", "花蓮", "台南"):
        if c in (user_query or ""):
            dest = "首爾" if c == "首尔" else c
            break
    hotel["booking_urls"] = build_hotel_booking_urls(
        name, dest, date_range, checkin_date=checkin_date, checkout_date=checkout_date
    )


def enrich_plan_payload_booking_urls(
    final: Dict[str, Any],
    user_query: str,
    flight_options: Optional[List[Dict[str, Any]]] = None,
    hotel_options: Optional[List[Dict[str, Any]]] = None,
    execution_history: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """就地為 final 與選項列表加上 booking_urls。"""
    dr = final.get("date_range") if isinstance(final, dict) else None
    fd0, fd1, hci, hco = _dates_from_execution_history(execution_history)
    pd0, pd1 = _parse_date_range(dr)
    out_d0 = fd0 or pd0
    out_d1 = fd1 if fd1 is not None else pd1
    cin = hci or pd0
    cout = hco or pd1
    f = final.get("flight") if isinstance(final, dict) else None
    if isinstance(f, dict):
        enrich_flight_dict_in_place(f, user_query, dr, out_d0, out_d1)
    h = final.get("hotel") if isinstance(final, dict) else None
    if isinstance(h, dict):
        enrich_hotel_dict_in_place(h, user_query, dr, cin, cout)
    for row in flight_options or []:
        if isinstance(row, dict) and isinstance(row.get("flight"), dict):
            enrich_flight_dict_in_place(row["flight"], user_query, dr, out_d0, out_d1)
    for row in hotel_options or []:
        if isinstance(row, dict) and isinstance(row.get("hotel"), dict):
            enrich_hotel_dict_in_place(row["hotel"], user_query, dr, cin, cout)
