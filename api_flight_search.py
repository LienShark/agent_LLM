"""
Standalone smart flight-search API.

This module is intentionally separate from the main itinerary planner so flight
search behavior can be reviewed and evolved independently.
"""
from __future__ import annotations

import calendar
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI
from pydantic import BaseModel, Field
import requests
from serpapi.google_search import GoogleSearch

from tools.amadeus_auth import get_amadeus_token
from tools.booking_links import build_flight_booking_urls


router = APIRouter(prefix="/api/flights", tags=["flights"])


CITY_TO_AIRPORT_CODES: Dict[str, str] = {
    "台北": "TPE,TSA",
    "桃園": "TPE",
    "松山": "TSA",
    "高雄": "KHH",
    "台中": "RMQ",
    "東京": "HND,NRT",
    "成田": "NRT",
    "羽田": "HND",
    "大阪": "KIX,ITM",
    "關西": "KIX",
    "沖繩": "OKA",
    "福岡": "FUK",
    "札幌": "CTS",
    "北海道": "CTS",
    "新千歲": "CTS",
    "名古屋": "NGO",
    "仙台": "SDJ",
    "宮城": "SDJ",
    "首爾": "ICN,GMP",
    "首尔": "ICN,GMP",
    "仁川": "ICN",
    "金浦": "GMP",
    "釜山": "PUS",
    "香港": "HKG",
    "新加坡": "SIN",
    "曼谷": "BKK,DMK",
    "洛杉磯": "LAX",
    "紐約": "JFK,LGA,EWR",
    "舊金山": "SFO",
    "西雅圖": "SEA",
}

CITY_ALIASES: Dict[str, str] = {
    "taipei": "台北",
    "taoyuan": "桃園",
    "tokyo": "東京",
    "narita": "成田",
    "haneda": "羽田",
    "osaka": "大阪",
    "okinawa": "沖繩",
    "naha": "沖繩",
    "fukuoka": "福岡",
    "sapporo": "札幌",
    "chitose": "新千歲",
    "nagoya": "名古屋",
    "sendai": "仙台",
    "seoul": "首爾",
    "incheon": "仁川",
    "busan": "釜山",
    "hongkong": "香港",
    "hong kong": "香港",
    "singapore": "新加坡",
    "bangkok": "曼谷",
    "losangeles": "洛杉磯",
    "los angeles": "洛杉磯",
    "newyork": "紐約",
    "new york": "紐約",
    "sanfrancisco": "舊金山",
    "san francisco": "舊金山",
    "seattle": "西雅圖",
}

CHINESE_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "兩": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


class TravelerAvailabilityRule(BaseModel):
    traveler: Optional[str] = None
    kind: str
    date: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    source_text: str = ""
    interpretation: str = ""


class CandidateWindow(BaseModel):
    departure_date: str
    return_date: str
    nights: int
    status: str = "candidate"
    reason: str = ""


class FlightLeg(BaseModel):
    airline: Optional[str] = None
    flight_number: Optional[str] = None
    departure_airport: Optional[str] = None
    arrival_airport: Optional[str] = None
    departure_time: Optional[str] = None
    arrival_time: Optional[str] = None
    duration_minutes: Optional[int] = None
    stops: int = 0
    segments: List[Dict[str, Any]] = Field(default_factory=list)


class SmartFlightOption(BaseModel):
    rank: int
    source: str = "serpapi_google_flights"
    departure_city: str
    destination_city: str
    departure_airports: str
    arrival_airports: str
    departure_date: str
    return_date: str
    nights: int
    price: Optional[float] = None
    currency: str = "TWD"
    initial_roundtrip_price: Optional[float] = None
    outbound_reference_price: Optional[float] = None
    return_reference_price: Optional[float] = None
    price_breakdown_note: str = ""
    outbound: Optional[FlightLeg] = None
    return_leg: Optional[FlightLeg] = None
    total_duration_minutes: Optional[int] = None
    extensions: List[str] = Field(default_factory=list)
    checked_baggage_signal: str = "unknown"
    checked_baggage_note: str = ""
    departure_token: Optional[str] = None
    booking_token: Optional[str] = None
    google_flights_url: Optional[str] = None
    booking_urls: Optional[Dict[str, str]] = None


class ParsedFlightSearch(BaseModel):
    query: str = ""
    departure_city: Optional[str] = None
    destination_city: Optional[str] = None
    departure_airports: Optional[str] = None
    arrival_airports: Optional[str] = None
    year: Optional[int] = None
    month: Optional[int] = None
    fixed_departure_date: Optional[str] = None
    fixed_return_date: Optional[str] = None
    trip_days: Optional[int] = None
    nights: Optional[int] = None
    include_checked_baggage: bool = False
    strict_checked_baggage: bool = False
    carry_on_bags: int = 0
    availability_rules: List[TravelerAvailabilityRule] = Field(default_factory=list)


class SmartFlightSearchRequest(BaseModel):
    query: str = Field(default="", description="Natural-language request, e.g. friends' unavailable dates.")
    departure_city: Optional[str] = Field(default=None, description="Structured override, e.g. 台北.")
    destination_city: Optional[str] = Field(default=None, description="Structured override, e.g. 東京.")
    year: Optional[int] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    trip_days: Optional[int] = Field(default=None, ge=2, le=60)
    nights: Optional[int] = Field(default=None, ge=1, le=59)
    include_checked_baggage: bool = False
    strict_checked_baggage: bool = False
    carry_on_bags: int = Field(default=0, ge=0, le=9)
    adults: int = Field(default=1, ge=1, le=9)
    children: int = Field(default=0, ge=0, le=9)
    currency: str = "TWD"
    locale: str = "zh-tw"
    google_country: str = "tw"
    require_return_in_month: bool = True
    unavailable_dates: List[str] = Field(default_factory=list, description="YYYY-MM-DD dates the trip must not overlap.")
    max_windows: int = Field(default=31, ge=1, le=45)
    max_results: int = Field(default=3, ge=1, le=20)
    hydrate_return_top_n: int = Field(default=3, ge=0, le=10)
    hydrate_leg_prices_top_n: int = Field(default=0, ge=0, le=10)
    outbound_candidates_per_window: int = Field(default=3, ge=1, le=10)
    max_outbound_candidates: int = Field(default=18, ge=1, le=60)
    max_stops_per_leg: Optional[int] = Field(default=None, ge=0, le=3)
    max_leg_duration_minutes: Optional[int] = Field(default=None, ge=60, le=2880)
    require_return_leg: bool = True
    no_cache: bool = False
    deep_search: bool = False
    show_hidden: bool = False


class SmartFlightSearchResponse(BaseModel):
    status: str
    message: str
    parsed: ParsedFlightSearch
    candidate_windows: List[CandidateWindow]
    searched_windows: int = 0
    cheapest: Optional[SmartFlightOption] = None
    options: List[SmartFlightOption] = Field(default_factory=list)
    errors: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class FlightProviderResult(BaseModel):
    provider: str
    status: str
    message: str
    cheapest: Optional[SmartFlightOption] = None
    options: List[SmartFlightOption] = Field(default_factory=list)
    searched_windows: int = 0
    errors: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class FlightCompareResponse(BaseModel):
    status: str
    message: str
    parsed: ParsedFlightSearch
    candidate_windows: List[CandidateWindow]
    searched_windows: int = 0
    cheapest: Optional[SmartFlightOption] = None
    options: List[SmartFlightOption] = Field(default_factory=list)
    providers: List[FlightProviderResult] = Field(default_factory=list)
    errors: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


@dataclass
class _ParsedConstraints:
    parsed: ParsedFlightSearch
    unavailable_dates: List[date]
    earliest_departure: Optional[date]
    warnings: List[str]


def _normalise_text(value: str) -> str:
    table = str.maketrans("０１２３４５６７８９，：／－　", "0123456789,:/- ")
    return (value or "").translate(table).strip()


def _parse_int(value: str) -> Optional[int]:
    s = _normalise_text(str(value)).strip()
    if not s:
        return None
    if re.fullmatch(r"\d+", s):
        return int(s)
    if s in CHINESE_DIGITS:
        return CHINESE_DIGITS[s]
    if s == "十":
        return 10
    if "十" in s:
        left, _, right = s.partition("十")
        tens = CHINESE_DIGITS.get(left, 1 if left == "" else 0)
        ones = CHINESE_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return None


def _resolve_year_month(query: str, year: Optional[int], month: Optional[int]) -> Tuple[Optional[int], Optional[int]]:
    if month is None:
        m = re.search(r"(?:(20\d{2})\s*年)?\s*(\d{1,2}|[一二兩两三四五六七八九十]{1,3})\s*月", query)
        if m:
            if year is None and m.group(1):
                year = int(m.group(1))
            month = _parse_int(m.group(2))
    if month is None:
        return year, month
    if year is None:
        today = date.today()
        year = today.year if month >= today.month else today.year + 1
    return year, month


def _resolve_trip_length(query: str, trip_days: Optional[int], nights: Optional[int]) -> Tuple[Optional[int], Optional[int]]:
    m = re.search(r"(\d{1,2}|[一二兩两三四五六七八九十]{1,3})\s*天\s*(\d{1,2}|[一二兩两三四五六七八九十]{1,3})\s*夜", query)
    if m:
        trip_days = trip_days or _parse_int(m.group(1))
        nights = nights or _parse_int(m.group(2))
    if nights is None:
        m = re.search(r"(\d{1,2}|[一二兩两三四五六七八九十]{1,3})\s*夜", query)
        if m:
            nights = _parse_int(m.group(1))
    if trip_days is None:
        m = re.search(r"(\d{1,2}|[一二兩两三四五六七八九十]{1,3})\s*天", query)
        if m:
            trip_days = _parse_int(m.group(1))
    if nights is None and trip_days is not None:
        nights = max(1, trip_days - 1)
    if trip_days is None and nights is not None:
        trip_days = nights + 1
    return trip_days, nights


def _normalize_city(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    raw = _normalise_text(value)
    if raw.upper() in CITY_TO_AIRPORT_CODES.values() or re.fullmatch(r"[A-Z]{3}(?:,[A-Z]{3})*", raw.upper()):
        return raw.upper()
    lower = raw.lower().replace(" ", "")
    for alias, city in CITY_ALIASES.items():
        if alias.replace(" ", "") == lower or alias.replace(" ", "") in lower:
            return city
    for city in CITY_TO_AIRPORT_CODES:
        if city in raw:
            return city
    return raw


def _city_to_airports(city_or_code: Optional[str]) -> Optional[str]:
    if not city_or_code:
        return None
    value = _normalize_city(city_or_code)
    if not value:
        return None
    if re.fullmatch(r"[A-Z]{3}(?:,[A-Z]{3})*", value.upper()):
        return value.upper()
    return CITY_TO_AIRPORT_CODES.get(value, value)


def _is_known_city_or_airport(value: Optional[str]) -> bool:
    if not value:
        return False
    city = _normalize_city(value)
    if not city:
        return False
    if re.fullmatch(r"[A-Z]{3}(?:,[A-Z]{3})*", city.upper()):
        return True
    return city in CITY_TO_AIRPORT_CODES


def _extract_route(query: str, departure_city: Optional[str], destination_city: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    q = _normalise_text(query)
    if not departure_city:
        departure_patterns = [
            r"(?:從|由)\s*(?P<dep>[\w一-龥 ]{1,20})\s*(?:出發|出发)",
            r"(?P<dep>[\w一-龥 ]{1,20})\s*(?:出發|出发)",
        ]
        for pat in departure_patterns:
            m = re.search(pat, q, flags=re.I)
            if m and _is_known_city_or_airport(m.group("dep")):
                departure_city = _normalize_city(m.group("dep"))
                break

    if not departure_city or not destination_city:
        route_patterns = [
            r"從\s*(?P<dep>[\w一-龥 ]{1,20})\s*(?:到|去|飛往|飛)\s*(?P<arr>[\w一-龥 ]{1,20})",
            r"(?P<dep>[\w一-龥 ]{1,20})\s*(?:到|去|飛往|飛)\s*(?P<arr>[\w一-龥 ]{1,20})",
        ]
        for pat in route_patterns:
            m = re.search(pat, q, flags=re.I)
            if m:
                dep_candidate = m.group("dep")
                arr_candidate = m.group("arr")
                if not _is_known_city_or_airport(arr_candidate):
                    continue
                if _is_known_city_or_airport(dep_candidate):
                    departure_city = departure_city or _normalize_city(dep_candidate)
                    destination_city = destination_city or _normalize_city(arr_candidate)
                    break
                if not destination_city:
                    destination_city = _normalize_city(arr_candidate)
    if not destination_city:
        for city in sorted(CITY_TO_AIRPORT_CODES, key=len, reverse=True):
            if city in q and city not in ("台北", "桃園", "松山", "高雄", "台中"):
                destination_city = city
                break
    departure_city = _normalize_city(departure_city) or "台北"
    destination_city = _normalize_city(destination_city)
    return departure_city, destination_city


def _month_date(year: int, month: int, day: int) -> Optional[date]:
    last = calendar.monthrange(year, month)[1]
    if day < 1 or day > last:
        return None
    return date(year, month, day)


def _date_from_parts(year_value: Optional[str], month_value: str, day_value: str, fallback_year: Optional[int]) -> Optional[date]:
    year = int(year_value) if year_value else fallback_year
    if not year:
        today = date.today()
        month = int(month_value)
        year = today.year if month >= today.month else today.year + 1
    try:
        return date(int(year), int(month_value), int(day_value))
    except ValueError:
        return None


def _extract_fixed_dates(query: str, year: Optional[int]) -> Tuple[Optional[date], Optional[date]]:
    q = _normalise_text(query)
    found: List[date] = []

    full_date_pattern = re.compile(
        r"(?P<year>20\d{2})\s*(?:年|-|/)\s*(?P<month>\d{1,2})\s*(?:月|-|/)\s*(?P<day>\d{1,2})\s*日?",
        flags=re.I,
    )
    for m in full_date_pattern.finditer(q):
        d = _date_from_parts(m.group("year"), m.group("month"), m.group("day"), year)
        if d:
            found.append(d)

    q_without_full_dates = full_date_pattern.sub(" ", q)
    month_day_pattern = re.compile(
        r"(?<!\d)(?P<month>\d{1,2})\s*(?:月|/)\s*(?P<day>\d{1,2})\s*日?(?!\d)",
        flags=re.I,
    )
    for m in month_day_pattern.finditer(q_without_full_dates):
        d = _date_from_parts(None, m.group("month"), m.group("day"), year)
        if d:
            found.append(d)

    if not found:
        return None, None
    departure = found[0]
    return_date = found[1] if len(found) > 1 else None
    if return_date and return_date < departure:
        return_date = return_date.replace(year=departure.year + 1)
    return departure, return_date


def _parse_unavailable_dates(values: Iterable[str], year: int, month: int) -> List[date]:
    out: List[date] = []
    for value in values or []:
        s = _normalise_text(value)
        try:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
                out.append(datetime.strptime(s, "%Y-%m-%d").date())
            elif re.fullmatch(r"\d{1,2}", s):
                d = _month_date(year, month, int(s))
                if d:
                    out.append(d)
        except ValueError:
            continue
    return out


def _extract_availability_rules(query: str, year: int, month: int) -> Tuple[List[TravelerAvailabilityRule], List[date], Optional[date]]:
    q = _normalise_text(query)
    rules: List[TravelerAvailabilityRule] = []
    blocked: List[date] = []
    earliest_departure: Optional[date] = None
    consumed: List[Tuple[int, int]] = []
    label = r"(?P<label>[A-Za-z一-龥]{0,12}(?:朋友|同學|家人|旅伴)?)?"

    before_pat = re.compile(
        label + r"\s*(?P<day>\d{1,2}|[一二兩两三四五六七八九十]{1,3})\s*號?\s*(?:以前|之前|前)\s*(?:不方便|不行|不能|沒空|無法)",
        flags=re.I,
    )
    for m in before_pat.finditer(q):
        day = _parse_int(m.group("day") or "")
        if not day:
            continue
        d = _month_date(year, month, day)
        if not d:
            continue
        consumed.append(m.span())
        earliest_departure = max(earliest_departure, d) if earliest_departure else d
        month_start = date(year, month, 1)
        rules.append(
            TravelerAvailabilityRule(
                traveler=(m.group("label") or "").strip() or None,
                kind="unavailable_before",
                start_date=month_start.isoformat(),
                end_date=(d - timedelta(days=1)).isoformat(),
                source_text=m.group(0),
                interpretation=f"旅程不可包含 {d.isoformat()} 以前的日期，因此最早出發日設為 {d.isoformat()}",
            )
        )

    exact_pat = re.compile(
        label + r"\s*(?P<day>\d{1,2}|[一二兩两三四五六七八九十]{1,3})\s*號?\s*(?:當天)?\s*(?:不方便|不行|不能|沒空|無法)",
        flags=re.I,
    )
    for m in exact_pat.finditer(q):
        if any(not (m.end() <= start or m.start() >= end) for start, end in consumed):
            continue
        day = _parse_int(m.group("day") or "")
        if not day:
            continue
        d = _month_date(year, month, day)
        if not d:
            continue
        blocked.append(d)
        rules.append(
            TravelerAvailabilityRule(
                traveler=(m.group("label") or "").strip() or None,
                kind="unavailable_date",
                date=d.isoformat(),
                source_text=m.group(0),
                interpretation=f"旅程不可重疊 {d.isoformat()}",
            )
        )
    return rules, blocked, earliest_departure


def _parse_request(req: SmartFlightSearchRequest) -> _ParsedConstraints:
    query = _normalise_text(req.query)
    year, month = _resolve_year_month(query, req.year, req.month)
    trip_days, nights = _resolve_trip_length(query, req.trip_days, req.nights)
    fixed_departure_date, fixed_return_date = _extract_fixed_dates(query, year)
    if fixed_departure_date:
        year = fixed_departure_date.year
        month = fixed_departure_date.month
    if fixed_departure_date and fixed_return_date and nights is None:
        delta_days = (fixed_return_date - fixed_departure_date).days
        if delta_days > 0:
            nights = delta_days
            trip_days = nights + 1
    if fixed_departure_date and nights is not None and fixed_return_date is None:
        fixed_return_date = fixed_departure_date + timedelta(days=nights)
    if fixed_departure_date and fixed_return_date and trip_days is None:
        trip_days = (fixed_return_date - fixed_departure_date).days + 1
    departure_city, destination_city = _extract_route(query, req.departure_city, req.destination_city)
    warnings: List[str] = []

    parsed = ParsedFlightSearch(
        query=query,
        departure_city=departure_city,
        destination_city=destination_city,
        departure_airports=_city_to_airports(departure_city),
        arrival_airports=_city_to_airports(destination_city),
        year=year,
        month=month,
        fixed_departure_date=fixed_departure_date.isoformat() if fixed_departure_date else None,
        fixed_return_date=fixed_return_date.isoformat() if fixed_return_date else None,
        trip_days=trip_days,
        nights=nights,
        include_checked_baggage=req.include_checked_baggage,
        strict_checked_baggage=req.strict_checked_baggage,
        carry_on_bags=req.carry_on_bags,
    )

    unavailable_dates: List[date] = []
    earliest_departure: Optional[date] = None
    if year and month:
        rules, extracted_blocked, extracted_earliest = _extract_availability_rules(query, year, month)
        parsed.availability_rules = rules
        unavailable_dates.extend(extracted_blocked)
        unavailable_dates.extend(_parse_unavailable_dates(req.unavailable_dates, year, month))
        earliest_departure = extracted_earliest

    if req.include_checked_baggage:
        warnings.append(
            "SerpApi/Google Flights does not expose a guaranteed checked-baggage-included filter; "
            "results are ranked or filtered using baggage text signals from the flight result."
        )
    return _ParsedConstraints(parsed=parsed, unavailable_dates=unavailable_dates, earliest_departure=earliest_departure, warnings=warnings)


def _iter_trip_dates(departure: date, return_date: date) -> Iterable[date]:
    cur = departure
    while cur <= return_date:
        yield cur
        cur += timedelta(days=1)


def _build_candidate_windows(
    year: int,
    month: int,
    nights: int,
    unavailable_dates: List[date],
    earliest_departure: Optional[date],
    require_return_in_month: bool,
    max_windows: int,
) -> List[CandidateWindow]:
    today = date.today()
    month_start = date(year, month, 1)
    month_end = date(year, month, calendar.monthrange(year, month)[1])
    start = max(month_start, today + timedelta(days=1))
    if earliest_departure:
        start = max(start, earliest_departure)
    latest_departure = month_end - timedelta(days=nights) if require_return_in_month else month_end
    blocked = set(unavailable_dates)
    windows: List[CandidateWindow] = []
    cur = start
    while cur <= latest_departure and len(windows) < max_windows:
        ret = cur + timedelta(days=nights)
        overlap = sorted(d for d in _iter_trip_dates(cur, ret) if d in blocked)
        if overlap:
            windows.append(
                CandidateWindow(
                    departure_date=cur.isoformat(),
                    return_date=ret.isoformat(),
                    nights=nights,
                    status="skipped",
                    reason="overlaps unavailable date(s): " + ", ".join(d.isoformat() for d in overlap),
                )
            )
        else:
            windows.append(CandidateWindow(departure_date=cur.isoformat(), return_date=ret.isoformat(), nights=nights))
        cur += timedelta(days=1)
    return windows


def _build_fixed_candidate_window(
    departure: date,
    return_date: date,
    unavailable_dates: List[date],
    earliest_departure: Optional[date],
) -> List[CandidateWindow]:
    nights = (return_date - departure).days
    if nights < 1:
        return [
            CandidateWindow(
                departure_date=departure.isoformat(),
                return_date=return_date.isoformat(),
                nights=max(0, nights),
                status="skipped",
                reason="return date must be after departure date",
            )
        ]
    today = date.today()
    blocked = set(unavailable_dates)
    reasons: List[str] = []
    if departure <= today:
        reasons.append("departure date is not in the future")
    if earliest_departure and departure < earliest_departure:
        reasons.append(f"earlier than availability start {earliest_departure.isoformat()}")
    overlap = sorted(d for d in _iter_trip_dates(departure, return_date) if d in blocked)
    if overlap:
        reasons.append("overlaps unavailable date(s): " + ", ".join(d.isoformat() for d in overlap))
    return [
        CandidateWindow(
            departure_date=departure.isoformat(),
            return_date=return_date.isoformat(),
            nights=nights,
            status="skipped" if reasons else "candidate",
            reason="; ".join(reasons),
        )
    ]


def _coerce_price(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("price") or value.get("value") or value.get("extracted_value")
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)", str(value).replace(" ", ""))
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


def _segments_from_flight(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    segments = []
    for seg in row.get("flights") or []:
        if not isinstance(seg, dict):
            continue
        dep = seg.get("departure_airport") or {}
        arr = seg.get("arrival_airport") or {}
        segments.append(
            {
                "airline": seg.get("airline"),
                "flight_number": seg.get("flight_number"),
                "departure_airport": dep.get("id"),
                "arrival_airport": arr.get("id"),
                "departure_time": dep.get("time"),
                "arrival_time": arr.get("time"),
                "duration_minutes": seg.get("duration"),
                "travel_class": seg.get("travel_class"),
                "extensions": seg.get("extensions") or [],
            }
        )
    return segments


def _leg_from_row(row: Dict[str, Any]) -> Optional[FlightLeg]:
    segments = _segments_from_flight(row)
    if not segments:
        return None
    first = segments[0]
    last = segments[-1]
    return FlightLeg(
        airline=first.get("airline"),
        flight_number=" + ".join(str(s.get("flight_number")) for s in segments if s.get("flight_number")) or None,
        departure_airport=first.get("departure_airport"),
        arrival_airport=last.get("arrival_airport"),
        departure_time=first.get("departure_time"),
        arrival_time=last.get("arrival_time"),
        duration_minutes=row.get("total_duration"),
        stops=max(0, len(segments) - 1),
        segments=segments,
    )


def _checked_baggage_signal(extensions: List[str]) -> Tuple[str, str]:
    text = " | ".join(str(x).lower() for x in extensions or [])
    if "checked baggage for a fee" in text or ("checked baggage" in text and "fee" in text):
        return "paid_or_not_included", "Result says checked baggage is for a fee or depends on the return fare."
    if "checked baggage" in text and ("included" in text or "free" in text):
        return "likely_included", "Result text suggests checked baggage is included."
    return "unknown", "No reliable checked-baggage inclusion signal was returned."


def _rows_from_result(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [r for r in (result.get("best_flights") or []) + (result.get("other_flights") or []) if isinstance(r, dict)]


def _serpapi_params(req: SmartFlightSearchRequest, parsed: ParsedFlightSearch, window: CandidateWindow) -> Dict[str, Any]:
    params: Dict[str, Any] = {
        "engine": "google_flights",
        "api_key": os.getenv("SERPAPI_API_KEY", ""),
        "hl": req.locale,
        "gl": req.google_country,
        "currency": req.currency,
        "type": "1",
        "sort_by": "2",
        "departure_id": parsed.departure_airports,
        "arrival_id": parsed.arrival_airports,
        "outbound_date": window.departure_date,
        "return_date": window.return_date,
        "adults": req.adults,
        "children": req.children,
        "bags": req.carry_on_bags,
    }
    if req.no_cache:
        params["no_cache"] = "true"
    if req.deep_search:
        params["deep_search"] = "true"
    if req.show_hidden:
        params["show_hidden"] = "true"
    return params


def _search_google_flights(params: Dict[str, Any]) -> Dict[str, Any]:
    search = GoogleSearch(params)
    return search.get_dict()


def _option_from_row(
    row: Dict[str, Any],
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    window: CandidateWindow,
    google_flights_url: Optional[str],
) -> Optional[SmartFlightOption]:
    price = _coerce_price(row.get("price"))
    if price is None:
        return None
    extensions = [str(x) for x in row.get("extensions") or []]
    signal, note = _checked_baggage_signal(extensions)
    if req.include_checked_baggage and req.strict_checked_baggage and signal == "paid_or_not_included":
        return None
    return SmartFlightOption(
        rank=0,
        departure_city=parsed.departure_city or "",
        destination_city=parsed.destination_city or "",
        departure_airports=parsed.departure_airports or "",
        arrival_airports=parsed.arrival_airports or "",
        departure_date=window.departure_date,
        return_date=window.return_date,
        nights=window.nights,
        price=price,
        currency=req.currency,
        initial_roundtrip_price=price,
        outbound=_leg_from_row(row),
        return_leg=None,
        total_duration_minutes=row.get("total_duration"),
        extensions=extensions,
        checked_baggage_signal=signal,
        checked_baggage_note=note,
        departure_token=row.get("departure_token"),
        booking_token=row.get("booking_token"),
        google_flights_url=google_flights_url,
    )


def _baggage_rank(option: SmartFlightOption, include_checked_baggage: bool) -> int:
    if not include_checked_baggage:
        return 0
    if option.checked_baggage_signal == "likely_included":
        return 0
    if option.checked_baggage_signal == "unknown":
        return 1
    return 2


def _sort_options(options: List[SmartFlightOption], include_checked_baggage: bool) -> List[SmartFlightOption]:
    return sorted(
        options,
        key=lambda o: (
            _baggage_rank(o, include_checked_baggage),
            o.price if o.price is not None else float("inf"),
            o.total_duration_minutes if o.total_duration_minutes is not None else 999999,
        ),
    )


def _leg_matches_quality_filters(leg: Optional[FlightLeg], req: SmartFlightSearchRequest) -> bool:
    if not leg:
        return True
    if req.max_stops_per_leg is not None and (leg.stops or 0) > req.max_stops_per_leg:
        return False
    if req.max_leg_duration_minutes is not None:
        duration = leg.duration_minutes
        if duration is not None and duration > req.max_leg_duration_minutes:
            return False
    return True


def _option_matches_quality_filters(
    option: SmartFlightOption,
    req: SmartFlightSearchRequest,
    *,
    include_return: bool,
) -> bool:
    if not _leg_matches_quality_filters(option.outbound, req):
        return False
    if include_return and not _leg_matches_quality_filters(option.return_leg, req):
        return False
    return True


def _prefer_quality_options(
    options: List[SmartFlightOption],
    req: SmartFlightSearchRequest,
    *,
    include_return: bool,
) -> Tuple[List[SmartFlightOption], int]:
    if req.max_stops_per_leg is None and req.max_leg_duration_minutes is None:
        return options, 0
    preferred = [
        option
        for option in options
        if _option_matches_quality_filters(option, req, include_return=include_return)
    ]
    if not preferred:
        return options, 0
    return preferred, len(options) - len(preferred)


def _iter_iata_codes(value: Optional[str]) -> List[str]:
    if not value:
        return []
    out = []
    for item in str(value).split(","):
        code = item.strip().upper()
        if re.fullmatch(r"[A-Z]{3}", code):
            out.append(code)
    return out


def _first_iata(value: Optional[str]) -> Optional[str]:
    codes = _iter_iata_codes(value)
    return codes[0] if codes else None


def _provider_booking_urls(req: SmartFlightSearchRequest, parsed: ParsedFlightSearch, option: SmartFlightOption) -> Dict[str, str]:
    dep_city = parsed.departure_city or option.departure_city or "台北"
    urls = build_flight_booking_urls(
        req.query,
        f"{option.departure_date} 至 {option.return_date}",
        departure_city_guess=dep_city,
        outbound_date=option.departure_date,
        return_date=option.return_date,
    )
    if option.google_flights_url:
        urls["google_flights"] = option.google_flights_url
    return urls


def _provider_unavailable_response(
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    windows: List[CandidateWindow],
    provider: str,
    message: str,
    error_type: str,
    field: Optional[str] = None,
    warnings: Optional[List[str]] = None,
) -> SmartFlightSearchResponse:
    error: Dict[str, Any] = {"type": error_type, "provider": provider}
    if field:
        error["field"] = field
    urls = {}
    if parsed.fixed_departure_date and parsed.fixed_return_date:
        fallback_option = SmartFlightOption(
            rank=1,
            source=f"{provider}_fallback_links",
            departure_city=parsed.departure_city or "",
            destination_city=parsed.destination_city or "",
            departure_airports=parsed.departure_airports or "",
            arrival_airports=parsed.arrival_airports or "",
            departure_date=parsed.fixed_departure_date,
            return_date=parsed.fixed_return_date,
            nights=parsed.nights or 0,
            currency=req.currency,
        )
        urls = _provider_booking_urls(req, parsed, fallback_option)
        error["booking_urls"] = urls
    return SmartFlightSearchResponse(
        status="unavailable",
        message=message,
        parsed=parsed,
        candidate_windows=windows,
        errors=[error],
        warnings=list(warnings or []),
    )


@dataclass
class _PreparedSearch:
    parsed_constraints: _ParsedConstraints
    parsed: ParsedFlightSearch
    warnings: List[str]
    windows: List[CandidateWindow]
    searchable: List[CandidateWindow]
    error_response: Optional[SmartFlightSearchResponse] = None


def _prepare_provider_search(req: SmartFlightSearchRequest, provider: str) -> _PreparedSearch:
    parsed_constraints = _parse_request(req)
    parsed = parsed_constraints.parsed
    warnings = list(parsed_constraints.warnings)
    missing = []
    if not parsed.departure_city or not parsed.departure_airports:
        missing.append("departure_city")
    if not parsed.destination_city or not parsed.arrival_airports:
        missing.append("destination_city")
    if not parsed.year:
        missing.append("year/month")
    if not parsed.month:
        missing.append("month")
    if not parsed.nights:
        missing.append("nights or trip_days")
    if missing:
        return _PreparedSearch(
            parsed_constraints=parsed_constraints,
            parsed=parsed,
            warnings=warnings,
            windows=[],
            searchable=[],
            error_response=SmartFlightSearchResponse(
                status="error",
                message="Missing required search fields: " + ", ".join(missing),
                parsed=parsed,
                candidate_windows=[],
                errors=[{"type": "missing_fields", "provider": provider, "fields": missing}],
                warnings=warnings,
            ),
        )

    if parsed.fixed_departure_date and parsed.fixed_return_date:
        windows = _build_fixed_candidate_window(
            datetime.strptime(parsed.fixed_departure_date, "%Y-%m-%d").date(),
            datetime.strptime(parsed.fixed_return_date, "%Y-%m-%d").date(),
            parsed_constraints.unavailable_dates,
            parsed_constraints.earliest_departure,
        )
    else:
        windows = _build_candidate_windows(
            int(parsed.year),
            int(parsed.month),
            int(parsed.nights),
            parsed_constraints.unavailable_dates,
            parsed_constraints.earliest_departure,
            req.require_return_in_month,
            req.max_windows,
        )
    searchable = [w for w in windows if w.status == "candidate"]
    if not searchable:
        return _PreparedSearch(
            parsed_constraints=parsed_constraints,
            parsed=parsed,
            warnings=warnings,
            windows=windows,
            searchable=[],
            error_response=SmartFlightSearchResponse(
                status="error",
                message="No date windows remain after applying availability constraints.",
                parsed=parsed,
                candidate_windows=windows,
                errors=[{"type": "no_candidate_windows", "provider": provider}],
                warnings=warnings,
            ),
        )
    return _PreparedSearch(
        parsed_constraints=parsed_constraints,
        parsed=parsed,
        warnings=warnings,
        windows=windows,
        searchable=searchable,
    )


def _finalise_provider_response(
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    windows: List[CandidateWindow],
    searchable_count: int,
    provider: str,
    options: List[SmartFlightOption],
    errors: List[Dict[str, Any]],
    warnings: List[str],
) -> SmartFlightSearchResponse:
    if not options:
        return SmartFlightSearchResponse(
            status="error",
            message=f"{provider} did not return priced round-trip flight options.",
            parsed=parsed,
            candidate_windows=windows,
            searched_windows=searchable_count,
            errors=errors or [{"type": "no_priced_flights", "provider": provider}],
            warnings=warnings,
        )
    quality_options, dropped_for_quality = _prefer_quality_options(options, req, include_return=True)
    if dropped_for_quality:
        warnings.append(f"{provider} 已排除 {dropped_for_quality} 筆轉機或超長航段候選，優先顯示較合理的航班。")
    elif quality_options is options and (req.max_stops_per_leg is not None or req.max_leg_duration_minutes is not None):
        warnings.append(f"{provider} 找不到符合直飛/時長偏好的候選，已退回顯示原始最低價結果。")
    sorted_options = _sort_options(quality_options, req.include_checked_baggage)[: req.max_results]
    for idx, opt in enumerate(sorted_options, 1):
        opt.rank = idx
        opt.booking_urls = opt.booking_urls or _provider_booking_urls(req, parsed, opt)
        if not opt.google_flights_url:
            opt.google_flights_url = opt.booking_urls.get("google_flights") if opt.booking_urls else None
    return SmartFlightSearchResponse(
        status="success",
        message=f"{provider} found {len(sorted_options)} round-trip option(s); cheapest is {sorted_options[0].currency} {int(sorted_options[0].price or 0)}.",
        parsed=parsed,
        candidate_windows=windows,
        searched_windows=searchable_count,
        cheapest=sorted_options[0],
        options=sorted_options,
        errors=errors,
        warnings=warnings,
    )


def _hydrate_return_leg(option: SmartFlightOption, req: SmartFlightSearchRequest, parsed: ParsedFlightSearch) -> SmartFlightOption:
    if not option.departure_token:
        return option
    params = {
        "engine": "google_flights",
        "api_key": os.getenv("SERPAPI_API_KEY", ""),
        "hl": req.locale,
        "gl": req.google_country,
        "currency": req.currency,
        "type": "1",
        "sort_by": "2",
        "departure_id": parsed.departure_airports,
        "arrival_id": parsed.arrival_airports,
        "outbound_date": option.departure_date,
        "return_date": option.return_date,
        "adults": req.adults,
        "children": req.children,
        "bags": req.carry_on_bags,
        "departure_token": option.departure_token,
    }
    if req.no_cache:
        params["no_cache"] = "true"
    if req.deep_search:
        params["deep_search"] = "true"
    if req.show_hidden:
        params["show_hidden"] = "true"
    result = _search_google_flights(params)
    rows = _rows_from_result(result)
    if not rows:
        return option
    return_rows = []
    for row in rows:
        price = _coerce_price(row.get("price"))
        if price is None:
            continue
        return_rows.append((price, row))
    if not return_rows:
        return option
    price, row = min(return_rows, key=lambda item: item[0])
    option.return_leg = _leg_from_row(row)
    option.price = price
    option.booking_token = row.get("booking_token") or option.booking_token
    merged_extensions = list(option.extensions)
    for ext in row.get("extensions") or []:
        if str(ext) not in merged_extensions:
            merged_extensions.append(str(ext))
    option.extensions = merged_extensions
    signal, note = _checked_baggage_signal(option.extensions)
    option.checked_baggage_signal = signal
    option.checked_baggage_note = note
    return option


def _normalise_flight_number(value: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _flight_numbers_from_leg(leg: Optional[FlightLeg]) -> List[str]:
    if not leg:
        return []
    numbers: List[str] = []
    for seg in leg.segments or []:
        num = _normalise_flight_number(seg.get("flight_number"))
        if num:
            numbers.append(num)
    if not numbers:
        for num in str(leg.flight_number or "").split("+"):
            clean = _normalise_flight_number(num)
            if clean:
                numbers.append(clean)
    return numbers


def _row_matches_leg(row: Dict[str, Any], leg: Optional[FlightLeg]) -> bool:
    expected = _flight_numbers_from_leg(leg)
    actual = [
        _normalise_flight_number(seg.get("flight_number"))
        for seg in row.get("flights") or []
        if isinstance(seg, dict)
    ]
    actual = [num for num in actual if num]
    if expected and actual and expected == actual:
        return True

    row_leg = _leg_from_row(row)
    if not row_leg or not leg:
        return False
    return (
        str(row_leg.departure_time or "") == str(leg.departure_time or "")
        and str(row_leg.arrival_time or "") == str(leg.arrival_time or "")
        and str(row_leg.departure_airport or "") == str(leg.departure_airport or "")
        and str(row_leg.arrival_airport or "") == str(leg.arrival_airport or "")
    )


def _one_way_reference_price(
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    leg: Optional[FlightLeg],
    departure_id: Optional[str],
    arrival_id: Optional[str],
    outbound_date: str,
) -> Optional[float]:
    if not leg or not departure_id or not arrival_id:
        return None
    params: Dict[str, Any] = {
        "engine": "google_flights",
        "api_key": os.getenv("SERPAPI_API_KEY", ""),
        "hl": req.locale,
        "gl": req.google_country,
        "currency": req.currency,
        "type": "2",
        "sort_by": "2",
        "departure_id": departure_id,
        "arrival_id": arrival_id,
        "outbound_date": outbound_date,
        "adults": req.adults,
        "children": req.children,
        "bags": req.carry_on_bags,
    }
    if req.no_cache:
        params["no_cache"] = "true"
    if req.deep_search:
        params["deep_search"] = "true"
    if req.show_hidden:
        params["show_hidden"] = "true"
    result = _search_google_flights(params)
    rows = _rows_from_result(result)
    exact_prices = [
        _coerce_price(row.get("price"))
        for row in rows
        if _row_matches_leg(row, leg)
    ]
    exact_prices = [price for price in exact_prices if price is not None]
    if exact_prices:
        return min(exact_prices)
    return None


def _hydrate_leg_reference_prices(
    option: SmartFlightOption,
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
) -> SmartFlightOption:
    outbound_price = _one_way_reference_price(
        req,
        parsed,
        option.outbound,
        parsed.departure_airports,
        parsed.arrival_airports,
        option.departure_date,
    )
    return_price = _one_way_reference_price(
        req,
        parsed,
        option.return_leg,
        parsed.arrival_airports,
        parsed.departure_airports,
        option.return_date,
    )
    option.outbound_reference_price = outbound_price
    option.return_reference_price = return_price
    if outbound_price is not None or return_price is not None:
        option.price_breakdown_note = (
            "去程／返程為同航班的單程參考價；實際來回票價可能是套票價，"
            "不一定等於兩段單程相加。"
        )
    else:
        option.price_breakdown_note = "來源只回傳來回總價，未提供可驗證的去程／返程拆分。"
    return option


def _parse_iso_duration_minutes(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    s = str(value)
    days = re.search(r"(\d+)D", s)
    hours = re.search(r"(\d+)H", s)
    minutes = re.search(r"(\d+)M", s)
    total = 0
    if days:
        total += int(days.group(1)) * 24 * 60
    if hours:
        total += int(hours.group(1)) * 60
    if minutes:
        total += int(minutes.group(1))
    return total or None


def _format_provider_time(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return str(value)[:16].replace("T", " ")


def _leg_from_amadeus_itinerary(itinerary: Dict[str, Any]) -> Optional[FlightLeg]:
    raw_segments = itinerary.get("segments") or []
    segments: List[Dict[str, Any]] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            continue
        dep = seg.get("departure") or {}
        arr = seg.get("arrival") or {}
        carrier = seg.get("carrierCode") or (seg.get("operating") or {}).get("carrierCode")
        number = seg.get("number") or ""
        segments.append(
            {
                "airline": carrier,
                "flight_number": f"{carrier}{number}".strip() if carrier else str(number) or None,
                "departure_airport": dep.get("iataCode"),
                "arrival_airport": arr.get("iataCode"),
                "departure_time": _format_provider_time(dep.get("at")),
                "arrival_time": _format_provider_time(arr.get("at")),
                "duration_minutes": _parse_iso_duration_minutes(seg.get("duration")),
                "travel_class": None,
                "extensions": [],
            }
        )
    if not segments:
        return None
    first = segments[0]
    last = segments[-1]
    return FlightLeg(
        airline=first.get("airline"),
        flight_number=" + ".join(str(s.get("flight_number")) for s in segments if s.get("flight_number")) or None,
        departure_airport=first.get("departure_airport"),
        arrival_airport=last.get("arrival_airport"),
        departure_time=first.get("departure_time"),
        arrival_time=last.get("arrival_time"),
        duration_minutes=_parse_iso_duration_minutes(itinerary.get("duration")),
        stops=max(0, len(segments) - 1),
        segments=segments,
    )


def _amadeus_baggage_signal(offer: Dict[str, Any]) -> Tuple[str, str]:
    has_included = False
    saw_zero = False
    for traveler in offer.get("travelerPricings") or []:
        for fare_detail in traveler.get("fareDetailsBySegment") or []:
            bags = fare_detail.get("includedCheckedBags")
            if not isinstance(bags, dict):
                continue
            quantity = bags.get("quantity")
            weight = bags.get("weight")
            if (isinstance(quantity, int) and quantity > 0) or (isinstance(weight, int) and weight > 0):
                has_included = True
            elif quantity == 0:
                saw_zero = True
    if has_included:
        return "likely_included", "Amadeus fare details suggest checked baggage is included."
    if saw_zero:
        return "paid_or_not_included", "Amadeus fare details show zero included checked bags."
    return "unknown", "Amadeus did not return a reliable checked-baggage inclusion signal."


def _option_from_amadeus_offer(
    offer: Dict[str, Any],
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    window: CandidateWindow,
) -> Optional[SmartFlightOption]:
    price_obj = offer.get("price") or {}
    price = _coerce_price(price_obj.get("grandTotal") or price_obj.get("total"))
    if price is None:
        return None
    itineraries = offer.get("itineraries") or []
    outbound = _leg_from_amadeus_itinerary(itineraries[0]) if len(itineraries) >= 1 else None
    return_leg = _leg_from_amadeus_itinerary(itineraries[1]) if len(itineraries) >= 2 else None
    if req.require_return_leg and not return_leg:
        return None
    signal, note = _amadeus_baggage_signal(offer)
    if req.include_checked_baggage and req.strict_checked_baggage and signal == "paid_or_not_included":
        return None
    option = SmartFlightOption(
        rank=0,
        source="amadeus_flight_offers",
        departure_city=parsed.departure_city or "",
        destination_city=parsed.destination_city or "",
        departure_airports=parsed.departure_airports or "",
        arrival_airports=parsed.arrival_airports or "",
        departure_date=window.departure_date,
        return_date=window.return_date,
        nights=window.nights,
        price=price,
        currency=price_obj.get("currency") or req.currency,
        initial_roundtrip_price=price,
        outbound=outbound,
        return_leg=return_leg,
        total_duration_minutes=sum(
            x for x in [
                outbound.duration_minutes if outbound else None,
                return_leg.duration_minutes if return_leg else None,
            ]
            if isinstance(x, int)
        ) or None,
        extensions=[
            "Source: Amadeus Flight Offers Search",
            f"Validating airline(s): {', '.join(offer.get('validatingAirlineCodes') or [])}",
        ],
        checked_baggage_signal=signal,
        checked_baggage_note=note,
        booking_token=offer.get("id"),
    )
    option.booking_urls = _provider_booking_urls(req, parsed, option)
    option.google_flights_url = option.booking_urls.get("google_flights")
    return option


def _search_amadeus_provider(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    load_dotenv(override=True)
    prepared = _prepare_provider_search(req, "amadeus")
    if prepared.error_response:
        return prepared.error_response
    parsed = prepared.parsed
    warnings = list(prepared.warnings)
    if not os.getenv("AMADEUS_CLIENT_ID") or not os.getenv("AMADEUS_CLIENT_SECRET"):
        return _provider_unavailable_response(
            req,
            parsed,
            prepared.windows,
            "amadeus",
            "AMADEUS_CLIENT_ID / AMADEUS_CLIENT_SECRET is not configured.",
            "missing_api_key",
            "AMADEUS_CLIENT_ID,AMADEUS_CLIENT_SECRET",
            warnings,
        )
    try:
        token = get_amadeus_token()
    except Exception as exc:
        return _provider_unavailable_response(
            req,
            parsed,
            prepared.windows,
            "amadeus",
            f"Amadeus authentication failed: {exc}",
            "auth_error",
            warnings=warnings,
        )

    dep_codes = _iter_iata_codes(parsed.departure_airports)
    arr_codes = _iter_iata_codes(parsed.arrival_airports)
    if len(dep_codes) > 1 or len(arr_codes) > 1:
        warnings.append("Amadeus Flight Offers uses one airport code per request; multi-airport cities are searched as airport-code combinations.")

    base_url = os.getenv("AMADEUS_BASE_URL", "https://test.api.amadeus.com").rstrip("/")
    options: List[SmartFlightOption] = []
    errors: List[Dict[str, Any]] = []
    for window in prepared.searchable:
        for origin in dep_codes[:3]:
            for dest in arr_codes[:3]:
                params = {
                    "originLocationCode": origin,
                    "destinationLocationCode": dest,
                    "departureDate": window.departure_date,
                    "returnDate": window.return_date,
                    "adults": req.adults,
                    "currencyCode": req.currency,
                    "max": max(1, min(20, req.max_results * 3)),
                }
                if req.children:
                    params["children"] = req.children
                try:
                    resp = requests.get(
                        f"{base_url}/v2/shopping/flight-offers",
                        headers={"Authorization": f"Bearer {token}"},
                        params=params,
                        timeout=45,
                    )
                except requests.RequestException as exc:
                    errors.append({"type": "provider_exception", "provider": "amadeus", "message": str(exc), "window": window.model_dump()})
                    continue
                if resp.status_code != 200:
                    errors.append(
                        {
                            "type": "provider_http_error",
                            "provider": "amadeus",
                            "status_code": resp.status_code,
                            "message": resp.text[:400],
                            "window": window.model_dump(),
                        }
                    )
                    continue
                for offer in (resp.json().get("data") or []):
                    if not isinstance(offer, dict):
                        continue
                    opt = _option_from_amadeus_offer(offer, req, parsed, window)
                    if opt:
                        options.append(opt)
    return _finalise_provider_response(req, parsed, prepared.windows, len(prepared.searchable), "amadeus", options, errors, warnings)


def _leg_from_duffel_slice(slice_data: Dict[str, Any]) -> Optional[FlightLeg]:
    raw_segments = slice_data.get("segments") or []
    segments: List[Dict[str, Any]] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            continue
        marketing = seg.get("marketing_carrier") or {}
        operating = seg.get("operating_carrier") or {}
        carrier = marketing.get("iata_code") or operating.get("iata_code") or marketing.get("name") or operating.get("name")
        number = seg.get("marketing_carrier_flight_number") or seg.get("flight_number") or ""
        origin = seg.get("origin") or {}
        destination = seg.get("destination") or {}
        segments.append(
            {
                "airline": carrier,
                "flight_number": f"{carrier}{number}".strip() if carrier else str(number) or None,
                "departure_airport": origin.get("iata_code"),
                "arrival_airport": destination.get("iata_code"),
                "departure_time": _format_provider_time(seg.get("departing_at")),
                "arrival_time": _format_provider_time(seg.get("arriving_at")),
                "duration_minutes": _parse_iso_duration_minutes(seg.get("duration")),
                "travel_class": None,
                "extensions": [],
            }
        )
    if not segments:
        return None
    first = segments[0]
    last = segments[-1]
    duration = _parse_iso_duration_minutes(slice_data.get("duration"))
    if duration is None:
        duration = sum(s.get("duration_minutes") or 0 for s in segments) or None
    return FlightLeg(
        airline=first.get("airline"),
        flight_number=" + ".join(str(s.get("flight_number")) for s in segments if s.get("flight_number")) or None,
        departure_airport=first.get("departure_airport"),
        arrival_airport=last.get("arrival_airport"),
        departure_time=first.get("departure_time"),
        arrival_time=last.get("arrival_time"),
        duration_minutes=duration,
        stops=max(0, len(segments) - 1),
        segments=segments,
    )


def _duffel_baggage_signal(offer: Dict[str, Any]) -> Tuple[str, str]:
    text = json.dumps(offer, ensure_ascii=False).lower()
    if "checked" in text and ("included" in text or '"quantity":1' in text or '"quantity": 1' in text):
        return "likely_included", "Duffel response includes checked-baggage wording or quantity signals."
    if "checked" in text and ("not_included" in text or '"quantity":0' in text or '"quantity": 0' in text):
        return "paid_or_not_included", "Duffel response suggests checked baggage may not be included."
    return "unknown", "Duffel did not return a reliable checked-baggage inclusion signal."


def _option_from_duffel_offer(
    offer: Dict[str, Any],
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    window: CandidateWindow,
) -> Optional[SmartFlightOption]:
    price = _coerce_price(offer.get("total_amount") or offer.get("base_amount"))
    if price is None:
        return None
    slices = offer.get("slices") or []
    outbound = _leg_from_duffel_slice(slices[0]) if len(slices) >= 1 else None
    return_leg = _leg_from_duffel_slice(slices[1]) if len(slices) >= 2 else None
    if req.require_return_leg and not return_leg:
        return None
    signal, note = _duffel_baggage_signal(offer)
    if req.include_checked_baggage and req.strict_checked_baggage and signal == "paid_or_not_included":
        return None
    owner = offer.get("owner") or {}
    option = SmartFlightOption(
        rank=0,
        source="duffel",
        departure_city=parsed.departure_city or "",
        destination_city=parsed.destination_city or "",
        departure_airports=parsed.departure_airports or "",
        arrival_airports=parsed.arrival_airports or "",
        departure_date=window.departure_date,
        return_date=window.return_date,
        nights=window.nights,
        price=price,
        currency=offer.get("total_currency") or req.currency,
        initial_roundtrip_price=price,
        outbound=outbound,
        return_leg=return_leg,
        total_duration_minutes=sum(
            x for x in [
                outbound.duration_minutes if outbound else None,
                return_leg.duration_minutes if return_leg else None,
            ]
            if isinstance(x, int)
        ) or None,
        extensions=["Source: Duffel Offers", f"Owner: {owner.get('name') or owner.get('iata_code') or ''}".strip()],
        checked_baggage_signal=signal,
        checked_baggage_note=note,
        booking_token=offer.get("id"),
    )
    option.booking_urls = _provider_booking_urls(req, parsed, option)
    option.google_flights_url = option.booking_urls.get("google_flights")
    return option


def _search_duffel_provider(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    load_dotenv(override=True)
    prepared = _prepare_provider_search(req, "duffel")
    if prepared.error_response:
        return prepared.error_response
    parsed = prepared.parsed
    warnings = list(prepared.warnings)
    token = os.getenv("DUFFEL_ACCESS_TOKEN")
    if not token:
        return _provider_unavailable_response(
            req,
            parsed,
            prepared.windows,
            "duffel",
            "DUFFEL_ACCESS_TOKEN is not configured.",
            "missing_api_key",
            "DUFFEL_ACCESS_TOKEN",
            warnings,
        )
    origin = _first_iata(parsed.departure_airports)
    dest = _first_iata(parsed.arrival_airports)
    if not origin or not dest:
        return _provider_unavailable_response(
            req,
            parsed,
            prepared.windows,
            "duffel",
            "Duffel requires single IATA origin and destination codes.",
            "missing_iata",
            warnings=warnings,
        )
    if "," in (parsed.departure_airports or "") or "," in (parsed.arrival_airports or ""):
        warnings.append(f"Duffel search uses the first airport code only for multi-airport cities: {origin}->{dest}.")

    passengers = [{"type": "adult"} for _ in range(req.adults)]
    passengers.extend({"type": "child"} for _ in range(req.children))
    options: List[SmartFlightOption] = []
    errors: List[Dict[str, Any]] = []
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Duffel-Version": os.getenv("DUFFEL_VERSION", "v2"),
        "Authorization": f"Bearer {token}",
    }
    for window in prepared.searchable:
        body = {
            "data": {
                "slices": [
                    {"origin": origin, "destination": dest, "departure_date": window.departure_date},
                    {"origin": dest, "destination": origin, "departure_date": window.return_date},
                ],
                "passengers": passengers,
                "cabin_class": "economy",
            }
        }
        try:
            resp = requests.post(
                "https://api.duffel.com/air/offer_requests",
                params={"return_offers": "true", "supplier_timeout": os.getenv("DUFFEL_SUPPLIER_TIMEOUT_MS", "15000")},
                headers=headers,
                json=body,
                timeout=50,
            )
        except requests.RequestException as exc:
            errors.append({"type": "provider_exception", "provider": "duffel", "message": str(exc), "window": window.model_dump()})
            continue
        if resp.status_code not in (200, 201):
            errors.append(
                {
                    "type": "provider_http_error",
                    "provider": "duffel",
                    "status_code": resp.status_code,
                    "message": resp.text[:400],
                    "window": window.model_dump(),
                }
            )
            continue
        payload = resp.json()
        data = payload.get("data") or {}
        offers = data.get("offers") or payload.get("offers") or []
        if not offers and isinstance(data, list):
            offers = data
        for offer in offers:
            if not isinstance(offer, dict):
                continue
            opt = _option_from_duffel_offer(offer, req, parsed, window)
            if opt:
                options.append(opt)
    return _finalise_provider_response(req, parsed, prepared.windows, len(prepared.searchable), "duffel", options, errors, warnings)


def _kiwi_date(value: str) -> str:
    return datetime.strptime(value, "%Y-%m-%d").strftime("%d/%m/%Y")


def _kiwi_seconds_to_minutes(value: Any) -> Optional[int]:
    if isinstance(value, (int, float)):
        if value <= 0:
            return None
        return int(round(float(value) / 60))
    return None


def _kiwi_time_delta_minutes(start: Any, end: Any) -> Optional[int]:
    if not start or not end:
        return None
    try:
        start_dt = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
    except ValueError:
        return None
    minutes = int((end_dt - start_dt).total_seconds() // 60)
    return minutes if minutes > 0 else None


def _kiwi_flight_number(seg: Dict[str, Any]) -> Optional[str]:
    carrier = str(seg.get("airline") or seg.get("airline_iata") or "").strip().upper()
    raw_number = str(seg.get("flight_no") or seg.get("flightNumber") or seg.get("flight_number") or "").strip()
    if not raw_number:
        return carrier or None
    if carrier and not raw_number.upper().startswith(carrier):
        return f"{carrier}{raw_number}"
    return raw_number


def _kiwi_split_route(route: List[Dict[str, Any]], parsed: ParsedFlightSearch) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    if not route:
        return [], []
    if any("return" in seg for seg in route):
        outbound = [seg for seg in route if not bool(seg.get("return"))]
        inbound = [seg for seg in route if bool(seg.get("return"))]
        if outbound and inbound:
            return outbound, inbound

    arrival_codes = set(_iter_iata_codes(parsed.arrival_airports))
    for idx, seg in enumerate(route):
        if str(seg.get("flyTo") or "").upper() in arrival_codes:
            return route[: idx + 1], route[idx + 1 :]
    midpoint = len(route) // 2
    return route[:midpoint], route[midpoint:]


def _leg_from_kiwi_segments(raw_segments: List[Dict[str, Any]], duration_seconds: Any = None) -> Optional[FlightLeg]:
    segments: List[Dict[str, Any]] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            continue
        dep_time = _format_provider_time(seg.get("local_departure") or seg.get("utc_departure"))
        arr_time = _format_provider_time(seg.get("local_arrival") or seg.get("utc_arrival"))
        segments.append(
            {
                "airline": seg.get("airline"),
                "flight_number": _kiwi_flight_number(seg),
                "departure_airport": seg.get("flyFrom"),
                "arrival_airport": seg.get("flyTo"),
                "departure_time": dep_time,
                "arrival_time": arr_time,
                "duration_minutes": _kiwi_time_delta_minutes(seg.get("local_departure"), seg.get("local_arrival")),
                "travel_class": None,
                "extensions": [],
            }
        )
    if not segments:
        return None
    first = segments[0]
    last = segments[-1]
    duration = _kiwi_seconds_to_minutes(duration_seconds)
    if duration is None:
        duration = _kiwi_time_delta_minutes(
            raw_segments[0].get("local_departure") or raw_segments[0].get("utc_departure"),
            raw_segments[-1].get("local_arrival") or raw_segments[-1].get("utc_arrival"),
        )
    if duration is None:
        duration = sum(s.get("duration_minutes") or 0 for s in segments) or None
    return FlightLeg(
        airline=first.get("airline"),
        flight_number=" + ".join(str(s.get("flight_number")) for s in segments if s.get("flight_number")) or None,
        departure_airport=first.get("departure_airport"),
        arrival_airport=last.get("arrival_airport"),
        departure_time=first.get("departure_time"),
        arrival_time=last.get("arrival_time"),
        duration_minutes=duration,
        stops=max(0, len(segments) - 1),
        segments=segments,
    )


def _kiwi_baggage_signal(offer: Dict[str, Any]) -> Tuple[str, str]:
    bags_price = offer.get("bags_price")
    if isinstance(bags_price, dict) and bags_price:
        return "paid_or_not_included", "Kiwi response lists checked-bag prices separately, so base fare may not include checked baggage."
    text = json.dumps(offer.get("baglimit") or {}, ensure_ascii=False).lower()
    if text and ("hold" in text or "checked" in text):
        return "unknown", "Kiwi returned baggage limits but not whether checked baggage is included in the displayed fare."
    return "unknown", "Kiwi did not return a reliable checked-baggage inclusion signal."


def _option_from_kiwi_offer(
    offer: Dict[str, Any],
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    window: CandidateWindow,
) -> Optional[SmartFlightOption]:
    price = _coerce_price(offer.get("price"))
    if price is None:
        return None
    route = [seg for seg in offer.get("route") or [] if isinstance(seg, dict)]
    outbound_route, return_route = _kiwi_split_route(route, parsed)
    duration = offer.get("duration") or {}
    outbound = _leg_from_kiwi_segments(outbound_route, duration.get("departure") if isinstance(duration, dict) else None)
    return_leg = _leg_from_kiwi_segments(return_route, duration.get("return") if isinstance(duration, dict) else None)
    if req.require_return_leg and not return_leg:
        return None
    signal, note = _kiwi_baggage_signal(offer)
    if req.include_checked_baggage and req.strict_checked_baggage and signal == "paid_or_not_included":
        return None
    option = SmartFlightOption(
        rank=0,
        source="kiwi_tequila",
        departure_city=parsed.departure_city or "",
        destination_city=parsed.destination_city or "",
        departure_airports=parsed.departure_airports or "",
        arrival_airports=parsed.arrival_airports or "",
        departure_date=window.departure_date,
        return_date=window.return_date,
        nights=window.nights,
        price=price,
        currency=req.currency,
        initial_roundtrip_price=price,
        outbound=outbound,
        return_leg=return_leg,
        total_duration_minutes=sum(
            x for x in [
                outbound.duration_minutes if outbound else None,
                return_leg.duration_minutes if return_leg else None,
            ]
            if isinstance(x, int)
        ) or _kiwi_seconds_to_minutes(duration.get("total") if isinstance(duration, dict) else None),
        extensions=["Source: Kiwi.com Tequila Search"],
        checked_baggage_signal=signal,
        checked_baggage_note=note,
        booking_token=offer.get("booking_token") or offer.get("id"),
    )
    option.booking_urls = _provider_booking_urls(req, parsed, option)
    if offer.get("deep_link"):
        option.booking_urls["kiwi_deeplink"] = offer.get("deep_link")
    option.google_flights_url = option.booking_urls.get("google_flights")
    return option


def _search_kiwi_provider(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    load_dotenv(override=True)
    prepared = _prepare_provider_search(req, "kiwi")
    if prepared.error_response:
        return prepared.error_response
    parsed = prepared.parsed
    warnings = list(prepared.warnings)
    api_key = os.getenv("KIWI_TEQUILA_API_KEY") or os.getenv("TEQUILA_API_KEY")
    if not api_key:
        return _provider_unavailable_response(
            req,
            parsed,
            prepared.windows,
            "kiwi",
            "KIWI_TEQUILA_API_KEY is not configured.",
            "missing_api_key",
            "KIWI_TEQUILA_API_KEY",
            warnings,
        )
    if req.include_checked_baggage:
        warnings.append("Kiwi/Tequila usually returns base fare plus bag add-ons; checked baggage must be verified on the booking page.")

    base_url = os.getenv("KIWI_TEQUILA_BASE_URL", "https://tequila-api.kiwi.com").rstrip("/")
    partner_market = os.getenv("KIWI_TEQUILA_MARKET", "tw")
    locale = os.getenv("KIWI_TEQUILA_LOCALE", "tw")
    limit = max(5, min(50, req.max_results * 8))
    headers = {"apikey": api_key, "Accept": "application/json"}
    options: List[SmartFlightOption] = []
    errors: List[Dict[str, Any]] = []
    for window in prepared.searchable:
        params: Dict[str, Any] = {
            "fly_from": parsed.departure_airports,
            "fly_to": parsed.arrival_airports,
            "date_from": _kiwi_date(window.departure_date),
            "date_to": _kiwi_date(window.departure_date),
            "return_from": _kiwi_date(window.return_date),
            "return_to": _kiwi_date(window.return_date),
            "flight_type": "round",
            "adults": req.adults,
            "children": req.children,
            "selected_cabins": "M",
            "curr": req.currency,
            "locale": locale,
            "partner_market": partner_market,
            "sort": "price",
            "asc": 1,
            "limit": limit,
            "vehicle_type": "aircraft",
            "conn_on_diff_airport": 0,
            "ret_from_diff_airport": 0,
            "ret_to_diff_airport": 0,
        }
        if req.max_stops_per_leg is not None:
            params["max_sector_stopovers"] = req.max_stops_per_leg
            if req.max_stops_per_leg == 0:
                params["max_stopovers"] = 0
        if req.max_leg_duration_minutes is not None:
            params["max_fly_duration"] = max(1, int(req.max_leg_duration_minutes / 60))
        try:
            resp = requests.get(f"{base_url}/v2/search", headers=headers, params=params, timeout=45)
        except requests.RequestException as exc:
            safe_params = dict(params)
            errors.append({"type": "provider_exception", "provider": "kiwi", "message": str(exc), "window": window.model_dump(), "params": safe_params})
            continue
        if resp.status_code != 200:
            errors.append(
                {
                    "type": "provider_http_error",
                    "provider": "kiwi",
                    "status_code": resp.status_code,
                    "message": resp.text[:400],
                    "window": window.model_dump(),
                }
            )
            continue
        for offer in (resp.json().get("data") or []):
            if not isinstance(offer, dict):
                continue
            opt = _option_from_kiwi_offer(offer, req, parsed, window)
            if opt:
                options.append(opt)
    dedup: Dict[Tuple[str, str, Optional[float], str, str], SmartFlightOption] = {}
    for opt in options:
        outbound_num = opt.outbound.flight_number if opt.outbound else ""
        return_num = opt.return_leg.flight_number if opt.return_leg else ""
        key = (outbound_num or "", return_num or "", opt.price, opt.departure_date, opt.return_date)
        dedup[key] = opt
    return _finalise_provider_response(req, parsed, prepared.windows, len(prepared.searchable), "kiwi", list(dedup.values()), errors, warnings)


def _skyscanner_date(value: str) -> Dict[str, int]:
    y, m, d = value.split("-")
    return {"year": int(y), "month": int(m), "day": int(d)}


def _skyscanner_place_iata(place_id: Any, places: Dict[str, Any]) -> Optional[str]:
    if isinstance(place_id, dict):
        return place_id.get("iata") or place_id.get("iataCode") or place_id.get("entityId")
    if isinstance(place_id, str):
        place = places.get(place_id) or {}
        return place.get("iata") or place.get("iataCode") or place.get("displayCode") or place.get("name") or place_id
    return None


def _skyscanner_datetime(value: Any) -> Optional[str]:
    if not value:
        return None
    if isinstance(value, dict):
        y = value.get("year")
        m = value.get("month")
        d = value.get("day")
        h = value.get("hour", 0)
        minute = value.get("minute", 0)
        if y and m and d:
            return f"{int(y):04d}-{int(m):02d}-{int(d):02d} {int(h):02d}:{int(minute):02d}"
    return _format_provider_time(str(value))


def _leg_from_skyscanner_leg(
    leg_id: str,
    results: Dict[str, Any],
) -> Optional[FlightLeg]:
    legs = results.get("legs") or {}
    segments_map = results.get("segments") or {}
    carriers = results.get("carriers") or {}
    places = results.get("places") or {}
    leg = legs.get(leg_id) if isinstance(legs, dict) else None
    if not isinstance(leg, dict):
        return None
    raw_segments = leg.get("segments") or []
    if not raw_segments and leg.get("segmentIds"):
        raw_segments = [segments_map.get(sid) for sid in leg.get("segmentIds") or []]
    segments: List[Dict[str, Any]] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            continue
        carrier_id = seg.get("marketingCarrierId") or seg.get("operatingCarrierId") or seg.get("carrierId")
        carrier_obj = carriers.get(carrier_id) if isinstance(carriers, dict) else {}
        carrier = (
            (carrier_obj or {}).get("iata")
            or (carrier_obj or {}).get("alternateId")
            or (carrier_obj or {}).get("name")
            or carrier_id
        )
        origin = _skyscanner_place_iata(seg.get("originPlaceId") or seg.get("origin"), places)
        dest = _skyscanner_place_iata(seg.get("destinationPlaceId") or seg.get("destination"), places)
        segments.append(
            {
                "airline": carrier,
                "flight_number": str(seg.get("flightNumber") or seg.get("marketingFlightNumber") or "") or None,
                "departure_airport": origin,
                "arrival_airport": dest,
                "departure_time": _skyscanner_datetime(seg.get("departureDateTime") or seg.get("departure")),
                "arrival_time": _skyscanner_datetime(seg.get("arrivalDateTime") or seg.get("arrival")),
                "duration_minutes": seg.get("durationInMinutes") or seg.get("duration_minutes"),
                "travel_class": None,
                "extensions": [],
            }
        )
    if not segments:
        origin = _skyscanner_place_iata(leg.get("originPlaceId") or leg.get("origin"), places)
        dest = _skyscanner_place_iata(leg.get("destinationPlaceId") or leg.get("destination"), places)
        segments.append(
            {
                "airline": None,
                "flight_number": None,
                "departure_airport": origin,
                "arrival_airport": dest,
                "departure_time": _skyscanner_datetime(leg.get("departureDateTime") or leg.get("departure")),
                "arrival_time": _skyscanner_datetime(leg.get("arrivalDateTime") or leg.get("arrival")),
                "duration_minutes": leg.get("durationInMinutes") or leg.get("duration_minutes"),
                "travel_class": None,
                "extensions": [],
            }
        )
    first = segments[0]
    last = segments[-1]
    duration = leg.get("durationInMinutes") or sum(s.get("duration_minutes") or 0 for s in segments) or None
    return FlightLeg(
        airline=first.get("airline"),
        flight_number=" + ".join(str(s.get("flight_number")) for s in segments if s.get("flight_number")) or None,
        departure_airport=first.get("departure_airport"),
        arrival_airport=last.get("arrival_airport"),
        departure_time=first.get("departure_time"),
        arrival_time=last.get("arrival_time"),
        duration_minutes=duration,
        stops=max(0, len(segments) - 1),
        segments=segments,
    )


def _skyscanner_options_from_payload(
    payload: Dict[str, Any],
    req: SmartFlightSearchRequest,
    parsed: ParsedFlightSearch,
    window: CandidateWindow,
) -> List[SmartFlightOption]:
    content = payload.get("content") or {}
    results = content.get("results") or {}
    itineraries = results.get("itineraries") or {}
    cheapest_ids = [
        item.get("itineraryId")
        for item in ((content.get("sortingOptions") or {}).get("cheapest") or [])
        if isinstance(item, dict) and item.get("itineraryId")
    ]
    if isinstance(itineraries, dict):
        itinerary_items = []
        seen = set()
        for itinerary_id in cheapest_ids:
            if itinerary_id in itineraries:
                itinerary_items.append((itinerary_id, itineraries[itinerary_id]))
                seen.add(itinerary_id)
        for itinerary_id, itinerary in itineraries.items():
            if itinerary_id not in seen:
                itinerary_items.append((itinerary_id, itinerary))
    elif isinstance(itineraries, list):
        itinerary_items = [(str(i.get("id") or idx), i) for idx, i in enumerate(itineraries) if isinstance(i, dict)]
    else:
        itinerary_items = []

    options: List[SmartFlightOption] = []
    for itinerary_id, itinerary in itinerary_items:
        pricing_options = itinerary.get("pricingOptions") or []
        if not pricing_options:
            continue
        pricing = min(
            pricing_options,
            key=lambda p: _coerce_price((p.get("price") or {}).get("amount")) or float("inf"),
        )
        price = _coerce_price((pricing.get("price") or {}).get("amount"))
        if price is None:
            continue
        leg_ids = itinerary.get("legIds") or []
        outbound = _leg_from_skyscanner_leg(leg_ids[0], results) if len(leg_ids) >= 1 else None
        return_leg = _leg_from_skyscanner_leg(leg_ids[1], results) if len(leg_ids) >= 2 else None
        if req.require_return_leg and not return_leg:
            continue
        deep_link = None
        for item in pricing.get("items") or []:
            if isinstance(item, dict) and item.get("deepLink"):
                deep_link = item.get("deepLink")
                break
        option = SmartFlightOption(
            rank=0,
            source="skyscanner_live",
            departure_city=parsed.departure_city or "",
            destination_city=parsed.destination_city or "",
            departure_airports=parsed.departure_airports or "",
            arrival_airports=parsed.arrival_airports or "",
            departure_date=window.departure_date,
            return_date=window.return_date,
            nights=window.nights,
            price=price,
            currency=req.currency,
            initial_roundtrip_price=price,
            outbound=outbound,
            return_leg=return_leg,
            total_duration_minutes=sum(
                x for x in [
                    outbound.duration_minutes if outbound else None,
                    return_leg.duration_minutes if return_leg else None,
                ]
                if isinstance(x, int)
            ) or None,
            extensions=["Source: Skyscanner Live Prices"],
            checked_baggage_signal="unknown",
            checked_baggage_note="Skyscanner Live Prices baggage attributes require account enablement and may not be returned.",
            booking_token=str(itinerary_id),
        )
        option.booking_urls = _provider_booking_urls(req, parsed, option)
        if deep_link:
            option.booking_urls["skyscanner_deeplink"] = deep_link
        option.google_flights_url = option.booking_urls.get("google_flights")
        options.append(option)
    return options


def _search_skyscanner_provider(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    load_dotenv(override=True)
    prepared = _prepare_provider_search(req, "skyscanner")
    if prepared.error_response:
        return prepared.error_response
    parsed = prepared.parsed
    warnings = list(prepared.warnings)
    api_key = os.getenv("SKYSCANNER_API_KEY")
    if not api_key:
        return _provider_unavailable_response(
            req,
            parsed,
            prepared.windows,
            "skyscanner",
            "SKYSCANNER_API_KEY is not configured.",
            "missing_api_key",
            "SKYSCANNER_API_KEY",
            warnings,
        )
    origin = _first_iata(parsed.departure_airports)
    dest = _first_iata(parsed.arrival_airports)
    if not origin or not dest:
        return _provider_unavailable_response(
            req,
            parsed,
            prepared.windows,
            "skyscanner",
            "Skyscanner requires single IATA origin and destination codes.",
            "missing_iata",
            warnings=warnings,
        )
    if "," in (parsed.departure_airports or "") or "," in (parsed.arrival_airports or ""):
        warnings.append(f"Skyscanner Live search uses the first airport code only for multi-airport cities: {origin}->{dest}.")

    headers = {"x-api-key": api_key, "Content-Type": "application/json"}
    market = os.getenv("SKYSCANNER_MARKET", "TW")
    locale = os.getenv("SKYSCANNER_LOCALE", "zh-TW")
    base_url = os.getenv("SKYSCANNER_LIVE_BASE_URL", "https://partners.api.skyscanner.net/apiservices/v3/flights/live").rstrip("/")
    poll_attempts = max(0, min(5, int(os.getenv("SKYSCANNER_POLL_ATTEMPTS", "2"))))
    options: List[SmartFlightOption] = []
    errors: List[Dict[str, Any]] = []
    for window in prepared.searchable:
        body = {
            "query": {
                "market": market,
                "locale": locale,
                "currency": req.currency,
                "queryLegs": [
                    {"originPlaceId": {"iata": origin}, "destinationPlaceId": {"iata": dest}, "date": _skyscanner_date(window.departure_date)},
                    {"originPlaceId": {"iata": dest}, "destinationPlaceId": {"iata": origin}, "date": _skyscanner_date(window.return_date)},
                ],
                "cabinClass": "CABIN_CLASS_ECONOMY",
                "adults": req.adults,
                "childrenAges": [12 for _ in range(req.children)],
                "nearbyAirports": False,
            }
        }
        try:
            resp = requests.post(f"{base_url}/search/create", headers=headers, json=body, timeout=45)
        except requests.RequestException as exc:
            errors.append({"type": "provider_exception", "provider": "skyscanner", "message": str(exc), "window": window.model_dump()})
            continue
        if resp.status_code != 200:
            errors.append(
                {
                    "type": "provider_http_error",
                    "provider": "skyscanner",
                    "status_code": resp.status_code,
                    "message": resp.text[:400],
                    "window": window.model_dump(),
                }
            )
            continue
        payload = resp.json()
        options.extend(_skyscanner_options_from_payload(payload, req, parsed, window))
        session_token = payload.get("sessionToken")
        for _ in range(poll_attempts):
            if not session_token:
                break
            time.sleep(1)
            try:
                poll = requests.post(f"{base_url}/search/poll/{session_token}", headers=headers, timeout=45)
            except requests.RequestException as exc:
                errors.append({"type": "provider_exception", "provider": "skyscanner_poll", "message": str(exc), "window": window.model_dump()})
                break
            if poll.status_code != 200:
                errors.append(
                    {
                        "type": "provider_http_error",
                        "provider": "skyscanner_poll",
                        "status_code": poll.status_code,
                        "message": poll.text[:400],
                        "window": window.model_dump(),
                    }
                )
                break
            options.extend(_skyscanner_options_from_payload(poll.json(), req, parsed, window))
    dedup: Dict[Tuple[str, str, Optional[float], str, str], SmartFlightOption] = {}
    for opt in options:
        outbound_num = opt.outbound.flight_number if opt.outbound else ""
        return_num = opt.return_leg.flight_number if opt.return_leg else ""
        key = (outbound_num or "", return_num or "", opt.price, opt.departure_date, opt.return_date)
        dedup[key] = opt
    return _finalise_provider_response(req, parsed, prepared.windows, len(prepared.searchable), "skyscanner", list(dedup.values()), errors, warnings)


def _provider_result(provider: str, response: SmartFlightSearchResponse) -> FlightProviderResult:
    return FlightProviderResult(
        provider=provider,
        status=response.status,
        message=response.message,
        cheapest=response.cheapest,
        options=response.options,
        searched_windows=response.searched_windows,
        errors=response.errors,
        warnings=response.warnings,
    )


def _compare_price_key(option: SmartFlightOption, requested_currency: str) -> Tuple[int, float, int]:
    currency_rank = 0 if (option.currency or "").upper() == (requested_currency or "").upper() else 1
    return (
        currency_rank,
        option.price if option.price is not None else float("inf"),
        option.total_duration_minutes if option.total_duration_minutes is not None else 999999,
    )


@router.post("/cheapest", response_model=SmartFlightSearchResponse)
async def search_cheapest_roundtrip_flights(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    load_dotenv(override=True)
    parsed_constraints = _parse_request(req)
    parsed = parsed_constraints.parsed
    warnings = list(parsed_constraints.warnings)
    errors: List[Dict[str, Any]] = []
    print(
        "--- Smart Flight Search parsed:",
        parsed.model_dump(exclude={"availability_rules"}),
        "---",
    )

    missing = []
    if not parsed.departure_city or not parsed.departure_airports:
        missing.append("departure_city")
    if not parsed.destination_city or not parsed.arrival_airports:
        missing.append("destination_city")
    if not parsed.year:
        missing.append("year/month")
    if not parsed.month:
        missing.append("month")
    if not parsed.nights:
        missing.append("nights or trip_days")
    if missing:
        print("--- Smart Flight Search error: missing fields:", missing, "---")
        return SmartFlightSearchResponse(
            status="error",
            message="Missing required search fields: " + ", ".join(missing),
            parsed=parsed,
            candidate_windows=[],
            errors=[{"type": "missing_fields", "fields": missing}],
            warnings=warnings,
        )

    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        print("--- Smart Flight Search error: SERPAPI_API_KEY is not configured ---")
        return SmartFlightSearchResponse(
            status="error",
            message="SERPAPI_API_KEY is not configured.",
            parsed=parsed,
            candidate_windows=[],
            errors=[{"type": "missing_api_key", "field": "SERPAPI_API_KEY"}],
            warnings=warnings,
        )

    if parsed.fixed_departure_date and parsed.fixed_return_date:
        windows = _build_fixed_candidate_window(
            datetime.strptime(parsed.fixed_departure_date, "%Y-%m-%d").date(),
            datetime.strptime(parsed.fixed_return_date, "%Y-%m-%d").date(),
            parsed_constraints.unavailable_dates,
            parsed_constraints.earliest_departure,
        )
    else:
        windows = _build_candidate_windows(
            int(parsed.year),
            int(parsed.month),
            int(parsed.nights),
            parsed_constraints.unavailable_dates,
            parsed_constraints.earliest_departure,
            req.require_return_in_month,
            req.max_windows,
        )
    searchable = [w for w in windows if w.status == "candidate"]
    print("--- Smart Flight Search candidate windows:", [w.model_dump() for w in windows[:5]], "---")
    if not searchable:
        print("--- Smart Flight Search error: no candidate windows ---")
        return SmartFlightSearchResponse(
            status="error",
            message="No date windows remain after applying availability constraints.",
            parsed=parsed,
            candidate_windows=windows,
            errors=[{"type": "no_candidate_windows"}],
            warnings=warnings,
        )

    outbound_candidates: List[SmartFlightOption] = []
    for window in searchable:
        params = _serpapi_params(req, parsed, window)
        safe_params = dict(params)
        safe_params.pop("api_key", None)
        try:
            result = _search_google_flights(params)
        except Exception as exc:
            errors.append({"type": "serpapi_exception", "window": window.model_dump(), "message": str(exc), "params": safe_params})
            continue
        if result.get("error"):
            errors.append({"type": "serpapi_error", "window": window.model_dump(), "message": result.get("error"), "params": safe_params})
            continue
        google_url = ((result.get("search_metadata") or {}).get("google_flights_url"))
        window_options = []
        for row in _rows_from_result(result):
            opt = _option_from_row(row, req, parsed, window, google_url)
            if opt:
                window_options.append(opt)
        if not window_options:
            errors.append({"type": "no_priced_flights", "window": window.model_dump(), "params": safe_params})
            continue
        quality_window_options, _ = _prefer_quality_options(window_options, req, include_return=False)
        outbound_candidates.extend(_sort_options(quality_window_options, req.include_checked_baggage)[: req.outbound_candidates_per_window])

    if not outbound_candidates:
        print("--- Smart Flight Search error: no priced flights:", errors[:5], "---")
        return SmartFlightSearchResponse(
            status="error",
            message="No priced round-trip flights were found for the candidate windows.",
            parsed=parsed,
            candidate_windows=windows,
            searched_windows=len(searchable),
            errors=errors,
            warnings=warnings,
        )

    options = _sort_options(outbound_candidates, req.include_checked_baggage)[: req.max_outbound_candidates]
    hydrate_count = min(req.hydrate_return_top_n, len(options))
    for idx in range(hydrate_count):
        try:
            options[idx] = _hydrate_return_leg(options[idx], req, parsed)
        except Exception as exc:
            errors.append(
                {
                    "type": "return_hydration_error",
                    "departure_date": options[idx].departure_date,
                    "return_date": options[idx].return_date,
                    "message": str(exc),
                }
            )
    if req.require_return_leg:
        options_with_return = [opt for opt in options if opt.return_leg]
        dropped = len(options) - len(options_with_return)
        if dropped > 0:
            warnings.append(f"已排除 {dropped} 筆未取得返程明細的候選航班。")
        if not options_with_return:
            print("--- Smart Flight Search error: no return-leg details:", errors[:5], "---")
            return SmartFlightSearchResponse(
                status="error",
                message="No return-leg details were found for the candidate outbound flights.",
                parsed=parsed,
                candidate_windows=windows,
                searched_windows=len(searchable),
                errors=errors + [{"type": "no_return_leg_details"}],
                warnings=warnings,
            )
        options = options_with_return
    quality_options, dropped_for_quality = _prefer_quality_options(options, req, include_return=True)
    if dropped_for_quality:
        warnings.append(f"已排除 {dropped_for_quality} 筆轉機或超長航段候選，優先顯示較合理的直飛/短時長航班。")
        options = quality_options
    elif quality_options is options and (req.max_stops_per_leg is not None or req.max_leg_duration_minutes is not None):
        warnings.append("找不到符合直飛/時長偏好的候選，已退回顯示原始最低價結果。")
    options = _sort_options(options, req.include_checked_baggage)[: req.max_results]
    leg_price_count = min(req.hydrate_leg_prices_top_n, len(options))
    for idx in range(leg_price_count):
        try:
            options[idx] = _hydrate_leg_reference_prices(options[idx], req, parsed)
        except Exception as exc:
            options[idx].price_breakdown_note = "來源只回傳來回總價，去程／返程拆分暫時無法驗證。"
            errors.append(
                {
                    "type": "leg_price_hydration_error",
                    "departure_date": options[idx].departure_date,
                    "return_date": options[idx].return_date,
                    "message": str(exc),
                }
            )
    for idx, opt in enumerate(options, 1):
        opt.rank = idx
        opt.booking_urls = opt.booking_urls or _provider_booking_urls(req, parsed, opt)
        if opt.google_flights_url:
            opt.booking_urls["google_flights"] = opt.google_flights_url
        else:
            opt.google_flights_url = opt.booking_urls.get("google_flights")

    print(
        "--- Smart Flight Search success:",
        {"options": len(options), "cheapest": options[0].price, "currency": options[0].currency},
        "---",
    )
    return SmartFlightSearchResponse(
        status="success",
        message=f"Found {len(options)} round-trip option(s); cheapest is {options[0].currency} {int(options[0].price or 0)}.",
        parsed=parsed,
        candidate_windows=windows,
        searched_windows=len(searchable),
        cheapest=options[0],
        options=options,
        errors=errors,
        warnings=warnings,
    )


@router.post("/serpapi/cheapest", response_model=SmartFlightSearchResponse)
async def search_serpapi_cheapest_roundtrip_flights(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    return await search_cheapest_roundtrip_flights(req)


@router.post("/amadeus/cheapest", response_model=SmartFlightSearchResponse)
async def search_amadeus_cheapest_roundtrip_flights(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    return _search_amadeus_provider(req)


@router.post("/duffel/cheapest", response_model=SmartFlightSearchResponse)
async def search_duffel_cheapest_roundtrip_flights(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    return _search_duffel_provider(req)


@router.post("/kiwi/cheapest", response_model=SmartFlightSearchResponse)
async def search_kiwi_cheapest_roundtrip_flights(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    return _search_kiwi_provider(req)


@router.post("/skyscanner/cheapest", response_model=SmartFlightSearchResponse)
async def search_skyscanner_cheapest_roundtrip_flights(req: SmartFlightSearchRequest) -> SmartFlightSearchResponse:
    return _search_skyscanner_provider(req)


@router.post("/compare", response_model=FlightCompareResponse)
async def compare_cheapest_roundtrip_flights(req: SmartFlightSearchRequest) -> FlightCompareResponse:
    load_dotenv(override=True)
    prepared = _prepare_provider_search(req, "compare")
    parsed = prepared.parsed
    if prepared.error_response:
        return FlightCompareResponse(
            status=prepared.error_response.status,
            message=prepared.error_response.message,
            parsed=parsed,
            candidate_windows=prepared.error_response.candidate_windows,
            errors=prepared.error_response.errors,
            warnings=prepared.error_response.warnings,
        )

    secondary_req = req
    compare_warnings: List[str] = []
    if not (parsed.fixed_departure_date and parsed.fixed_return_date):
        secondary_window_cap = max(1, int(os.getenv("FLIGHT_COMPARE_SECONDARY_MAX_WINDOWS", "7")))
        if req.max_windows > secondary_window_cap:
            secondary_req = req.model_copy(update={"max_windows": secondary_window_cap})
            compare_warnings.append(
                f"未指定固定去回日期時，Amadeus/Skyscanner/Kiwi 先抽樣前 {secondary_window_cap} 個日期窗以控制 API 額度；"
                "若要精準四源比價，請輸入固定去程與返程日期。"
            )

    provider_responses: List[Tuple[str, SmartFlightSearchResponse]] = [
        ("serpapi_google_flights", await search_cheapest_roundtrip_flights(req)),
        ("amadeus", _search_amadeus_provider(secondary_req)),
        ("skyscanner", _search_skyscanner_provider(secondary_req)),
        ("kiwi", _search_kiwi_provider(secondary_req)),
    ]
    providers = [_provider_result(provider, response) for provider, response in provider_responses]

    warnings: List[str] = list(compare_warnings)
    errors: List[Dict[str, Any]] = []
    provider_cheapest: List[SmartFlightOption] = []
    comparable_options: List[SmartFlightOption] = []
    unavailable_summaries: List[str] = []
    for provider, response in provider_responses:
        warnings.extend(response.warnings or [])
        for err in response.errors or []:
            errors.append({"provider": provider, **err})
        if response.status == "success" and response.cheapest and response.cheapest.price is not None:
            provider_cheapest.append(response.cheapest)
            comparable_options.extend([opt for opt in response.options if opt.price is not None])
        else:
            unavailable_summaries.append(f"{provider}: {response.message}")

    print(
        "--- Flight Compare provider summary:",
        [
            {
                "provider": provider,
                "status": response.status,
                "options": len(response.options or []),
                "cheapest": response.cheapest.price if response.cheapest else None,
            }
            for provider, response in provider_responses
        ],
        "---",
    )

    if comparable_options:
        if unavailable_summaries:
            warnings.append(
                "部分機票來源未回傳可計價航班："
                + "；".join(unavailable_summaries)
            )
        currency_mismatches = sorted({o.currency for o in comparable_options if (o.currency or "").upper() != req.currency.upper()})
        if currency_mismatches:
            warnings.append(
                "部分 provider 回傳非指定幣別，聚合排序會先列指定幣別再列其他幣別："
                + ", ".join(currency_mismatches)
            )
        deduped: Dict[Tuple[str, str, str, str, str, Optional[float], str], SmartFlightOption] = {}
        for opt in comparable_options:
            outbound_num = opt.outbound.flight_number if opt.outbound else ""
            return_num = opt.return_leg.flight_number if opt.return_leg else ""
            key = (
                opt.source or "",
                opt.departure_date,
                opt.return_date,
                outbound_num or "",
                return_num or "",
                opt.price,
                opt.currency or "",
            )
            deduped[key] = opt
        options = sorted(deduped.values(), key=lambda opt: _compare_price_key(opt, req.currency))[: req.max_results]
        for idx, opt in enumerate(options, 1):
            opt.rank = idx
        return FlightCompareResponse(
            status="success",
            message=f"Compared {len(provider_responses)} provider(s); {len(provider_cheapest)} returned priced round-trip options.",
            parsed=parsed,
            candidate_windows=prepared.windows,
            searched_windows=len(prepared.searchable),
            cheapest=options[0],
            options=options,
            providers=providers,
            errors=errors,
            warnings=warnings,
        )

    return FlightCompareResponse(
        status="error",
        message="No provider returned priced round-trip flight options.",
        parsed=parsed,
        candidate_windows=prepared.windows,
        searched_windows=len(prepared.searchable),
        providers=providers,
        errors=errors or [{"type": "no_provider_results"}],
        warnings=warnings,
    )


app = FastAPI(title="Smart Flight Search API")
app.include_router(router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8002)
