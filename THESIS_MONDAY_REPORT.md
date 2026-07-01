# 週一報告整理：互動式旅遊規劃系統

> 本文件整理目前系統的研究動機、問題定義、系統架構、已解決問題、仍待改善處與實驗設計。目標是作為與老師 meeting 時的報告底稿。

---

## 1. 研究主軸

本研究不是單純讓 LLM 產生一段漂亮的旅遊文字，而是設計一個：

> **具航班約束、景點 grounding、時段填入、人工修訂與狀態保護能力的互動式旅遊規劃工作台。**

英文題目可暫定：

> **A Stateful Interactive Travel Planning Agent with Grounded Itinerary Revision**

核心定位：

- 一般 ChatGPT / Gemini 可以快速生成旅遊建議，但輸出多半是一次性文字。
- 實際旅遊規劃需要反覆討論、確認航班、替換景點、手動調整順序、保留已定稿內容。
- 因此，本系統將 LLM 產生的旅遊建議轉為可檢查、可編輯、可確認後套用的結構化行程狀態。

---

## 2. 動機、痛點與觀察直覺

### 2.1 觀察到的問題

目前一般 LLM 旅遊規劃常見問題：

1. **時空間可行性不足**
   - 太遠的景點被排得太近。
   - 不知道某些景點需要半天或整天，例如吉卜力公園、遊樂園、滑雪場、大型園區。
   - 跨城市或跨區行程看起來豐富，但交通與住宿銜接沒有被驗證。

2. **景點真實性與資訊過期**
   - LLM 可能安排不存在、已歇業、名稱錯誤或只是幻覺的景點。
   - 即使景點存在，也可能沒有確認地址、營業時間、評價、是否需預約。

3. **旅遊隱含約束不足**
   - LLM 不一定理解用餐時段、停留時間、行李移動、入境緩衝、回程航班前的機場時間。
   - 這些不一定會直接寫在 prompt 裡，但是真實旅遊規劃必須處理。

4. **多輪互動時缺少狀態保護**
   - 使用者可能已經定稿 Day 1，但後續討論 Day 3 時，LLM 重新生成整份行程，導致 Day 1 被意外改掉。
   - 一般聊天介面缺少「正式行程 current plan」「修訂提案 proposed revision」「確認後才套用」的資料模型。

### 2.2 本研究的核心直覺

旅遊規劃不應被視為一次性生成任務，而應被視為：

```text
初版生成
  ↓
使用者確認部分內容
  ↓
針對局部提出修改
  ↓
AI 產生修訂提案
  ↓
使用者選擇套用、局部套用或保留原方案
  ↓
系統維持正式行程狀態
```

所以本研究的重點不是「LLM 第一次就排出完美行程」，而是讓系統能支援真實旅遊規劃中的反覆修訂與人機協作。

---

## 3. 問題定義、目標與解法

### 3.1 問題定義

給定：

- 使用者的旅遊需求。
- 航班或住宿等外部搜尋結果。
- 真實 POI 候選資料。
- 目前正式行程 `current_plan`。
- 使用者後續自然語言修改指令。

系統需要產生：

- 一份初版可執行行程。
- 每日活動、時間、地點與移動摘要。
- 可查證的景點資訊與替代候選。
- 使用者後續修改時的 before / after 修訂提案。
- 使用者確認後才更新的正式行程。

### 3.2 主要目標

1. **Grounded Itinerary Generation**
   - 景點與餐廳盡量從 Google Maps / SerpAPI 候選池取得，而不是讓 LLM 任意捏造。

2. **Flight-aware Planning**
   - 系統先搜尋航班，並保留去回程航班資訊，讓 Day 1 / Day N 行程受到真實抵達與離境時間影響。

3. **Duration-aware Slot Filling**
   - 使用 duration profile 處理一般景點、半日景點、整日景點與用餐活動。

4. **Stateful Revision Workflow**
   - 後續修改不直接覆蓋正式行程，而是產生 `proposedRevision`，由使用者確認後套用。

5. **Human-in-the-loop Editing**
   - 使用者可以手動拖拉、替換、暫存活動，並把人工調整後的天數標記為 dirty，要求 AI 重新檢查。

---

## 4. 系統架構整理

目前系統可分成六層：

```text
User Interaction Layer
  - 初始需求輸入
  - 航班 / 飯店候選確認
  - 行程查看與 Google 評論
  - 自然語言修訂
  - 手動拖拉、替換、暫存

API Layer
  - POST /api/plan
  - POST /api/trip_adjust
  - POST /api/manual_attraction
  - POST /api/plan_lodging
  - 舊版 discuss / discuss_global

State Management Layer
  - PlanningState
  - PlanResponse
  - TripAdjustResponse
  - planResult
  - proposedRevision
  - dirtyDays / parkingLot

Planning & Selection Layer
  - PlannerAgent.generate_initial_plan()
  - execute_plan()
  - selection_v2
  - flight_options / return_flight_options
  - lodging deferred planning

Grounding & Slot Filling Layer
  - search_attractions_v2
  - candidate_pool_v2
  - timetable_skeleton_v2
  - duration_profile
  - slot_filling_validation
  - route_legs summary

Revision & Manual Editing Layer
  - Revision Agent
  - day_patches before / after
  - apply selected days
  - drag itinerary
  - manual Google Maps lookup
```

---

## 5. 主要模組與對應研究問題

### 5.1 `/api/plan`：初版規劃入口

對應檔案：

- `api/services/planning_service.py`
- `main.py`
- `planner/execution.py`
- `planner/selection_v2.py`
- `planner/timetable_v2.py`
- `planner/slot_filling_v2.py`

流程：

```text
PlanRequest
  ↓
build_planning_state()
  ↓
attach_stateful_seed()
  ↓
PlannerAgent.generate_initial_plan()
  ↓
execute_plan()
  ↓
find_best_option_v2()
  ↓
build_timetable_skeleton_v2()
  ↓
fill_timetable_slots_v2()
  ↓
PlanResponse
```

解決的問題：

- 將使用者需求轉成工具搜尋計畫。
- 使用航班、住宿、景點工具取得外部資料。
- 保留航班候選與回程航班，支援使用者改選。
- 以 candidate pool 降低景點幻覺。
- 以 timetable / slot filling 降低活動時間不合理。

目前限制：

- 仍依賴 LLM 產生搜尋計畫，可能漏掉使用者硬需求。
- 外部 API 額度或查無資料時，需要 fallback。
- 交通時間目前多為估算，尚未完整接入大眾交通 API。

---

### 5.2 `selection_v2`：航班與方案選擇

對應檔案：

- `planner/selection_v2.py`

功能：

- 從搜尋結果中挑出航班候選。
- 建立：
  - 最便宜
  - 時間最好
  - 航程最短
- 分開保留 outbound flight 與 return flight。
- 若找不到完整航班/住宿組合，但已有 POI 候選，系統仍可進入「行程草案模式」。

優點：

- Day 1 和最後一天不再是 LLM 憑空安排，而是受到實際航班時間影響。
- 使用者可改選航班，不必接受系統唯一答案。
- 有 `selection_trace` 可說明系統為什麼這樣選。

待改進：

- 航班選擇目前以最低總成本為主，後續可加入「抵達時間與可用行程時間」作為分數。
- Day 1 入境、領行李、交通到市區的 buffer 應更明確。
- 最後一天前往機場 buffer 應與航班起飛時間連動。

---

### 5.3 `search_attractions_v2`：真實 POI grounding

對應檔案：

- `tools/search_attractions.py`
- `api/services/manual_attraction_service.py`

功能：

- 使用 Google Maps 搜尋景點、餐廳、購物、文化等候選。
- 回傳：
  - title
  - address
  - rating
  - reviews
  - hours / open_state
  - latitude / longitude
  - place_id
  - thumbnail
  - source_query / user_intent
- 手動新增景點時，也會用 Google Maps 查詢補 metadata。

解決的問題：

- 降低 LLM 幻覺景點。
- 使用者可按「查看介紹」或 Google 評論確認地點真實存在。
- 手動加入景點後仍盡量保持 grounding，而不是只加入一行文字。

待改進：

- 要將 Google Maps `place_id` 視為核心欄位，前端顯示正式名稱與類型。
- 對於查無資料的手動景點，要明確標記 `needs_verification`。
- 營業時間與休館日目前有資料欄位，但還沒有完整成為 blocking validator。

---

### 5.4 `slot_filling_v2`：時段填入與停留時間

對應檔案：

- `planner/timetable_v2.py`
- `planner/slot_filling_v2.py`
- `planner/slot_constraints_v2.py`
- `planner/route_legs.py`

功能：

- 建立每日 time blocks。
- 根據候選地點與 seed activities 填入活動。
- 使用 duration profile：
  - `meal`: 45-120 分
  - `standard`: 60-180 分
  - `half_day`: 至少 180 分
  - `full_day`: 至少 300 分
- 將吉卜力公園、遊樂園、滑雪場、Disney、Universal 等視為 full-day anchor。
- 產生 route legs，估算相鄰活動距離與移動時間。

解決的問題：

- 避免把大型園區排成 90 分鐘。
- 要求景點必須來自 candidate pool，避免 LLM 自行發明地點。
- 若排程 validation 失敗，會嘗試 repair 或 fallback。

待改進：

- duration profile 目前部分依賴關鍵字，仍需建立更完整的活動類型分類。
- 交通時間目前是估算，不等於真實 Google Maps / 大眾運輸時間。
- 營業時間目前是提示與欄位，尚未完整阻擋錯誤排程。

---

### 5.5 `/api/trip_adjust`：修訂提案而非直接覆蓋

對應檔案：

- `api/services/revision_service.py`
- `my-travel-app/src/composables/useTripRevision.js`
- `my-travel-app/src/components/RevisionPanel.vue`

流程：

```text
使用者已有正式行程 planResult
  ↓
使用者輸入自然語言修改
  ↓
/api/trip_adjust
  ↓
Revision Agent 讀 current_plan 精簡狀態
  ↓
輸出 TripAdjustResponse
  ↓
前端顯示 before / after
  ↓
使用者選擇全部套用、套用勾選天數或保留原方案
```

解決的問題：

- 不讓 LLM 在多輪討論中直接覆蓋正式行程。
- 沒有被影響的天數不應出現在 `day_patches`。
- 使用者可以局部套用，而不是被迫接受整份新行程。

待改進：

- Revision Agent 目前主要依賴 LLM JSON，需更強 schema validation。
- 修訂後應重新跑 route / opening hours / duplication validator。
- 若使用者要求「只改 Day 3」，系統應更嚴格阻擋其他天數被改。

---

### 5.6 前端手動編輯：拖拉、替換、暫存、dirty days

對應檔案：

- `my-travel-app/src/composables/useDragItinerary.js`
- `my-travel-app/src/components/DraggableActivityList.vue`
- `my-travel-app/src/components/ParkingLotPanel.vue`

功能：

- 同一天內拖拉排序。
- 跨天移動活動。
- 從 AI 修訂提案拖單一活動進正式行程。
- 從候選替代活動拖入行程。
- 移到暫存區，避免直接刪除。
- 手動調整後標記 dirty day。
- dirty day 可要求 AI 重新檢查。

解決的問題：

- 使用者不必完全相信 AI。
- AI 建議可被拆解成局部修改。
- 手動編輯後不假裝行程仍然完全合理，而是提醒需重新檢查。

待改進：

- dirty day 重新檢查應回傳明確 validation report。
- 拖拉後應自動重新計算 route legs。
- 跨天移動後應檢查重複景點、營業時間、交通銜接。

---

## 6. 系統優點

1. **比一般 LLM 更具狀態感**
   - 系統有正式行程 `planResult`，不是每次都重新生成文字。

2. **具備修訂保護機制**
   - `/api/trip_adjust` 產生 proposal，使用者確認後才套用。

3. **航班資訊會影響行程**
   - Day 1 與最後一天可根據去回程航班時間安排。

4. **景點 grounding 較強**
   - 使用 Google Maps / SerpAPI 候選池、place_id、地址、評分、評論、經緯度降低幻覺。

5. **考慮大型景點停留時間**
   - `FULL_DAY_HINTS` 與 duration profile 能處理吉卜力、遊樂園、雪場等整日活動。

6. **人機協作能力強**
   - 使用者可以拖拉、替換、暫存、局部套用 AI 建議。

7. **可觀察與可解釋**
   - 有 `selection_trace`、`slot_filling_warnings`、`stateful_seed_alignment`、`route_legs` 等中間資訊可做實驗與報告。

---

## 7. 系統缺點與目前風險

1. **硬需求可能被弱化**
   - 例如使用者說 10 月賞雪，系統若判斷不適合，不能只是默默不排，應明確回覆「10 月名古屋不適合穩定賞雪，是否改成立山黑部或調整月份」。

2. **營業時間尚未完全成為 blocking constraint**
   - 目前有 `opening_hours`、`open_state` 欄位，但還需要檢查日期、星期、最後入場。

3. **交通估算仍不等於真實大眾交通**
   - `route_legs.py` 使用經緯度與簡化公式估算，和 Google Maps public transit 仍可能有差距。

4. **活動分類仍可改進**
   - 目前有 duration profile，但部分依賴關鍵字。
   - 應讓地點標示更清楚：百貨、博物館、美術館、餐廳、主題樂園、交通點等。

5. **第一天/最後一天 buffer 需要更嚴謹**
   - 應顯式處理：入境、領行李、寄放行李、機場交通、回程報到時間。

6. **評估數據尚不足**
   - 目前有案例與系統功能，但若要口試，還需要量化對比。

---

## 8. 遇到的問題與解決方式

| 問題 | 系統解法 | 目前狀態 |
| --- | --- | --- |
| LLM 容易捏造景點 | 使用 `search_attractions_v2` 建立 Google Maps candidate pool | 已實作，仍需強化 place_id 顯示與驗證 |
| 大型景點被排太短 | `duration_profile` 與 `FULL_DAY_HINTS`，將遊樂園/雪場/吉卜力視為 full-day | 已實作，需擴充分類 |
| 航班影響 Day 1 / Day N | `selection_v2` 保留 outbound/return flight options | 已實作，需加強機場 buffer |
| 使用者後續修改會破壞已定稿內容 | `/api/trip_adjust` 回傳 before/after proposal，確認後套用 | 已實作，需加強 validation |
| 使用者只想局部接受 AI 建議 | 前端可套用勾選天數，也可拖單一 AI 建議活動 | 已實作 |
| 手動調整後行程可能不合理 | dirty day 標記並提供「請 AI 檢查」入口 | 已實作入口，需強化後端檢查報告 |
| API 額度或查無資料 | planning service 有 retry、fallback、booking recovery | 已實作 |
| 飯店太早綁死行程 | 先行程、後住宿，`defer_lodging` 與 `/api/plan_lodging` | 已實作方向 |

---

## 9. 實驗設計與量測指標

### 9.1 對比對象

建議比較三組：

1. ChatGPT 直接回答。
2. Gemini 直接回答。
3. 本系統。

### 9.2 測試資料

建議設計 15 到 30 組 prompt，包含：

- 5 組城市內短天數行程。
- 5 組跨城市或近郊行程。
- 5 組含大型園區或整日活動。
- 5 組含航班限制。
- 5 組多輪修訂案例。
- 可選：5 組資訊真實性與冷門景點案例。

### 9.3 指標

| 指標 | 說明 |
| --- | --- |
| Hard Constraint Satisfaction | 是否滿足使用者明確要求，例如日期、天數、必去景點、航班 |
| POI Grounding Rate | 行程中的景點是否有 place_id / 地址 / 評分等可查證資訊 |
| Route Time Error | 系統估算移動時間與人工查詢 Google Maps 的差距 |
| Duration Appropriateness | 大型景點是否給足半天或整天 |
| Unintended Change Rate | 多輪修訂時，未指定修改的天數是否被改動 |
| Revision Acceptance Rate | 使用者是否能接受或局部套用修訂提案 |
| Manual Edit Success | 手動插入/替換/拖拉後是否能保留狀態並標記 dirty |
| Failure Recovery | API 查無資料或 LLM JSON 失敗時是否能 fallback |

### 9.4 建議先做的重點數據

週一如果還沒有完整實驗，可先報告準備做這些表：

1. **交通時間誤差表**
   - 抽 20 段 route legs。
   - 比較系統估算 vs Google Maps public transit / drive。

2. **多輪修訂保護表**
   - 固定 5 份行程。
   - 對每份行程做 3 次局部修改。
   - 記錄未指定天數是否被改動。

3. **大型景點停留時間表**
   - 測試吉卜力、Disney、Universal、滑雪場、美術館、博物館。
   - 看系統是否給 full-day / half-day。

4. **景點 grounding 表**
   - 統計行程活動中有多少比例帶有 place_id、地址或評論。

---

## 10. 週一報告建議順序

### Slide 1：研究主軸

一句話：

> 我想做的不是一次性旅遊聊天機器人，而是可保存狀態、可檢查景點、可根據航班排程、可讓使用者局部修訂的旅遊規劃工作台。

### Slide 2：痛點

列 4 點：

1. 時空間可行性不足。
2. 景點可能幻覺或資訊過期。
3. 缺少旅遊隱含常識。
4. 多輪討論會破壞已定稿行程。

### Slide 3：系統解法總覽

用架構圖：

```text
User Query
  ↓
PlanningState
  ↓
Tool Search: flight / POI / hotel
  ↓
Selection v2: flight options + trace
  ↓
Timetable + Slot Filling v2
  ↓
PlanResult
  ↓
Revision Proposal + Manual Editing
```

### Slide 4：初版規劃流程

講 `/api/plan`：

- 搜尋航班。
- 搜尋真實 POI。
- 選擇方案。
- 填入時段。
- 產生 route legs。

### Slide 5：Grounding 與防幻覺

講 `search_attractions_v2`：

- Google Maps candidate pool。
- place_id、地址、評分、評論、經緯度。
- 查看介紹 / Google 評論。

### Slide 6：時空間與 duration

講 `slot_filling_v2`：

- timetable skeleton。
- duration profile。
- full-day anchor。
- route legs。

### Slide 7：互動修訂

講 `/api/trip_adjust`：

- current_plan。
- before / after。
- selected day apply。
- proposedRevision。

### Slide 8：手動編輯

講前端：

- 拖拉排序。
- 替代方案拖入。
- 暫存區。
- dirty day。
- 請 AI 檢查。

### Slide 9：目前優缺點

優點：

- 狀態保存。
- 航班約束。
- 景點 grounding。
- 人工可控修訂。

缺點：

- 營業時間 validator 尚未完整。
- 交通仍是估算。
- hard constraint 需要更明確顯示。
- 實驗數據待補。

### Slide 10：下一步

1. 加強 hard constraint handling。
2. 營業時間 / 最後入場 / 休館日 validator。
3. 交通時間誤差實驗。
4. 多輪修訂保護實驗。
5. 論文第 1 章與第 3 章初稿。

---

## 11. 給老師的誠實說法

可以這樣講：

> 目前系統不一定保證第一次產生的行程比 ChatGPT 或 Gemini 更精彩，但它的設計重點不同：我把旅遊規劃拆成航班選擇、真實 POI grounding、時段填入、行程狀態保存與修訂確認流程。這讓使用者可以在初版行程上逐步討論與修改，而不是每次讓 LLM 重新生成整份行程。因此，本研究的主要貢獻是建立一個可互動、可驗證、可局部修訂的旅遊規劃工作台。

---

## 12. 目前距離口試的差距

以正式口試標準來看，目前系統功能已經有雛形，但還需要補三件事：

1. **更明確的論文主張**
   - 主張不要放在「比 ChatGPT 排得更漂亮」。
   - 應放在「stateful + grounded + revision workflow」。

2. **量化實驗**
   - 至少完成 15 到 30 組 prompt 對比。
   - 做交通誤差、多輪修訂、POI grounding、hard constraint satisfaction。

3. **系統限制與失敗案例**
   - 主動說明目前營業時間、交通 API、天氣、票券仍有限制。
   - 展示未來如何改善。

估計：

- 若只是週一 meeting：目前整理後已可報告。
- 若是研究進度審查：還需要 1 到 2 週補圖表與案例。
- 若是正式口試：建議再準備 4 到 8 週，重點是數據、論文初稿與 demo 穩定度。

