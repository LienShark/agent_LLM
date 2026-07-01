"""
免費／免付費層 API 版本規劃 Agent（供與 SerpApi 版 main.PlannerAgent 對照）

- 航班 / 飯店：Amadeus for Developers 測試環境（免費註冊，需 AMADEUS_CLIENT_ID / AMADEUS_CLIENT_SECRET）
- 景點：Wikipedia OpenSearch（無需 API Key）

其餘流程（generate_initial_plan → execute_plan → find_best_option → optimize_itinerary）
與 main.PlannerAgent 相同，繼承共用實作。
"""
from langchain_openai import ChatOpenAI

from main import PlannerAgent
from tools.search_flights_amadeus import search_flights
from tools.search_hotels_amadeus import search_hotels
from tools.search_attractions_wiki import search_attractions


class PlannerFreeAgent(PlannerAgent):
    """與 PlannerAgent 相同介面，但工具改為 Amadeus + Wikipedia。"""

    def __init__(self, api_key: str, model_name: str = "gpt-4o"):
        # 不呼叫 super().__init__，避免載入 SerpApi 工具
        self.llm = ChatOpenAI(api_key=api_key, model=model_name, temperature=0.0)
        self.tools = [search_flights, search_hotels, search_attractions]
        self.llm = self.llm.bind_tools(self.tools)
        self.available_tools = """
        - search_flights(departure_city: str, destination_city: str, departure_date: str, return_date: str = None): 使用 **Amadeus 免費測試 API** 查航班（需 .env 設定 AMADEUS_CLIENT_ID、AMADEUS_CLIENT_SECRET）。城市：台北、東京、大阪、首爾等（與 SerpApi 版相同中文名）。日期 YYYY-MM-DD。
        - search_hotels(destination: str, checkin_date: str, checkout_date: str, sort_by: str = 'price', sort_order: str = 'asc'): 使用 **Amadeus** 查飯店與報價。destination 用東京、大阪、首爾等。日期 YYYY-MM-DD。
        - search_attractions(destination: str, interest: str): 使用 **Wikipedia** 免費 API 查相關條目（不需金鑰），回傳標題與連結。
        """
