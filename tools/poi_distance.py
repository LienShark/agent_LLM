"""
景點間距離估算（免費、無 API Key）
- 地理編碼：OpenStreetMap Nominatim（需合理 User-Agent）
- 路網距離：OSRM 公開示範伺服器（失敗時改為 Haversine 直線距離）

可作為「行程動線最佳化」的參考，非商業級導航精度。
"""
from __future__ import annotations

import logging
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_ROUTE_URL = "https://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}"

# 讓 Nominatim 較容易命中（中文地名 + 英文地區）
_LANDMARK_HINTS: List[Tuple[str, str]] = [
    (r"(?i)busan\s+tower|釜山塔", "Busan Tower"),
    (r"(?i)haeundae|海雲台|海雲臺", "Haeundae Beach Busan"),
    (r"(?i)hwangnyeong|荒嶺山|荒岭山|黃嶺山", "Hwangnyeongsan Mountain Busan"),
    (r"(?i)gimhae|金海|gimhae\s+airport|金海機場|金海國際機場", "Gimhae International Airport"),
    # 「food street」易誤編碼到他國；改用明確地標
    (r"(?i)pork\s+soup|湯飯|豬肉湯飯|국밥|dwaeji", "Seomyeon Station Busan"),
    (r"(?i)hotteok|糖餅|호떡", "Biff Square Busan"),
    (r"(?i)milmyeon|冷麵|밀면|小麦麵|小麥麵", "Jeonpo Cafe Street Busan"),
    (r"(?i)gwangalli|廣安里|广安里|廣安", "Gwangalli Beach Busan"),
    (r"(?i)gukje|國際市場|国际市場", "Gukje Market Busan"),
    (r"(?i)gamcheon|甘川", "Gamcheon Culture Village Busan"),
    (r"(?i)nampo|南浦", "Nampo-dong Busan"),
    (r"(?i)bbq|燒肉|烤肉|korean\s+bbq", "Gwangalli Beach Busan"),
    # 首爾常見活動／商圈（Nominatim 對中文整句易失敗）
    (r"(?i)seoul\s*land|首爾樂園|首爾陸地", "Seoul Land Theme Park"),
    (r"(?i)olympic\s*park|奧林匹克公園", "Olympic Park Seoul"),
    (r"(?i)han\s*river|漢江|漢江公園", "Yeouido Hangang Park Seoul"),
    (r"(?i)kukkiwon|國技院|跆拳道", "Kukkiwon Seoul"),
    (r"(?i)hongdae|弘大", "Hongdae Seoul"),
    (r"(?i)myeongdong|明洞", "Myeongdong Seoul"),
    (r"(?i)sinchon|新村", "Sinchon Station Seoul"),
    (r"(?i)gangnam|江南", "Gangnam Station Seoul"),
    (r"(?i)itaewon|梨泰院", "Itaewon Seoul"),
    (r"(?i)gimpo|金浦|gimpo\s*airport", "Gimpo International Airport"),
    (r"(?i)incheon\s*airport|仁川機場|仁川國際", "Incheon International Airport Terminal 1"),
    (r"(?i)lotte\s*world|樂天世界", "Lotte World Seoul"),
    (r"(?i)namsan|南山塔|n\s*首爾塔|N Seoul", "N Seoul Tower"),
    (r"(?i)bukchon|北村韓屋|北村", "Bukchon Hanok Village"),
    (r"(?i)dongdaemun|東大門", "Dongdaemun Design Plaza"),
    (r"(?i)insadong|仁寺洞", "Insadong Seoul"),
    (r"(?i)酷航|scoot|tr\s*872", "Incheon International Airport Terminal 1"),
]


def normalize_label_for_geocode(raw: str, city_key: str) -> str:
    """
    將行程列（中文／英文敘述）縮成較適合 Nominatim 的地名，避免整句去查而失敗。
    """
    if not isinstance(raw, str):
        return ""
    t = raw.strip()
    t = re.sub(r"^•\s*", "", t)
    # 中英時段前綴
    t = re.sub(
        r"^(早上|上午|中午|下午|傍晚|晚上|清晨|早餐|午餐|晚餐)\s*[:：]?\s*\d{0,2}:?\d{0,2}\s*",
        "",
        t,
        flags=re.UNICODE,
    )
    t = re.sub(
        r"(?i)^(morning|noon|afternoon|evening|night|early\s+morning)\s*[:：]?\s*\d{0,2}:?\d{0,2}\s*",
        "",
        t,
    )
    t = re.sub(r"^[^：:]{0,12}[：:]\s*", "", t)
    t = re.sub(r"（[^）]*）|\([^)]*\)", "", t).strip()

    m_in = re.search(r"在\s*([^，。；;\n]{1,36}?)\s*(?:享用|品嘗|吃)", raw) or re.search(
        r"在\s*([^，。；;\n]{1,36}?)\s*(?:享用|品嘗|吃)", t
    )
    if m_in:
        loc = m_in.group(1).strip()
        if re.search(r"廣安|gwangal", loc, re.I):
            return "Gwangalli Beach Busan"
        if re.search(r"國際市場|gukje", loc, re.I):
            return "Gukje Market Busan"
        if re.search(r"南浦", loc):
            return "Nampo-dong Busan"
        if re.search(r"海雲台|海雲臺", loc):
            return "Haeundae Beach Busan"

    if re.search(r"夜間人氣|夜間活動|夜生活觀光|夜景.*體驗", raw) or re.search(
        r"夜間人氣|夜生活", t
    ):
        return "Gwangalli Beach Busan"

    # 航班抵達（釜山 / Busan）→ 金海機場（市區動線以機場為起點較穩）
    if re.search(
        r"(?is)(搭(?:乘|機)|搭乘|航班|真航空|廉航|航空|Jin\s*Air|flight|fly|帶你搭機|抵達|飛往).*(釜山|busan)",
        t,
    ) or re.search(r"(?i)fly\s+.+\s+to\s+busan", t):
        return "Gimhae International Airport"
    if ("釜山" in t or re.search(r"(?i)busan", t)) and re.search(
        r"(?i)(lj|oz|ke|機場|airport|航班|flight|抵達)", t
    ):
        return "Gimhae International Airport"

    # 抵達首爾／仁川／金浦（酷航等）
    if re.search(
        r"(?is)(抵達|到達|入境|抵|飛抵).*(首爾|首尔|仁川|金浦|seoul|incheon|gimpo)",
        raw,
    ) or re.search(r"(?i)(arrive|arrival|land)\s+(in|at)\s+seoul", t):
        if re.search(r"(?i)gimpo|金浦", raw + t):
            return "Gimpo International Airport"
        return "Incheon International Airport Terminal 1"

    # 動詞剥離（中英）
    # check\s*into 須排在 check\s*in 之前，否則「Check into」會被誤截成「to …」
    m_hotel = re.match(
        r"(?i)^(入住|辦理入住|check\s*-?\s*into|check\s*-?\s*in)\s*(.+)$",
        t,
    )
    if m_hotel:
        t = m_hotel.group(2).strip()
    m_visit = re.match(r"(?i)^(visit|參觀|前往|遊覽|探訪|逛逛)\s*(.+)$", t)
    if m_visit:
        t = m_visit.group(2).strip()
    m_eat = re.match(r"(?i)^(品嚐|品嘗|享用|吃|嚐|taste|enjoy)\s*(.+)$", t)
    if m_eat:
        t = m_eat.group(2).strip()
    m_exp = re.match(r"(?i)^(explore)\s*(.+)$", t)
    if m_exp:
        t = m_exp.group(2).strip()

    # 知名景點別名（比對原始列與剥離動詞後字串）
    for pat, replacement in _LANDMARK_HINTS:
        if re.search(pat, raw) or re.search(pat, t):
            return replacement

    # 夜景敘述
    if re.search(r"(?i)night\s*(view|scenery|景|夜景)|釜山夜景|夜空", raw) or re.search(
        r"(?i)night\s*(view|scenery|景)|夜景", t
    ):
        return "Gwangalli Beach Busan"

    # 過長敘述：取前段或逗號前
    if len(t) > 60:
        t = re.split(r"[，,。;\n]", t)[0].strip()[:80]

    return t.strip()


CITY_GEO_SUFFIX: Dict[str, str] = {
    "台北": "Taipei Taiwan",
    "新北": "New Taipei Taiwan",
    "桃園": "Taoyuan Taiwan",
    "台中": "Taichung Taiwan",
    "臺中": "Taichung Taiwan",
    "台南": "Tainan Taiwan",
    "臺南": "Tainan Taiwan",
    "高雄": "Kaohsiung Taiwan",
    "基隆": "Keelung Taiwan",
    "新竹": "Hsinchu Taiwan",
    "嘉義": "Chiayi Taiwan",
    "花蓮": "Hualien Taiwan",
    "台東": "Taitung Taiwan",
    "澎湖": "Penghu Taiwan",
    "金門": "Kinmen Taiwan",
    "東京": "Tokyo Japan",
    "大阪": "Osaka Japan",
    "沖繩": "Okinawa Japan",
    "福岡": "Fukuoka Japan",
    "札幌": "Sapporo Japan",
    "名古屋": "Nagoya Japan",
    "首爾": "Seoul South Korea",
    "首尔": "Seoul South Korea",
    "釜山": "Busan South Korea",
    "香港": "Hong Kong",
    "新加坡": "Singapore",
    "曼谷": "Bangkok Thailand",
}

# 同城連續景點合理直線距離上限（km）；超過表示編碼錯誤或 OSRM 異常，改走保守估算
_METRO_MAX_STRAIGHT_KM: Dict[str, float] = {
    "釜山": 90.0,
    "首爾": 95.0,
    "首尔": 95.0,
    "東京": 120.0,
    "大阪": 95.0,
    "福岡": 80.0,
    "台北": 70.0,
    "台中": 75.0,
    "高雄": 70.0,
    "香港": 60.0,
    "新加坡": 55.0,
    "曼谷": 90.0,
}


def metro_straight_cap_km(city_key: str) -> float:
    ck = (city_key or "").replace("臺", "台")
    return _METRO_MAX_STRAIGHT_KM.get(ck, 140.0)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


_last_nominatim_ts: float = 0.0
_GEOCODE_HIT_CACHE: Dict[str, Tuple[float, float]] = {}


def _geocode_google(address: str) -> Optional[Tuple[float, float]]:
    """若設定 GOOGLE_MAPS_API_KEY，優先用 Google Geocoding（對中文／韓文店名較友善）。"""
    key = (os.getenv("GOOGLE_MAPS_API_KEY") or "").strip()
    if not key or not (address or "").strip():
        return None
    try:
        r = requests.get(
            "https://maps.googleapis.com/maps/api/geocode/json",
            params={"address": address, "key": key, "language": "zh-TW"},
            timeout=12,
        )
        r.raise_for_status()
        data = r.json()
        if data.get("status") not in ("OK", "ZERO_RESULTS"):
            logger.debug("google geocode status %s", data.get("status"))
        res = data.get("results") or []
        if not res:
            return None
        loc = res[0].get("geometry", {}).get("location") or {}
        lat, lon = loc.get("lat"), loc.get("lng")
        if lat is None or lon is None:
            return None
        return float(lat), float(lon)
    except (requests.RequestException, ValueError, TypeError, KeyError) as e:
        logger.debug("google geocode fail: %s", e)
        return None


def _nominatim_throttle() -> None:
    """Nominatim 使用政策建議 ≤1 次／秒；避免連續查景點被拒。"""
    global _last_nominatim_ts
    now = time.monotonic()
    wait = 1.05 - (now - _last_nominatim_ts)
    if wait > 0:
        time.sleep(wait)
    _last_nominatim_ts = time.monotonic()


def _geocode_query_variants(name: str, city_hint: str, city_key: str) -> List[str]:
    base = (name or "").strip()
    if not base:
        return []
    seen: set[str] = set()
    out: List[str] = []

    def add(q: str) -> None:
        q = q.strip()
        if q and q not in seen:
            seen.add(q)
            out.append(q)

    ch = (city_hint or "").strip()
    suf = CITY_GEO_SUFFIX.get(city_key, "")
    # 英文地名＋英語地區尾碼通常較容易命中
    if suf:
        add(f"{base}, {suf}")
    if ch:
        add(f"{base}, {ch}")
    add(base)
    return out


def geocode_place(
    name: str,
    city_hint: str = "",
    city_key: str = "",
) -> Optional[Tuple[float, float]]:
    """回傳 (lat, lon)；會多組查詢字串並節流；成功結果快取以降低 Nominatim 壓力。"""
    for q in _geocode_query_variants(name, city_hint, city_key):
        ckey = f"{city_key}\x00{q}"
        hit = _GEOCODE_HIT_CACHE.get(ckey)
        if hit is not None:
            return hit
        g = _geocode_google(q)
        if g:
            _GEOCODE_HIT_CACHE[ckey] = g
            return g
        _nominatim_throttle()
        try:
            r = requests.get(
                NOMINATIM_URL,
                params={"q": q, "format": "json", "limit": 1},
                headers={"User-Agent": "TravelAgentCourse/1.1 (student project; contact: local-dev)"},
                timeout=14,
            )
            r.raise_for_status()
            data = r.json()
            if data:
                lat = float(data[0]["lat"])
                lon = float(data[0]["lon"])
                coord = (lat, lon)
                _GEOCODE_HIT_CACHE[ckey] = coord
                return coord
        except (requests.RequestException, ValueError, KeyError, IndexError) as e:
            logger.debug("geocode fail %s: %s", q, e)
    return None


def _accommodation_or_obscure_fallback(
    raw_label: str,
    normalized: str,
    city_key: str,
) -> Optional[Tuple[float, float]]:
    """民宿／小型飯店名在 Nominatim 常查無，改用該城知名地標估算市區約略位置。"""
    blob = f"{raw_label} {normalized}"
    if not re.search(
        r"(?i)pension|guest\s*house|guesthouse|bnb|hostel|motel|\binn\b|"
        r"民宿|旅館|旅店|青旅|度假|別墅|別莊|villa|apartment|套房|飯店",
        blob,
    ):
        return None
    seq = {
        "釜山": [
            "Haeundae Beach, Busan, South Korea",
            "Busan Station, South Korea",
            "Nampo-dong, Busan, South Korea",
        ],
        "首爾": [
            "Myeongdong, Seoul, South Korea",
            "Seoul Station, South Korea",
            "Hongdae, Seoul, South Korea",
            "Gangnam Station, Seoul, South Korea",
        ],
        "東京": ["Shinjuku Station, Tokyo, Japan", "Tokyo Station, Japan"],
    }.get(city_key.replace("首尔", "首爾").replace("臺", "台"), [])
    for q in seq:
        hit = geocode_place(q, "", city_key)
        if hit:
            return hit
    suf = CITY_GEO_SUFFIX.get(city_key, "")
    if suf:
        return geocode_place(f"city centre, {suf}", "", city_key)
    return None


def route_driving_km(lon1: float, lat1: float, lon2: float, lat2: float) -> Optional[Dict[str, Any]]:
    try:
        url = OSRM_ROUTE_URL.format(lon1=lon1, lat1=lat1, lon2=lon2, lat2=lat2)
        r = requests.get(url, params={"overview": "false"}, timeout=12)
        r.raise_for_status()
        j = r.json()
        if j.get("code") != "Ok" or not j.get("routes"):
            return None
        rt = j["routes"][0]
        return {
            "distance_km": round(rt["distance"] / 1000.0, 2),
            "duration_min": round(rt["duration"] / 60.0, 1),
            "method": "osrm_driving",
        }
    except (requests.RequestException, ValueError, KeyError, IndexError) as e:
        logger.debug("osrm fail: %s", e)
        return None


def estimate_leg(
    place_a: str,
    place_b: str,
    city_key: str = "",
) -> Dict[str, Any]:
    """
    估算兩個景點／地點名稱之間的開車距離與時間（失敗則直線距離）。
    city_key：如「台北」「東京」，用於補全 Nominatim 查詢。
    """
    suffix = CITY_GEO_SUFFIX.get(city_key, "")
    hint_a = f"{city_key} {suffix}".strip() if suffix else city_key

    qa = normalize_label_for_geocode(place_a, city_key)
    qb = normalize_label_for_geocode(place_b, city_key)
    if not qa.strip():
        qa = place_a.strip()
    if not qb.strip():
        qb = place_b.strip()

    ca = geocode_place(qa, hint_a, city_key) or geocode_place(place_a, hint_a, city_key)
    cb = geocode_place(qb, hint_a, city_key) or geocode_place(place_b, hint_a, city_key)
    if not ca:
        ca = _accommodation_or_obscure_fallback(place_a, qa, city_key)
    if not cb:
        cb = _accommodation_or_obscure_fallback(place_b, qb, city_key)
    if not ca or not cb:
        return {
            "from": place_a,
            "to": place_b,
            "ok": False,
            "error": "無法地理編碼（名稱太模糊或請求失敗）",
        }

    lat1, lon1 = ca
    lat2, lon2 = cb
    cap = metro_straight_cap_km(city_key)
    h_km = _haversine_km(lat1, lon1, lat2, lon2)

    routed = route_driving_km(lon1, lat1, lon2, lat2)
    if routed:
        d_route = float(routed["distance_km"] or 0.0)
        # 同一都會區內不應出現上千公里；OSRM 偶發異常或座標誤判時改採直線估算
        bad_osrm = d_route > cap or (h_km >= 3 and d_route > max(cap, 6.0 * h_km))
        if not bad_osrm:
            return {"from": place_a, "to": place_b, "ok": True, **routed}

    d_km = round(h_km, 2)
    if h_km <= cap:
        est_drive = h_km * 1.35 + 8.0
        return {
            "from": place_a,
            "to": place_b,
            "ok": True,
            "distance_km": d_km,
            "duration_min": round(est_drive, 1),
            "method": "haversine_straight_line",
        }

    return {
        "from": place_a,
        "to": place_b,
        "ok": False,
        "error": "座標距離過大（可能誤判地點），請改用具體景點名",
    }


def summarize_day_legs(titles: List[str], city_key: str, max_pairs: int = 6) -> List[Dict[str, Any]]:
    """連續景點對之間估算，最多 max_pairs 段。"""
    clean = [t.strip() for t in titles if t and len(t.strip()) > 1]
    out: List[Dict[str, Any]] = []
    for i in range(min(len(clean) - 1, max_pairs)):
        out.append(estimate_leg(clean[i], clean[i + 1], city_key))
    return out


class PoiDistanceAgent:
    """輕量 Agent：輸入景點名稱序列與城市，輸出各段距離摘要（供 LLM / 規則層使用）。"""

    def run(self, poi_names: List[str], city_key: str) -> Dict[str, Any]:
        legs = summarize_day_legs(poi_names, city_key)
        total_km = sum(x.get("distance_km") or 0 for x in legs if x.get("ok"))
        return {
            "city_key": city_key,
            "legs": legs,
            "total_distance_km": round(total_km, 2),
            "note": "距離來自 OSRM 或直線估算，實際路況請以地圖為準。",
        }
