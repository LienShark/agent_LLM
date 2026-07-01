# API 功能與介紹

最後整理：2026-06-20

本文件依據目前程式碼中的 FastAPI router 與前端呼叫整理，主流程以 `api_server.py` 為準。下列兩個獨立入口是既有的選用／對照用途，本次只在文件中列出，沒有修改其程式碼：

- 主後端：`python api_server.py`，預設 `http://localhost:8000`
- 免費／對照版後端（既有對照版）：`python api_server_free.py`，預設 `http://localhost:8001`
- 航班查詢獨立啟動（既有獨立測試入口）：`python api_flight_search.py`，預設 `http://localhost:8002`

主後端入口是 `api_server.py`，實際 app 組裝在 `api/app.py`。主後端已掛載行程規劃、互動修訂、討論、住宿、PDF、手動景點、多人協作與航班搜尋 API。

## 啟動與環境

### 啟動方式

```bash
python api_server.py
```
### 開發時可用下列指令，如此開發時會自動重啟更新
```bash
uvicorn api_server:app --reload --port 8000
```

主後端預設監聽：

```text
http://localhost:8000
```

前端預設使用 `VITE_API_URL`；若未設定，會以同 origin 呼叫後端：

```js
const API_URL = import.meta.env.VITE_API_URL || ''
```

### 必要與選用環境變數 (有些東西要再check一下)

| 變數 | 用途 | 影響 API |
|---|---|---|
| `OPENAI_API_KEY` | LLM 規劃、討論、修訂、陪跑回覆 | `/api/plan`、`/api/discuss`、`/api/discuss_global`、`/api/regenerate_following`、`/api/trip_adjust`、`/api/chat_companion`、`/api/plan_lodging` |
| `OPENAI_MODEL` | 主規劃模型，預設由 planner 決定 | `/api/plan` |
| `OPENAI_REVISION_MODEL` | 修訂提案模型，預設 `gpt-4o-mini` | `/api/trip_adjust` |
| `PLAN_MAX_ATTEMPTS` | 初版規劃自動重試次數，預設 `4` | `/api/plan` |
| `SERPAPI_API_KEY` | Google Flights 與部分 Google Maps/景點搜尋 | `/api/flights/cheapest`、`/api/flights/serpapi/cheapest`、`/api/manual_attraction`、`/api/collab/*/candidates` |
| `GOOGLE_MAPS_API_KEY` | 地理編碼與距離輔助，選用 | 行程距離、動線 enrich |
| `AMADEUS_CLIENT_ID`、`AMADEUS_CLIENT_SECRET` | Amadeus 航班與免費對照版 | `/api/flights/amadeus/cheapest`、`api_server_free.py` |
| `SKYSCANNER_API_KEY` | Skyscanner 航班來源 | `/api/flights/skyscanner/cheapest`、`/api/flights/compare` |
| `KIWI_TEQUILA_API_KEY` | Kiwi/Tequila 航班來源 | `/api/flights/kiwi/cheapest`、`/api/flights/compare` |
| `DUFFEL_ACCESS_TOKEN` | Duffel 航班來源 | `/api/flights/duffel/cheapest` |

## 建議呼叫流程

典型互動流程如下：

1. `GET /api/health`：確認後端可用。
2. `POST /api/plan`：使用者輸入自然語言需求，產生初版行程草案與交通資訊。
3. `POST /api/flights/compare`：前端航班面板可用四源比價更新航班候選。
4. `POST /api/manual_attraction`：手動新增景點時，補 Google Maps metadata 並放入暫存區。
5. `POST /api/collab/rooms`、`POST /api/collab/rooms/{room_id}/participants`：建立或加入協作房間。
6. `PUT /api/collab/rooms/{room_id}/plan`、`PUT /api/collab/rooms/{room_id}/parking_lot`：多人協作時同步正式行程與共享暫存區；投票與留言則使用 `/votes`、`/feedback`。
7. `POST /api/trip_adjust`：已有正式行程後，用自然語言產生「需確認」的修訂提案。
8. `POST /api/plan_lodging`：行程定稿後才查住宿，支援單段或多段住宿。
9. `POST /api/export_guideline_pdf`：匯出旅行指南 PDF。

<!-- 舊版討論流程仍保留：

- `POST /api/discuss`：單日討論，可直接回傳更新後的日程。
- `POST /api/discuss_global`：整份行程大方向調整，可直接回傳多日更新。
- `POST /api/regenerate_following`：從指定天數後重排後續天數。 -->

# API 總覽

## 主後端 API 

### 放於api資料夾下 routers為入口/實際運作流程放置在services

| Method | Path | 功能 | 主要來源 |
|---|---|---|---|
| GET | `/api/health` | 健康檢查 | `api/routers/health.py` |
| POST | `/api/plan` | 產生初版行程草案 | `api/routers/planning.py` |
| POST | `/api/plan_lodging` | 行程定稿後規劃住宿 | `api/routers/lodging.py` |
| POST | `/api/export_guideline_pdf` | 匯出旅遊指南 PDF | `api/routers/pdf.py` |
| POST | `/api/chat_companion` | 主對話輕量陪跑回覆，不改行程 | `api/routers/companion.py` |
| POST | `/api/trip_adjust` | 產生需確認的行程修訂提案 | `api/routers/revision.py` |
| POST | `/api/discuss` | 舊版單日討論或跨日直接修改 | `api/routers/discussion.py` |
| POST | `/api/discuss_global` | 舊版整體行程直接修改 | `api/routers/discussion.py` |
| POST | `/api/regenerate_following` | 從某天之後重排後續天數 | `api/routers/discussion.py` |
| POST | `/api/manual_attraction` | 手動新增景點並補 Google Maps metadata | `api/routers/manual_attraction.py` |

## 多人協作 API
### 皆存放於 api_collaboration.py 中
所有協作 API 都在 `/api/collab` prefix 下。

| Method | Path | 功能 | 主要來源 |
|---|---|---|---|
| POST | `/api/collab/rooms` | 建立共同規劃房間 | `api_collaboration.py` |
| GET | `/api/collab/rooms/{room_id}` | 取得房間狀態 | `api_collaboration.py` |
| POST | `/api/collab/rooms/{room_id}/participants` | 加入房間 | `api_collaboration.py` |
| POST | `/api/collab/rooms/{room_id}/votes` | 對景點投票 | `api_collaboration.py` |
| POST | `/api/collab/rooms/{room_id}/feedback` | 留言回饋 | `api_collaboration.py` |
| PUT | `/api/collab/rooms/{room_id}/plan` | 同步正式行程 | `api_collaboration.py` |
| PUT | `/api/collab/rooms/{room_id}/parking_lot` | 同步共享暫存區 | `api_collaboration.py` |
| POST | `/api/collab/rooms/{room_id}/candidates` | 新增旅伴候選景點 | `api_collaboration.py` |

## 航班 API
### 皆存放於 api_fligth_search.py 中
所有航班 API 都在 `/api/flights` prefix 下。主後端已掛載這些 API；也可用 `python api_flight_search.py` 單獨啟動。

| Method | Path | 功能 | 主要來源 |
|---|---|---|---|
| POST | `/api/flights/cheapest` | SerpApi / Google Flights 最低價來回票搜尋 | `api_flight_search.py` |
| POST | `/api/flights/serpapi/cheapest` | `/cheapest` 的明確 SerpApi alias | `api_flight_search.py` |
| POST | `/api/flights/amadeus/cheapest` | Amadeus Flight Offers 搜尋 | `api_flight_search.py` |
| POST | `/api/flights/duffel/cheapest` | Duffel Offers 搜尋 | `api_flight_search.py` |
| POST | `/api/flights/kiwi/cheapest` | Kiwi/Tequila 搜尋 | `api_flight_search.py` |
| POST | `/api/flights/skyscanner/cheapest` | Skyscanner Live Prices 搜尋 | `api_flight_search.py` |
| POST | `/api/flights/compare` | 聚合多個 provider 做最低價比較 | `api_flight_search.py` |

<!-- ### 免費／對照版 API

`api_server_free.py` 是 Amadeus + Wikipedia 對照版，預設跑在 `8001`，回應格式盡量維持與主後端相容，但端點較少。

| Method | Path | 功能 |
|---|---|---|
| GET | `/api/health` | 健康檢查，回傳 `backend: "free_apis"` |
| POST | `/api/plan` | 使用 `PlannerFreeAgent` 產生初版行程 |
| POST | `/api/discuss` | 舊版單日或跨日討論 |
| POST | `/api/regenerate_following` | 從某天後重排後續天數 | -->

## 共用資料結構

### `DayItinerary`

每日行程資料。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `day` | `int` | 第幾天 |
| `title` | `string` | 當日主題 |
| `content` | `string` | 條列式活動內容，通常以 `• ` 開頭 |
| `leg_distances` | `string?` | 相鄰景點距離或動線摘要 |

### 常見回應慣例

- 多數規劃類 API 即使失敗也會回 HTTP 200，但 body 內有 `status: "error"` 與 `message`。
- PDF 與部分協作 API 會使用 HTTP error code，例如 `400`、`403`、`404`、`500`。
- 協作房間回傳會移除密碼 hash，並加入 `password_required`、`locked`、`summary`。

## 主後端端點詳解

### `GET /api/health`

健康檢查，用於前端或監控確認後端是否活著。

Response：

```json
{
  "status": "ok"
}
```

### `POST /api/plan`

根據使用者自然語言旅遊需求產生初版行程草案。流程會建立 `PlanningState`，執行 PlannerAgent 的初始規劃、工具搜尋、選擇、timetable skeleton、slot filling、必要時 itinerary optimization，最後補推薦理由、距離摘要與訂票連結。

注意：目前設計是「先行程、後住宿」。若 `need_hotel` 為 `true`，`/api/plan` 階段會回傳住宿草案狀態，不會鎖定飯店；定稿後再呼叫 `/api/plan_lodging`。

Request：`PlanRequest`

| 欄位 | 型別 | 預設 | 說明 |
|---|---|---|---|
| `query` | `string` | 必填 | 使用者旅遊需求，例如「2026/5 東京 5 天 4 夜」 |
| `trip_scope` | `string` | `international` | `domestic` 或 `international`；台灣國內行程會被自動推斷為 domestic |
| `need_hotel` | `boolean` | `true` | 是否需要住宿 |
| `force_skip_flight` | `boolean` | `false` | 即使國外行程也強制不查機票 |
| `transport_pref` | `string` | `public` | `public`、`drive`、`mixed` |
| `pace` | `string` | `normal` | `relaxed`、`normal`、`packed` |
| `dietary_notes` | `string` | `""` | 飲食限制或偏好 |
| `travel_with_kids` | `boolean` | `false` | 是否親子旅遊 |
| `travel_with_seniors` | `boolean` | `false` | 是否有長輩同行 |
| `wake_style` | `string` | `normal` | `normal`、`late_start`、`sleep_in`、`early_bird` |
| `usable_start` | `string?` | `null` | 可用起始時間 |
| `usable_end` | `string?` | `null` | 可用結束時間 |
| `client_user_id` | `string?` | `null` | 穩定使用者 ID，用於跨次偏好記憶 |
| `use_peer_memory` | `boolean` | `true` | 是否檢索相似過往查詢作為 planning hints |

Response：`PlanResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `status` | `string` | `success` 或 `error` |
| `progress` | `int` | 成功時通常為 `100` |
| `itinerary` | `DayItinerary[]` | 每日行程 |
| `timetables` | `object[]?` | timetable 與 route leg 詳細資料 |
| `flight`、`outbound_flight`、`return_flight` | `object?` | 航班或交通資訊 |
| `flight_options`、`return_flight_options` | `object[]?` | 航班候選 |
| `selected_transport` | `object?` | 國內或特殊交通方案 |
| `selection_trace` | `array?` | 選擇流程紀錄 |
| `hotel`、`hotel_options` | `object?`、`object[]?` | 向下相容欄位；草案階段通常為空 |
| `lodging_mode` | `string?` | `draft`、`single_hotel`、`multi_hotel`、`no_hotel` |
| `hotel_segments` | `object[]?` | 分段住宿資料 |
| `lodging_summary` | `string?` | 住宿摘要 |
| `total_cost` | `number?` | 估算總費用 |
| `date_range` | `string?` | 日期摘要 |
| `cost_breakdown` | `string?` | 費用拆解 |
| `message` | `string?` | 成功或錯誤訊息 |
| `trip_scope` | `string` | 最終判定旅遊範圍 |
| `skip_flight` | `boolean` | 是否跳過航班 |
| `skip_hotel` | `boolean` | 是否跳過住宿 |

最小 request 範例：

```json
{
  "query": "2026 年 5 月想從台北去東京 5 天 4 夜，喜歡動漫、美食和輕鬆步調",
  "trip_scope": "international",
  "need_hotel": true,
  "pace": "relaxed"
}
```

### `POST /api/plan_lodging`

行程定稿後規劃住宿。短天數通常回單一住宿段；較長天數可切成多段住宿。飯店來源目前透過後端飯店工具查詢，會回主選飯店、候選飯店、分段住宿與費用摘要。

Request：`PlanLodgingRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `query` | `string` | 原始旅遊需求 |
| `itinerary` | `DayItinerary[]` | 已定稿行程 |
| `trip_scope` | `string` | `domestic` 或 `international` |
| `need_hotel` | `boolean` | 若為 `false`，直接回 `no_hotel` |
| `force_skip_flight` | `boolean` | 是否跳過航班 |
| `transport_pref` | `string` | 交通偏好 |
| `pace` | `string` | 行程步調 |
| `dietary_notes` | `string` | 飲食偏好 |
| `travel_with_kids` | `boolean` | 是否親子 |
| `travel_with_seniors` | `boolean` | 是否有長輩 |
| `flight` | `object?` | 既有航班資訊，用於總費用估算 |

Response：`PlanLodgingResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `status` | `string` | `success` 或 `error` |
| `hotel` | `object?` | 第一段或主要住宿 |
| `hotel_options` | `object[]?` | 第一段住宿候選 |
| `hotel_segments` | `object[]?` | 每段住宿的日期、晚數、飯店與估算費用 |
| `lodging_mode` | `string?` | `single_hotel`、`multi_hotel`、`no_hotel` |
| `lodging_summary` | `string?` | 住宿摘要 |
| `total_cost` | `number?` | 航班加住宿估算總費用 |
| `cost_breakdown` | `string?` | 費用拆解 |
| `message` | `string?` | 補充訊息 |

### `POST /api/export_guideline_pdf`

將目前行程匯出為旅行指南 PDF。

Request：`GuidelinePdfRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `query` | `string` | 原始旅遊需求，可空 |
| `plan` | `object` | 目前完整 plan，必須包含 `itinerary` |

Response：

- 成功：`application/pdf`
- Header：`Content-Disposition: attachment; filename="travel-guideline.pdf"`
- 失敗：`400`，沒有 itinerary；`500`，PDF 產生失敗

### `POST /api/chat_companion`

主對話用的輕量陪跑回覆。不會修改正式行程，只回 1 到 2 句狀態確認或正在處理的短訊息。

Request：`ChatCompanionRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `message` | `string` | 使用者最新訊息 |
| `query` | `string?` | 原始需求 |
| `itinerary` | `DayItinerary[]?` | 目前行程摘要 |
| `history` | `ChatCompanionTurn[]` | 最近主對話紀錄，元素為 `{ role, text }` |

Response：

```json
{
  "reply": "收到，我正在幫你處理這個調整。"
}
```

### `POST /api/trip_adjust`

已有正式行程後，用自然語言產生 structured revision proposal。這是新版互動修訂流程：後端只產生提案，不直接覆蓋行程；前端確認後才套用 `proposed_plan`。

Request：`TripAdjustRequest`

| 欄位 | 型別 | 預設 | 說明 |
|---|---|---|---|
| `message` | `string` | 必填 | 使用者想改的內容 |
| `query` | `string` | `""` | 原始需求 |
| `current_plan` | `object` | 必填 | 目前正式行程，必須包含 `itinerary` |
| `preferences` | `object` | `{}` | 前端偏好狀態 |
| `history` | `object[]` | `[]` | 最近對話 |
| `scope` | `string` | `global` | `global` 或 `day` |
| `day` | `int?` | `null` | 若 scope 為 day，指定第幾天 |

Response：`TripAdjustResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `reply` | `string` | 給使用者看的說明 |
| `intent` | `string` | 例如 `day_revision`、`global_revision`、`price_compare` |
| `comparison` | `object?` | 價格或方案比較資訊 |
| `change_summary` | `string[]` | 變更摘要 |
| `affected_days` | `int[]` | 受影響天數 |
| `day_patches` | `DayPatch[]` | 每日 before / after 差異 |
| `proposed_plan` | `object?` | 可套用的新 plan，通常由 current_plan 加上 patch 合成 |
| `requires_confirmation` | `boolean` | 是否需要前端確認，通常為 `true` |

`DayPatch`：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `day` | `int` | 第幾天 |
| `before` | `object` | 原本 `{ title, content }` |
| `after` | `object` | 修改後 `{ title, content }` |
| `reason` | `string` | 修改原因 |

### `POST /api/discuss`

舊版每日討論 API。若只傳單日內容，回傳單日更新；若同時傳 `full_itinerary`，可支援跨日搬移、交換天數、清空某天等操作，並在必要時補排空天或重複景點。

Request：`DiscussRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `day` | `int` | 使用者正在討論的天數 |
| `day_title` | `string` | 該日標題 |
| `day_content` | `string` | 該日內容 |
| `user_message` | `string` | 使用者訊息 |
| `query` | `string?` | 原始需求 |
| `full_itinerary` | `DayItinerary[]?` | 若提供，啟用跨日調整與 rebalance |
| `trip_scope`、`need_hotel`、`force_skip_flight`、`transport_pref`、`pace`、`dietary_notes`、`travel_with_kids`、`travel_with_seniors` | 多型 | 規劃偏好 |

Response：`DiscussResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `reply` | `string` | 對使用者回覆 |
| `updated_day` | `UpdatedDay?` | 單日更新 |
| `updated_days` | `UpdatedDay[]?` | 多日更新 |
| `itinerary` | `DayItinerary[]?` | 若有 full itinerary，回傳合併與 enrich 後完整行程 |
| `rebalance_note` | `string?` | 自動補排或去重說明 |
| `candidates` | `DiscussCandidate[]?` | 多種排法候選，供使用者先選再合併 |

### `POST /api/discuss_global`

舊版整體行程討論 API。使用者不針對某一天，而是對整份行程提出大方向修改；可用 `keep_titles` 指定必須保留的活動文字。

Request：`DiscussGlobalRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `user_message` | `string` | 整體調整方向 |
| `full_itinerary` | `DayItinerary[]` | 目前完整行程 |
| `keep_titles` | `string[]` | 必須保留的活動或景點原文 |
| `query` | `string?` | 原始需求 |
| 其他偏好欄位 | 多型 | 與 `DiscussRequest` 類似 |

Response：同 `DiscussResponse`。通常 `updated_day` 為 `null`，以 `updated_days` 與 `itinerary` 為主。

### `POST /api/regenerate_following`

修改某日前段內容後，從指定天數之後重新生成後續行程。

Request：`RegenerateFollowingRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `user_query` | `string` | 原始旅遊需求 |
| `from_day` | `int` | 從第幾天之後開始重排 |
| `itinerary` | `DayItinerary[]` | 目前完整行程 |
| 其他偏好欄位 | 多型 | 與 `DiscussRequest` 類似 |

Response：`RegenerateFollowingResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `status` | `string` | `success` 或 `error` |
| `updated_days` | `DayItinerary[]` | 重排後的天數 |
| `message` | `string?` | 補充訊息 |

### `POST /api/manual_attraction`

使用者在暫存區手動新增小眾景點時，後端用景點搜尋補 Google Maps metadata，並回傳前端可直接放入暫存區的 activity。

Request：`ManualAttractionRequest`

| 欄位 | 型別 | 預設 | 說明 |
|---|---|---|---|
| `name` | `string` | 必填 | 景點名稱 |
| `destination` | `string` | `""` | 目的地城市；若空，會嘗試從 `query` 抽取 |
| `query` | `string` | `""` | 原始旅遊需求 |
| `category` | `string` | `attraction` | 景點類型 |
| `note` | `string` | `""` | 使用者備註 |

Response：`ManualAttractionResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `status` | `string` | `ok` 或 `fallback` |
| `found` | `boolean` | 是否找到明確 Google Maps 資料 |
| `message` | `string` | 查詢結果說明 |
| `activity` | `object` | 前端活動資料，包含 title、address、rating、hours、latitude、longitude、thumbnail、link 等 |
| `candidates` | `object[]` | 前 5 筆候選地點 |

## 多人協作端點詳解

協作狀態儲存在 `state/trip_rooms.json`。建立房間時，後端會從 `current_plan.itinerary` 抽出可投票景點，形成 `items`。

### 協作房間回傳結構

常見 room 欄位：

| 欄位 | 說明 |
|---|---|
| `room_id` | 房間 ID |
| `title` | 房間標題 |
| `query` | 原始旅遊需求 |
| `current_plan` | 目前共享正式行程 |
| `owner_name` | 房主名稱 |
| `created_at`、`updated_at` | 建立與更新時間 |
| `plan_version`、`parking_version` | 正式行程與暫存區版本 |
| `shared_parking_lot` | 共享暫存區 |
| `participants` | 旅伴清單 |
| `items` | 可投票景點與候選景點 |
| `votes` | 各景點投票 |
| `feedback` | 留言回饋 |
| `password_required` | 是否需要密碼 |
| `locked` | 未授權取得房間時為 `true` |
| `summary` | 票數統計、最想去與最不想去項目 |

### `POST /api/collab/rooms`

建立共同規劃房間。

Request：`CreateRoomRequest`

| 欄位 | 型別 | 預設 | 說明 |
|---|---|---|---|
| `title` | `string` | `共同旅遊規劃` | 房間標題 |
| `query` | `string` | `""` | 原始需求 |
| `current_plan` | `object` | 必填 | 必須包含 `itinerary` |
| `shared_parking_lot` | `object[]` | `[]` | 初始共享暫存區 |
| `owner_name` | `string` | `房主` | 房主名稱 |
| `password` | `string` | `""` | 房間密碼，空字串代表公開 |

Response：去敏後的 room。

錯誤：

- `400`：`current_plan` 不含 `itinerary`

### `GET /api/collab/rooms/{room_id}`

取得房間狀態。若房間有密碼，必須提供正確密碼或已加入的 `participant_id` 才能看到完整內容。

Query parameters：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `password` | `string` | 房間密碼 |
| `participant_id` | `string` | 已加入房間的旅伴 ID |

Response：

- 授權成功：完整 room
- 未授權且房間有密碼：只回公開 metadata，`locked: true`
- `404`：找不到房間

### `POST /api/collab/rooms/{room_id}/participants`

加入房間。

Request：`JoinRoomRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `display_name` | `string` | 旅伴顯示名稱 |
| `password` | `string` | 房間密碼，公開房可空 |

Response：

```json
{
  "room": {},
  "participant": {
    "participant_id": "abc123",
    "display_name": "旅伴",
    "joined_at": "2026-06-20T..."
  }
}
```

錯誤：

- `403`：密碼錯誤
- `404`：找不到房間

### `POST /api/collab/rooms/{room_id}/votes`

對某個景點投票。

Request：`VoteRequest`

| 欄位 | 型別 | 預設 | 說明 |
|---|---|---|---|
| `participant_id` | `string` | 必填 | 旅伴 ID |
| `poi_id` | `string` | 必填 | 景點 ID |
| `vote_value` | `string` | `neutral` | `want`、`neutral`、`avoid` |
| `note` | `string` | `""` | 投票備註 |

Response：更新後 room。

錯誤：

- `400`：尚未加入房間
- `404`：房間或景點不存在

### `POST /api/collab/rooms/{room_id}/feedback`

新增旅伴留言。

Request：`FeedbackRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `participant_id` | `string` | 旅伴 ID |
| `note` | `string` | 留言內容 |

Response：更新後 room。

### `PUT /api/collab/rooms/{room_id}/plan`

同步共享正式行程。更新後會重新抽取正式行程中的可投票景點，但保留旅伴新增的 candidate items。

Request：`SyncPlanRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `participant_id` | `string` | 旅伴 ID |
| `current_plan` | `object` | 新正式行程，必須包含 `itinerary` |
| `change_note` | `string` | 變更說明 |
| `base_plan_version` | `int?` | 前端持有的版本，目前 request 有收但後端尚未做衝突檢查 |

Response：更新後 room。

### `PUT /api/collab/rooms/{room_id}/parking_lot`

同步共享暫存區。

Request：`SyncParkingLotRequest`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `participant_id` | `string` | 旅伴 ID |
| `shared_parking_lot` | `object[]` | 共享暫存區項目 |
| `change_note` | `string` | 變更說明 |
| `base_parking_version` | `int?` | 前端持有的版本，目前 request 有收但後端尚未做衝突檢查 |

Response：更新後 room。

### `POST /api/collab/rooms/{room_id}/candidates`

旅伴新增候選景點。後端會嘗試用目的地與景點名稱查 Google Maps metadata，再加入協作 `items`。

Request：`AddCandidateRequest`

| 欄位 | 型別 | 預設 | 說明 |
|---|---|---|---|
| `participant_id` | `string` | 必填 | 旅伴 ID |
| `name` | `string` | 必填 | 候選景點名稱 |
| `destination` | `string` | `""` | 目的地 |
| `query` | `string` | `""` | 原始需求 |
| `category` | `string` | `attraction` | 類型 |
| `note` | `string` | `""` | 備註 |

Response：更新後 room，並額外包含：

| 欄位 | 說明 |
|---|---|
| `candidate_message` | 景點 metadata 查詢結果，例如已找到 Google Maps 基本資料 |

## 航班端點詳解

### 共用 request：`SmartFlightSearchRequest`

航班搜尋與比價 API 都使用同一個 request schema。

| 欄位 | 型別 | 預設 | 說明 |
|---|---|---|---|
| `query` | `string` | `""` | 自然語言需求，可包含朋友不可出發日期等 |
| `departure_city` | `string?` | `null` | 出發城市 structured override，例如 `台北` |
| `destination_city` | `string?` | `null` | 目的地城市 structured override，例如 `東京` |
| `year` | `int?` | `null` | 出發年份 |
| `month` | `int?` | `null` | 出發月份，1 到 12 |
| `trip_days` | `int?` | `null` | 旅遊總天數，2 到 60 |
| `nights` | `int?` | `null` | 晚數，1 到 59；若沒有，會由 `trip_days` 推算 |
| `include_checked_baggage` | `boolean` | `false` | 是否偏好含托運行李 |
| `strict_checked_baggage` | `boolean` | `false` | 是否嚴格要求托運行李訊號 |
| `carry_on_bags` | `int` | `0` | 手提行李數 |
| `adults` | `int` | `1` | 成人數 |
| `children` | `int` | `0` | 兒童數 |
| `currency` | `string` | `TWD` | 幣別 |
| `locale` | `string` | `zh-tw` | 語系 |
| `google_country` | `string` | `tw` | Google Flights 國家參數 |
| `require_return_in_month` | `boolean` | `true` | 返程是否必須落在同月份 |
| `unavailable_dates` | `string[]` | `[]` | 不可重疊日期，格式 `YYYY-MM-DD` |
| `max_windows` | `int` | `31` | 最多掃描日期窗，1 到 45 |
| `max_results` | `int` | `3` | 回傳結果數，1 到 20 |
| `hydrate_return_top_n` | `int` | `3` | 前 N 筆補返程明細 |
| `hydrate_leg_prices_top_n` | `int` | `0` | 前 N 筆補單程參考價格 |
| `outbound_candidates_per_window` | `int` | `3` | 每個日期窗保留幾個去程候選 |
| `max_outbound_candidates` | `int` | `18` | 最多去程候選 |
| `max_stops_per_leg` | `int?` | `null` | 每段最多轉機數 |
| `max_leg_duration_minutes` | `int?` | `null` | 每段最長分鐘數 |
| `require_return_leg` | `boolean` | `true` | 是否要求返程明細 |
| `no_cache` | `boolean` | `false` | provider 可用時略過 cache |
| `deep_search` | `boolean` | `false` | provider 可用時啟用深度搜尋 |
| `show_hidden` | `boolean` | `false` | provider 可用時顯示隱藏結果 |

最小 request 範例：

```json
{
  "departure_city": "台北",
  "destination_city": "東京",
  "year": 2026,
  "month": 5,
  "nights": 4,
  "adults": 1,
  "currency": "TWD"
}
```

也可以用自然語言讓後端解析：

```json
{
  "query": "2026 年 5 月從台北去東京 5 天 4 夜，避開 5/10，想找便宜來回票",
  "unavailable_dates": ["2026-05-10"],
  "max_results": 5
}
```

### 共用 response：`SmartFlightSearchResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `status` | `string` | `success`、`error` 或 provider unavailable 狀態 |
| `message` | `string` | 結果摘要 |
| `parsed` | `ParsedFlightSearch` | 解析後查詢條件 |
| `candidate_windows` | `CandidateWindow[]` | 候選去回日期窗 |
| `searched_windows` | `int` | 實際搜尋日期窗數 |
| `cheapest` | `SmartFlightOption?` | 最低價選項 |
| `options` | `SmartFlightOption[]` | 排序後候選 |
| `errors` | `object[]` | provider 或日期窗錯誤 |
| `warnings` | `string[]` | 限制、fallback、部分 provider 不可用等提醒 |

`SmartFlightOption` 重要欄位：

| 欄位 | 說明 |
|---|---|
| `rank` | 排名 |
| `source` | 來源，例如 `serpapi_google_flights`、`amadeus`、`kiwi` |
| `departure_city`、`destination_city` | 城市 |
| `departure_airports`、`arrival_airports` | IATA 機場碼 |
| `departure_date`、`return_date`、`nights` | 去回日期與晚數 |
| `price`、`currency` | 價格與幣別 |
| `outbound`、`return_leg` | 去程與回程 FlightLeg |
| `total_duration_minutes` | 總航程時間 |
| `checked_baggage_signal`、`checked_baggage_note` | 托運行李訊號 |
| `booking_urls` | Google Flights 或 provider deep link |

### `POST /api/flights/cheapest`

使用 SerpApi / Google Flights 搜尋最低價來回票。會解析自然語言、建立日期窗、排除 unavailable dates，取得去程候選後補返程明細，最後依價格、轉機、航程與行李偏好排序。

必要條件：

- `SERPAPI_API_KEY`
- 可解析或明確提供出發城市、目的地城市、年月、晚數或天數

常見錯誤：

- `missing_fields`：缺出發地、目的地、年月、晚數
- `missing_api_key`：未設定 `SERPAPI_API_KEY`
- `no_candidate_windows`：日期限制後沒有可搜尋日期窗
- `no_priced_flights`：provider 沒有回可計價航班

### `POST /api/flights/serpapi/cheapest`

`/api/flights/cheapest` 的 alias，功能完全相同。適合前端或測試明確指定 SerpApi 來源。

### `POST /api/flights/amadeus/cheapest`

使用 Amadeus Flight Offers 查詢來回票。

必要條件：

- `AMADEUS_CLIENT_ID`
- `AMADEUS_CLIENT_SECRET`

限制：

- Amadeus provider 需要明確 IATA origin/destination。若城市對應多機場，後端會取可用 IATA。

### `POST /api/flights/duffel/cheapest`

使用 Duffel Offers 查詢航班，偏商業訂位與 NDC 來源，保留為獨立查詢來源，不在 `/compare` 預設四源內。

必要條件：

- `DUFFEL_ACCESS_TOKEN`

### `POST /api/flights/kiwi/cheapest`

使用 Kiwi.com Tequila Search 查詢，較適合找廉航與拼接低價票。

必要條件：

- `KIWI_TEQUILA_API_KEY` 或 `TEQUILA_API_KEY`

補充：

- 若 `include_checked_baggage` 為 true，後端會提示 Kiwi 通常需到 booking page 驗證托運行李加價。

### `POST /api/flights/skyscanner/cheapest`

使用 Skyscanner Live Prices 查詢。

必要條件：

- `SKYSCANNER_API_KEY`

選用：

- `SKYSCANNER_MARKET`，預設 `TW`
- `SKYSCANNER_LOCALE`，預設 `zh-TW`
- `SKYSCANNER_LIVE_BASE_URL`
- `SKYSCANNER_POLL_ATTEMPTS`

### `POST /api/flights/compare`

聚合多個 provider 做最低價比價。預設呼叫：

- `serpapi_google_flights`
- `amadeus`
- `skyscanner`
- `kiwi`

不包含 Duffel。若某個 provider 沒設定 key，該 provider 會回 unavailable，不會中斷其他來源。

Response：`FlightCompareResponse`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `status` | `string` | `success` 或 `error` |
| `message` | `string` | 比價摘要 |
| `parsed` | `ParsedFlightSearch` | 解析後條件 |
| `candidate_windows` | `CandidateWindow[]` | 候選日期窗 |
| `searched_windows` | `int` | 搜尋日期窗數 |
| `cheapest` | `SmartFlightOption?` | 全 provider 中最低價 |
| `options` | `SmartFlightOption[]` | 聚合排序後選項 |
| `providers` | `FlightProviderResult[]` | 各 provider 個別結果 |
| `errors` | `object[]` | 聚合錯誤，會附 provider |
| `warnings` | `string[]` | 部分 provider 不可用、幣別不一致等提醒 |

補充：

- 若沒有固定去回日期，Amadeus、Skyscanner、Kiwi 會先抽樣前幾個日期窗以控制 API 額度。
- 聚合排序會優先列指定幣別，再依價格與總航程時間排序。

## 免費／對照版端點詳解

`api_server_free.py` 主要用於比較不同外部資料來源，預設埠 `8001`。

### 差異重點

| 項目 | 主後端 `8000` | 免費／對照版 `8001` |
|---|---|---|
| Planner | `PlannerAgent` | `PlannerFreeAgent` |
| 航班/飯店來源 | SerpApi、Amadeus、Skyscanner、Kiwi 等 | Amadeus |
| 景點來源 | Google Maps candidate pool 等 | Wikipedia 對照流程 |
| 住宿流程 | 先行程，定稿後 `/api/plan_lodging` | 舊式直接在 `/api/plan` 回傳 |
| 端點數 | 完整 | 只有 health、plan、discuss、regenerate_following |

### `GET /api/health`

Response：

```json
{
  "status": "ok",
  "backend": "free_apis"
}
```

### `POST /api/plan`

與主後端同名，但使用 `PlannerFreeAgent`。需要：

- `OPENAI_API_KEY`
- `AMADEUS_CLIENT_ID`
- `AMADEUS_CLIENT_SECRET`

Response 結構和主後端早期 `PlanResponse` 相容，包含 `itinerary`、`flight`、`flight_options`、`hotel`、`hotel_options`、`total_cost`、`date_range`、`cost_breakdown`。

### `POST /api/discuss`

舊版討論流程，功能接近主後端 `/api/discuss`，但不含新版 `candidates` 欄位。

### `POST /api/regenerate_following`

功能接近主後端 `/api/regenerate_following`，但由 `PlannerFreeAgent` 重新生成後續天數。

## 前端目前實際使用的端點

| 前端位置 | API |
|---|---|
| `my-travel-app/src/App.vue` | `/api/plan`、`/api/plan_lodging`、`/api/export_guideline_pdf`、`/api/manual_attraction` |
| `my-travel-app/src/composables/useTripRevision.js` | `/api/trip_adjust` |
| `my-travel-app/src/composables/useDayDiscussion.js` | `/api/discuss`、`/api/regenerate_following` |
| `my-travel-app/src/composables/useGlobalDiscussion.js` | `/api/discuss_global` |
| `my-travel-app/src/composables/useFlightSelection.js` | `/api/flights/compare` |
| `my-travel-app/src/composables/useTripCollaboration.js` | `/api/collab/*` |

## 實作注意事項

- `api_server.py` 只是穩定 launcher 與 ASGI import target；新增主後端路由時建議放在 `api/routers/`，再到 `api/app.py` 掛載。
- 若新增 request/response schema，建議集中放在 `api/schemas.py`，除非該 API 是獨立模組，例如 `api_flight_search.py` 或 `api_collaboration.py`。
- `/api/trip_adjust` 是新版建議流程，前端應讓使用者確認後再套用；`/api/discuss` 與 `/api/discuss_global` 是舊版直接修改流程。
- `/api/plan` 不應在初版草案階段鎖定住宿；住宿請在定稿後呼叫 `/api/plan_lodging`。
- 多人協作目前有 `base_plan_version` 與 `base_parking_version` 欄位，但後端尚未做衝突檢查；若要支援多人同步衝突解決，可從這兩個欄位擴充。
- 航班 `/api/flights/compare` 容忍部分 provider unavailable，前端應同時讀 `providers`、`warnings` 與 `errors` 顯示資料來源狀態。
