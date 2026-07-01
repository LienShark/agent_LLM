# 該文件主要用來介紹各個功能（包含如何使用 / 工程進度 / furture work）
## 景點關鍵字生成器（search_topic_expansion.py）
目前主要適用 80% 的LLM智慧AI搜尋 ＋ 20％ 的程式硬編碼補足景點需求 <br>
主要依賴於下列兩個 function
```python
def expand_search_topics_with_llm(
    llm: Any,
    user_query: str,
    constraints: Optional[Dict[str, Any]] = None,
    max_topics: int = MAX_LLM_TOPICS,
) -> List[Dict[str, Any]]:
    """
    Ask an LLM to create destination-aware search topics. This function only creates
    search intent; it does not claim the places are real. Google Maps/search tools
    should still ground the actual POI data afterwards.
    """
```
```python
def build_programmatic_search_topics(
    user_query: str,
    constraints: Optional[Dict[str, Any]] = None,
    max_topics: int = MAX_PROGRAMMATIC_TOPICS,
) -> List[Dict[str, Any]]:
    """
    Small deterministic safety net. This is intentionally generic, not city-specific:
    LLM topics should drive most searches, while these topics prevent an empty or
    overly narrow candidate pool.
    """
```
後者目前有比較大的問題是：太多的if判斷有點過於制式，但目前功能上還算可以，等之後再討論看看怎麼解決