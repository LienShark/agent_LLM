# 免費／對照 API 版 vs SerpApi 版

## 兩套後端

| 檔案 | 工具來源 | 埠 | 說明 |
|------|----------|-----|------|
| `api_server.py` | SerpApi（航班／飯店／景點） | **8000** | 你原本的實作 |
| `api_server_free.py` | **Amadeus**（航班+飯店）+ **Wikipedia**（景點） | **8001** | 對照用 |

兩者回傳的 JSON 結構相同（`PlanResponse`），前端只需改 base URL。

## 環境變數

複製 `.env.example` 為 `.env` 並填入：

- **兩版都要**：`OPENAI_API_KEY`
- **8000**：`SERPAPI_API_KEY`
- **8001**：`AMADEUS_CLIENT_ID`、`AMADEUS_CLIENT_SECRET`

### Amadeus 測試金鑰（免費）

1. 開啟 [Amadeus for Developers](https://developers.amadeus.com) 註冊帳號  
2. 建立 **Self-Service** 應用，環境選 **Test**  
3. 將 `API Key` / `API Secret` 寫入 `.env` 的 `AMADEUS_CLIENT_ID` / `AMADEUS_CLIENT_SECRET`

> Wikipedia OpenSearch **不需** API Key。

## 同時跑兩個後端

```bash
# 終端 1
python api_server.py          # 或 uvicorn api_server:app --host 0.0.0.0 --port 8000

# 終端 2
python api_server_free.py     # 或 uvicorn api_server_free:app --host 0.0.0.0 --port 8001
```

## 前端切換

在 `my-travel-app` 建立 `.env.local`（勿提交 git）：

```bash
# 對照 Amadeus + Wikipedia
VITE_API_URL=http://localhost:8001

# 或維持 SerpApi 版
# VITE_API_URL=http://localhost:8000
```

重啟 `npm run dev` 後生效。

## 程式入口

- 對照版 Agent：`planner_free.py` → `PlannerFreeAgent`（繼承 `main.PlannerAgent` 的流程，只換工具模組）
- 工具：`tools/search_flights_amadeus.py`、`tools/search_hotels_amadeus.py`、`tools/search_attractions_wiki.py`

## 已知限制（對照版）

- Amadeus **Test** 環境資料量有限，部分航線／飯店可能無報價；若飯店 API 僅回名稱無價格，`find_best_option` 會略過該組合（與 SerpApi 版「需有效價格」邏輯一致）。
- 景點為 Wikipedia 條目，風格與 Google 景點不同，適合比較「免費知識庫」與商業搜尋的差異。
