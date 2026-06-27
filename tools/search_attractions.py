import os
import json
import logging
from serpapi.google_search import GoogleSearch
from typing import Any, Optional
from langchain.tools import tool
from pydantic import BaseModel, Field
from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAPS_RESULT_LIMIT = 25
WEB_RESULT_LIMIT = 8

class AttractionSearchInput(BaseModel):
    destination: str = Field(description="目的地城市，例如 '東京'")
    interest: str = Field(description="興趣類型，例如 '動漫' 或 '美食'")

class DynamicSearchInput(BaseModel):
    queries: list[str] = Field(
        description="根據使用者上下文生成的 1 到 3 組具體 Google Maps 搜尋關鍵字"
    )
    category: str = Field(
        default="attraction",
        description="attraction | meal | shopping | nightlife | family | culture | nature | backup"
    )
    slot_hint: str = Field(
        default="any",
        description="breakfast | morning | lunch | afternoon | dinner | evening | night | any"
    )
    user_intent: str = Field(
        default="",
        description="這批搜尋對應到使用者哪個需求"
    )
    page: int = Field(
        default=1,
        description="搜尋頁數"
    )
    enrich_top_n: int = Field(
        default=3,
        description="每個 query 前幾筆要用 Google Maps place detail 補資料"
    )


def _is_food_interest(interest: str) -> bool:
    return any(k in (interest or "") for k in ("美食", "餐", "食", "咖啡", "甜點", "拉麵", "燒肉", "夜市"))


def _maps_query(destination: str, interest: str) -> str:
    if _is_food_interest(interest):
        return f"{destination} {interest} 餐廳"
    if any(k in (interest or "") for k in ("購物", "商圈", "百貨", "outlet", "Outlet")):
        return f"{destination} {interest} 商場 景點"
    return f"{destination} {interest} 景點"


def _simplify_maps_result(result: dict, interest: str) -> dict:
    gps = result.get("gps_coordinates") or {}
    return {
        "title": result.get("title", "-"),
        "link": result.get("website") or result.get("link") or result.get("place_id_search") or "-",
        "snippet": result.get("description") or result.get("type") or result.get("address") or "-",
        "address": result.get("address"),
        "rating": result.get("rating"),
        "reviews": result.get("reviews"),
        "type": result.get("type"),
        "phone": result.get("phone"),
        "hours": result.get("hours") or result.get("operating_hours"),
        "latitude": gps.get("latitude"),
        "longitude": gps.get("longitude"),
        "source": "google_maps",
        "interest": interest,
    }


@tool(args_schema=AttractionSearchInput)
def search_attractions(destination: str, interest: str) -> str:
    """
    搜尋指定目的地的興趣相關景點（例如動漫、美食）。
    優先使用 Google Maps local results，避免只拿到文章標題；若無 local results 再退回一般網頁搜尋。
    """
    logger.info(f"搜尋 {destination} 的 {interest} 相關景點")

    load_dotenv(override=True)

    # 檢查環境變數
    api_key = (os.getenv("SERPAPI_API_KEY") or "").strip()
    if not api_key:
        logger.error("請先設定 SERPAPI_API_KEY 在 .env 檔案")
        return json.dumps({"error": "請先設定 SERPAPI_API_KEY 在 .env 檔案"})

    try:
        maps_params = {
            "engine": "google_maps",
            "q": _maps_query(destination, interest),
            "type": "search",
            "hl": "zh-tw",
            "gl": "tw",
            "api_key": api_key,
        }
        logger.info(f"發送 Google Maps 搜尋: {maps_params['q']}")
        maps_results = GoogleSearch(maps_params).get_dict()
        logger.debug(f"Maps API 回傳結果: {json.dumps(maps_results, ensure_ascii=False, indent=2)[:500]}...")
        if "error" not in maps_results:
            local_results = maps_results.get("local_results", [])
            if isinstance(local_results, list) and local_results:
                simplified_local = [
                    _simplify_maps_result(result, interest)
                    for result in local_results[:MAPS_RESULT_LIMIT]
                    if isinstance(result, dict) and result.get("title")
                ]
                if simplified_local:
                    return json.dumps(simplified_local, ensure_ascii=False)

        params = {
            "engine": "google",
            "q": f"{destination} {interest} 景點 餐廳 推薦 名稱",
            "hl": "zh-tw",
            "gl": "tw",
            "api_key": api_key,
        }
        search = GoogleSearch(params)
        results = search.get_dict()
        logger.debug(f"Google API 回傳結果: {json.dumps(results, ensure_ascii=False, indent=2)[:500]}...")

        if "error" in results:
            logger.error(f"API 錯誤: {results['error']}")
            return json.dumps({"error": f"API 錯誤: {results['error']}"})

        organic_results = results.get("organic_results", [])[:WEB_RESULT_LIMIT]
        if not organic_results:
            logger.warning(f"無 {interest} 相關景點資料返回，params: {params}")
            return json.dumps({"error": f"在 {destination} 找不到 {interest} 相關景點"})

        simplified_results = []
        for result in organic_results:
            simplified_results.append({
                "title": result.get("title", "-"),
                "link": result.get("link", "-"),
                "snippet": result.get("snippet", "-")
            })

        return json.dumps(simplified_results, ensure_ascii=False)

    except Exception as e:
        logger.error(f"搜尋景點失敗: {str(e)}")
        return json.dumps({"error": f"搜尋景點失敗: {str(e)}"})

def infer_gl(destination: str) -> str:
    if any(word in destination for word in ["日本", "東京", "大阪", "京都", "奈良", "仙台", "宮城", "北海道", "沖繩", "福岡"]):
        return "jp"

    if any(word in destination for word in ["台灣", "台北", "台中", "台南", "高雄", "花蓮", "宜蘭"]):
        return "tw"

    if any(word in destination for word in ["韓國", "首爾", "釜山"]):
        return "kr"

    if any(word in destination for word in ["美國", "紐約", "洛杉磯", "舊金山"]):
        return "us"

    return "tw"


def _looks_like_region_not_poi(item: dict) -> bool:
    title = str(item.get("title") or "").strip()
    if not title:
        return True
    generic_titles = {
        "仙台",
        "仙台市",
        "東京都",
        "東京",
        "大阪",
        "大阪市",
        "京都",
        "京都市",
        "札幌",
        "札幌市",
        "名古屋",
        "名古屋市",
        "福岡",
        "福岡市",
        "沖繩",
        "北海道",
    }
    if title in generic_titles:
        return True
    snippet = item.get("snippet")
    if isinstance(snippet, dict) and str(snippet.get("source") or "").lower() in {"維基百科", "wikipedia"}:
        return True
    return False


def _simplify_maps_result_v2(
    result: dict,
    *,
    query: str,
    category: str,
    slot_hint: str,
    user_intent: str,
) -> dict:
    gps = result.get("gps_coordinates") or {}
    return {
        "title": result.get("title", "-"),
        "link": result.get("website") or result.get("link") or result.get("place_id_search") or "-",
        "snippet": result.get("description") or result.get("type") or result.get("address") or "-",
        "address": result.get("address"),
        "rating": result.get("rating"),
        "reviews": result.get("reviews"),
        "type": result.get("type"),
        "phone": result.get("phone"),
        "hours": result.get("hours") or result.get("operating_hours"),
        "open_state": result.get("open_state"),
        "latitude": gps.get("latitude"),
        "longitude": gps.get("longitude"),
        "place_id": result.get("place_id"),
        "data_id": result.get("data_id"),
        "data_cid": result.get("data_cid"),
        "thumbnail": result.get("thumbnail"),
        "source": "google_maps",
        "source_query": query,
        "category": category,
        "slot_hint": slot_hint,
        "user_intent": user_intent,
    }


def _merge_place_detail(base: dict, place_results: dict) -> dict:
    gps = place_results.get("gps_coordinates") or {}
    enriched = dict(base)
    enriched.update({
        "title": place_results.get("title") or base.get("title"),
        "link": place_results.get("website") or base.get("link"),
        "snippet": place_results.get("description") or base.get("snippet"),
        "address": place_results.get("address") or base.get("address"),
        "rating": place_results.get("rating") or base.get("rating"),
        "reviews": place_results.get("reviews") or base.get("reviews"),
        "type": place_results.get("type") or base.get("type"),
        "phone": place_results.get("phone") or base.get("phone"),
        "hours": place_results.get("hours") or base.get("hours"),
        "open_state": place_results.get("open_state") or base.get("open_state"),
        "latitude": gps.get("latitude") or base.get("latitude"),
        "longitude": gps.get("longitude") or base.get("longitude"),
        "thumbnail": place_results.get("thumbnail") or base.get("thumbnail"),
        "price": place_results.get("price") or base.get("price"),
        "place_enriched": True,
    })
    return enriched


def _serp_results_to_dict(response: Any) -> dict:
    if hasattr(response, "as_dict"):
        return response.as_dict()
    return response if isinstance(response, dict) else {}


def _serpapi_get_dict(params: dict, api_key: str) -> dict:
    payload = dict(params)
    payload["api_key"] = api_key
    return _serp_results_to_dict(GoogleSearch(payload).get_dict())


def fetch_place_thumbnail(place_id: str, *, gl: str = "tw") -> Optional[str]:
    """依 Google Maps place_id 向 SerpAPI 取縮圖 URL（需 SERPAPI_API_KEY）。"""
    pid = str(place_id or "").strip()
    if not pid:
        return None
    load_dotenv(override=True)
    api_key = (os.getenv("SERPAPI_API_KEY") or "").strip()
    if not api_key:
        return None
    try:
        payload = _serpapi_get_dict({
            "engine": "google_maps",
            "type": "place",
            "place_id": pid,
            "hl": "zh-tw",
            "gl": gl,
        }, api_key)
        place_results = payload.get("place_results")
        if isinstance(place_results, dict):
            thumb = place_results.get("thumbnail")
            if thumb:
                return str(thumb)
    except Exception:
        return None
    return None


def _enrich_place_detail(api_key: str, item: dict, *, gl: str) -> dict:
    place_id = item.get("place_id")
    if not place_id:
        item["place_enriched"] = False
        item["place_enrich_reason"] = "missing_place_id"
        return item

    try:
        payload = _serpapi_get_dict({
            "engine": "google_maps",
            "type": "place",
            "place_id": place_id,
            "hl": "zh-tw",
            "gl": gl,
        }, api_key)
        place_results = payload.get("place_results")
        if not isinstance(place_results, dict):
            item["place_enriched"] = False
            item["place_enrich_reason"] = "missing_place_results"
            return item
        return _merge_place_detail(item, place_results)
    except Exception as e:
        item["place_enriched"] = False
        item["place_enrich_reason"] = str(e)
        return item


def _search_maps_for_query(
    api_key: str,
    query: str,
    *,
    category: str,
    slot_hint: str,
    user_intent: str,
    page: int,
    enrich_top_n: int,
) -> list[dict]:
    gl = infer_gl(query)
    params = {
        "engine": "google_maps",
        "q": query,
        "type": "search",
        "hl": "zh-tw",
        "gl": gl,
    }
    if page > 1:
        params["start"] = (page - 1) * 20

    payload = _serpapi_get_dict(params, api_key)
    place_results = payload.get("place_results")
    local_results = payload.get("local_results", [])

    results = []
    if isinstance(place_results, dict) and place_results.get("title"):
        item = _simplify_maps_result_v2(
            place_results,
            query=query,
            category=category,
            slot_hint=slot_hint,
            user_intent=user_intent,
        )
        item = _enrich_place_detail(api_key, item, gl=gl)
        results.append(item)

    for idx, result in enumerate(local_results[:MAPS_RESULT_LIMIT]):
        if not isinstance(result, dict) or not result.get("title"):
            continue

        item = _simplify_maps_result_v2(
            result,
            query=query,
            category=category,
            slot_hint=slot_hint,
            user_intent=user_intent,
        )
        if idx < enrich_top_n:
            item = _enrich_place_detail(api_key, item, gl=gl)
        results.append(item)

    return results


@tool(args_schema=DynamicSearchInput)
def search_attractions_v2(
    queries: list[str] | None = None,
    category: str = "attraction",
    slot_hint: str = "any",
    user_intent: str = "",
    page: int = 1,
    enrich_top_n: int = 3,
) -> str:
    """
    使用 LLM 產生的具體 Google Maps 搜尋 query 查詢真實 POI，並保留搜尋意圖 metadata。
    """
    queries = [q.strip() for q in (queries or []) if q and q.strip()]
    if not queries:
        return json.dumps({"error": "queries 不可為空"}, ensure_ascii=False)

    load_dotenv(override=True)
    api_key = (os.getenv("SERPAPI_API_KEY") or "").strip()
    if not api_key:
        return json.dumps({"error": "請先設定 SERPAPI_API_KEY"}, ensure_ascii=False)

    all_results = []
    seen = set()

    try:
        for query in queries[:3]:
            rows = _search_maps_for_query(
                api_key,
                query,
                category=category,
                slot_hint=slot_hint,
                user_intent=user_intent,
                page=page,
                enrich_top_n=enrich_top_n,
            )
            for item in rows:
                key = (
                    item.get("place_id")
                    or item.get("data_id")
                    or item.get("data_cid")
                    or item.get("title")
                )
                if key in seen:
                    continue
                if _looks_like_region_not_poi(item):
                    continue
                seen.add(key)
                all_results.append(item)

        return json.dumps(all_results, ensure_ascii=False)

    except Exception as e:
        logger.error(f"search_attractions_v2 失敗: {e}")
        return json.dumps({"error": f"search_attractions_v2 失敗: {e}"}, ensure_ascii=False)
