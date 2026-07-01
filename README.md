# Stateful Interactive Travel Planner

這是一個以 LLM / Multi-Agent 為核心的互動式旅遊規劃系統。專案目前的重點不是追求「第一次就產生 100 分的完美行程」，而是建立一個可以保存目前行程狀態、支援使用者持續討論、比較與局部修訂的旅遊規劃工作台。

目前 thesis framing 可以暫定為：

> A Stateful Interactive Travel Planning Agent with Incremental Itinerary Revision

也就是：系統先產生一版可用行程，再讓使用者透過自然語言逐步調整；每次調整不直接覆蓋原行程，而是產生可確認的修訂提案。

## 目前核心能力

- 使用者輸入旅遊需求，後端產生初版行程。
- PlannerAgent 依需求規劃搜尋步驟，呼叫航班、住宿、景點等工具。
- 景點搜尋逐步轉向 Google Maps / candidate pool / timetable / slot filling 流程。
- 前端以左側對話、右側旅遊工作台呈現結果。
- 使用者可針對整趟行程或單日行程進行討論。
- 新增 revision-based workflow：
  - 使用者提出後續自然語言需求。
  - 後端 `/api/trip_adjust` 產生 AI 修訂提案。
  - 前端顯示 before / after、變更摘要與比較資訊。
  - 使用者確認後才套用到正式行程。

## 專案結構

```text
travel_agent/
├── api_server.py                  # FastAPI 後端主入口
├── main.py                        # PlannerAgent 核心流程
├── state/
│   └── model.py                   # PlanningState 資料模型
├── planner/                       # 行程生成、時段填入、優化、推薦理由等模組
├── tools/                         # 航班、飯店、景點、距離、訂票連結等工具
├── persistence/                   # 使用者旅遊記憶與相似檢索
├── scripts/                       # debug / evaluation / flow trace 腳本
├── outputs/                       # debug trace 與實驗輸出
├── my-travel-app/                 # Vue 3 + Vite 前端
├── ARCHITECTURE.md                # 早期系統架構說明
├── THESIS_*.md                    # 論文與會議相關筆記
└── requirements.txt               # Python 依賴
```

## 系統概念

目前系統可以分成四層：

```text
User Interaction Layer
  - 初版行程需求
  - 全域自然語言討論
  - 單日自然語言討論
  - 修訂提案確認 / 取消

State Management Layer
  - current_plan / planResult
  - itinerary
  - flight / hotel / hotel_segments
  - preferences
  - conversation history

Planning & Revision Layer
  - PlannerAgent 初版行程生成
  - timetable skeleton
  - slot filling
  - itinerary optimization
  - trip_adjust revision proposal

Tool Layer
  - flight search
  - hotel search
  - attraction / POI search
  - booking links
  - route / distance helpers
```

## 後端主要流程

後端入口是 `api_server.py`，核心 planner 在 `main.py`。

初版規劃主流程大致為：

```text
POST /api/plan
  ↓
PlanRequest
  ↓
_build_planning_state()
  ↓
PlannerAgent
  ↓
generate_initial_plan()
execute_plan()
find_best_option()
build_timetable_skeleton()
fill_timetable_slots()
optimize_itinerary()
  ↓
PlanResponse
```

互動修訂流程：

```text
已有 current_plan
  ↓
使用者輸入後續自然語言需求
  ↓
POST /api/trip_adjust
  ↓
Revision Agent 使用 LLM 產生 structured proposal
  ↓
TripAdjustResponse
  ↓
前端 RevisionPanel 顯示 before / after
  ↓
使用者確認後才更新正式行程
```

## 主要 API

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/health` | 後端健康檢查 |
| POST | `/api/plan` | 根據使用者需求產生初版行程 |
| POST | `/api/trip_adjust` | 根據目前行程與自然語言產生修訂提案 |
| POST | `/api/discuss` | 單日討論與修改，舊有流程 |
| POST | `/api/discuss_global` | 整體行程討論與修改，舊有流程 |
| POST | `/api/regenerate_following` | 修改某日後重排後續天數 |
| POST | `/api/plan_lodging` | 行程定稿後規劃住宿 |
| POST | `/api/export_guideline_pdf` | 匯出旅遊指南 PDF |
| POST | `/api/chat_companion` | 輕量對話陪跑回覆 |

## 前端結構

前端在 `my-travel-app/`，使用 Vue 3 + Vite。

```text
my-travel-app/src/
├── App.vue                         # 前端總控：主要 state、API 呼叫、左右欄 layout
├── components/
│   ├── ChatInputBar.vue            # 左下角主輸入框與語音輸入
│   ├── TripSettingsPanel.vue       # 初始行程設定
│   ├── FlightWorkspacePanel.vue    # 右側機票面板
│   ├── RevisionPanel.vue           # AI 修訂提案 before / after UI
│   ├── BookingLinks.vue            # 訂票連結顯示
│   └── PoiPopover.vue              # 景點介紹/替代方案彈窗
├── composables/
│   └── useTripRevision.js          # revision workflow 狀態與套用邏輯
├── utils/
│   ├── itineraryHelpers.js         # 行程文字、候選、距離摘要等 helper
│   └── bookingUrls.js              # 訂票連結格式化
└── data/
    └── mockTravelData.js           # Demo 模式假資料
```

前端目前的關鍵設計：

- `App.vue` 保存正式行程 `planResult`。
- `ChatInputBar.vue` 只負責輸入 UI，不直接決定規劃邏輯。
- `useTripRevision.js` 保存 `proposedRevision`，並提供套用/取消方法。
- `RevisionPanel.vue` 顯示尚未套用的 AI 修改提案。

## 環境變數

請先建立 `.env`，可參考 `.env.example`。

最基本需要：

```bash
OPENAI_API_KEY=sk-...
SERPAPI_API_KEY=...
```

選用：

```bash
OPENAI_MODEL=gpt-4o-mini
OPENAI_REVISION_MODEL=gpt-4o-mini
GOOGLE_MAPS_API_KEY=...
AMADEUS_CLIENT_ID=...
AMADEUS_CLIENT_SECRET=...
SKYSCANNER_API_KEY=...
KIWI_TEQUILA_API_KEY=...
DUFFEL_ACCESS_TOKEN=...
```

機票比價端點：

- `POST /api/flights/cheapest`：既有 SerpApi / Google Flights 來源。
- `POST /api/flights/amadeus/cheapest`：Amadeus Flight Offers。
- `POST /api/flights/skyscanner/cheapest`：Skyscanner Live Prices。
- `POST /api/flights/kiwi/cheapest`：Kiwi.com Tequila Search，較適合找廉航與拼接低價票。
- `POST /api/flights/duffel/cheapest`：Duffel Offers，偏商業訂位 / NDC，保留成單獨查詢來源。
- `POST /api/flights/compare`：預設聚合 SerpApi / Google Flights、Amadeus、Skyscanner、Kiwi 四個來源，回傳每個來源的最低價，供前端做四源比價。

沒有設定某個 provider 的 key 時，該來源會回 `status: "unavailable"`，其他來源仍會繼續比價。

## 安裝與啟動

### 1. 後端

建議使用 Python virtual environment。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python api_server.py
```

預設後端會跑在：

```text
http://localhost:8000
```

測試：

```bash
curl http://localhost:8000/api/health
```

### 2. 前端

```bash
cd my-travel-app
npm install
npm run dev
```

預設前端通常會跑在：

```text
http://localhost:5173
```

注意：Vite 7 需要 Node.js 20.19+ 或 22.12+。如果本機 Node 太舊，請先切換 Node 版本。

## Demo 流程建議

### Demo 1：初版行程

左側輸入：

```text
我想七月去仙台三天兩夜，想吃拉麵、牛舌、甜點，也想逛電玩和寶可夢相關景點。
```

觀察：

- 後端產生初版行程。
- 右側顯示每日行程、航班、住宿狀態。
- 行程可以先是 60 分版本，不追求第一次完美。

### Demo 2：自然語言修訂提案

在已有行程後，左側輸入：

```text
Day 2 如果下雨，幫我改成比較室內的行程。
```

觀察：

- 系統不重新呼叫 `/api/plan`。
- 系統呼叫 `/api/trip_adjust`。
- 右側出現 `RevisionPanel`。
- 使用者可以看到目前版本與 AI 建議版本。
- 按「全部套用」或「套用勾選天數」後，正式行程才更新。

### Demo 3：日期/價格比較

左側輸入：

```text
如果延後三天出發，會不會貴很多？
```

觀察：

- 系統應回傳比較型修訂提案。
- 若 LLM 能根據目前資料推估，會顯示 comparison。
- 若需要真實 re-search，後續可擴充工具呼叫。

## 目前重要設計決策

### 1. 不追求一次輸出完美行程

老師回饋後，系統方向已從「一次產生高分行程」轉成：

```text
初版行程 + 多輪互動修訂 + 狀態保存
```

### 2. 修訂先提案，不直接覆蓋

一般 LLM 容易在後續對話中忘記原行程，或直接重寫整份結果。本系統目前嘗試用 revision proposal 解決：

```text
current_plan
  ↓
proposedRevision
  ↓
user confirmation
  ↓
updated planResult
```

### 3. LLM 負責理解，Python/Vue 負責狀態更新

目前 `/api/trip_adjust` 的策略是：

- LLM 讀取 current plan 與使用者自然語言。
- LLM 輸出 structured JSON proposal。
- 後端用 Python 整理格式與合成 `proposed_plan`。
- 前端由使用者決定是否套用。

這樣避免把 state update 完全交給 LLM。

## Debug / Trace

`outputs/sendai_flow_trace/` 保存仙台案例的多次 debug trace。這些資料可以用來整理報告中的系統改進歷程。

重要檔案：

```text
outputs/sendai_flow_trace/README.md
outputs/sendai_flow_trace/attempt_3_success/sendai_flow_report.md
```

## 目前技術債

- `api_server.py` 仍然偏大，混合 API schema、prompt、住宿、討論、PDF、revision 等邏輯。
- `App.vue` 仍然偏大，雖已切出部分 components，但行程工作台與單日討論仍可繼續拆分。
- `/api/discuss`、`/api/discuss_global` 是舊有直接修改流程，未來可逐步整合進 revision-based workflow。
- `/api/trip_adjust` 目前依賴 LLM structured JSON，仍需要更強的 JSON validation 與 fallback。
- 日期/價格比較目前還未完整接真實 re-search pipeline。

## 下一步建議

短期：

- 讓全域對話與單日對話都走同一套 `RevisionPanel`。
- 補強 `/api/trip_adjust` 的 JSON fallback 與錯誤訊息。
- 在前端標示「尚未套用」與「正式行程」的區別。
- 準備一個可穩定展示的 demo prompt。

中期：

- 將 `api_server.py` 拆出 service：
  - `revision_service.py`
  - `lodging_service.py`
  - `discussion_service.py`
  - `pdf_service.py`
- 將前端右側工作台拆成：
  - `ItineraryWorkspacePanel.vue`
  - `LodgingWorkspacePanel.vue`
  - `DayDiscussionPanel.vue`
- 增加 activity-level manual editing / same-day reorder。

長期：

- 將 revision proposal 與 tool re-search 結合，例如延後出發時重新查航班/住宿。
- 增加 constraint revalidation：營業時間、交通時間、活動密度、天氣情境。
- 建立 evaluation：比較一般 LLM 直接重寫與 stateful revision workflow 的穩定性。
