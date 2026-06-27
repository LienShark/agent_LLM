"""
景點：Wikipedia OpenSearch API，完全免費、不需 API Key（請遵守使用禮儀與流量）
"""
import json
import urllib.parse
import logging
import requests
from langchain.tools import tool
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class AttractionSearchInput(BaseModel):
    destination: str = Field(description="目的地，例如 '東京'、'首爾'")
    interest: str = Field(description="興趣，例如 '美食'、'動漫'、'韓劇'")


@tool(args_schema=AttractionSearchInput)
def search_attractions(destination: str, interest: str) -> str:
    """
    （Wikipedia 免費 API）搜尋與目的地及興趣相關的條目標題與簡介連結，不需 API Key。
    """
    query = f"{destination} {interest} 旅遊"
    url = "https://zh.wikipedia.org/w/api.php"
    params = {
        "action": "opensearch",
        "search": query,
        "limit": 5,
        "namespace": 0,
        "format": "json",
    }
    try:
        r = requests.get(url, params=params, timeout=15, headers={"User-Agent": "TravelAgentCompare/1.0 (educational; contact: local)"})
        r.raise_for_status()
        data = r.json()
        # 格式: [searchterm, [titles], [descriptions], [urls]]
        if len(data) < 4:
            return json.dumps({"error": "Wikipedia 無結果"}, ensure_ascii=False)
        titles, descs, urls = data[1], data[2], data[3]
        out = []
        for i in range(min(5, len(titles))):
            out.append({
                "title": titles[i],
                "link": urls[i] if i < len(urls) else "",
                "snippet": descs[i] if i < len(descs) else "",
            })
        if not out:
            return json.dumps({"error": f"在 Wikipedia 查無「{query}」相關條目"}, ensure_ascii=False)
        return json.dumps(out, ensure_ascii=False)
    except requests.RequestException as e:
        return json.dumps({"error": f"Wikipedia 請求失敗: {str(e)}"}, ensure_ascii=False)
