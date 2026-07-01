# 該文件主要用來介紹各個可調用Tool<br>（包含如何使用 / 被誰使用 / 使用邏輯與待改善部分）
## 景點搜尋（tools/search_attraction.py）
### 主要流程
有三個地方有機會呼叫到該tool 分別是
- __初始規劃時__： 前端呼叫API (api/routers/planning.py) &rarr; 建立 PlannerAgent &rarr; <br>執行_build_search_topic_steps 產生搜尋關鍵字 &rarr; 產生 search_attractions_v2(...) 字串 &rarr; execute_plan_for_state 這裡才真的呼叫 search_attractions_v2() 真的去把景點資訊抓回來。 <br>
- __手動新增景點__: 當有使用者手動加入自己的景點時會啟動 manual_attraction_response(api/routers/manual_attraction.py) 來補足景點資訊
- __多人協作新增候選景點__：當旅伴在協作房間新增候選景點時會啟動 add_collaboration_candidate(api_collaboration.py) &rarr; _resolve_candidate_place() &rarr; search_attractions_v2.invoke(...) 來補足景點資訊，最後寫進共同房間的 items 裡。

### 手動新增景點與多人協作候選景點的資料差異
這兩個流程底層都是用 search_attractions_v2 去查 Google Maps metadata，但產出的資料外層不同。

- __手動新增景點__：回傳單一 ManualAttractionResponse，主要資料放在 activity。<br>
  API：POST /api/manual_attraction

```json
{
  "status": "ok",
  "found": true,
  "message": "已找到 Google Maps 基本資料。",
  "activity": {
    "text": "• 景點名稱",
    "title": "景點名稱",
    "source": "manual_google_maps",
    "manual": true,
    "needs_verification": false,
    "address": "...",
    "rating": 4.3,
    "place_id": "..."
  },
  "candidates": []
}
```

- __單人暫存區實際使用時__：前端會再包一層 parking item，讓拖拉時可以識別是哪一個暫存項目。<br>
  目前在 my-travel-app/src/composables/useDragItinerary.js 處理。

```json
{
  "id": "park-xxxxx",
  "fromDay": null,
  "activity": {
    "text": "• 景點名稱",
    "title": "景點名稱",
    "source": "manual_google_maps"
  }
}
```

- __多人協作新增候選景點__：回傳更新後的整個 room，新增景點會被包成 items 裡的一個 candidate。<br>
  API：POST /api/collab/rooms/{room_id}/candidates

```json
{
  "room_id": "abc123",
  "items": [
    {
      "poi_id": "cand-xxxxx",
      "source": "candidate",
      "day": null,
      "index": null,
      "title": "景點名稱",
      "text": "• 景點名稱",
      "added_by": "participant_id",
      "metadata": {
        "text": "• 景點名稱",
        "title": "景點名稱",
        "source": "shared_candidate_google_maps",
        "address": "...",
        "rating": 4.3,
        "place_id": "..."
      },
      "raw_candidates": [],
      "created_at": "..."
    }
  ],
  "candidate_message": "已找到 Google Maps 基本資料。"
}
```

差異整理：
- 單人暫存區只需要 id、fromDay、activity，主要是為了拖拉、移回行程、顯示暫存資料。
- 多人協作需要 poi_id，因為投票 votes 會用 poi_id 當 key。
- 多人協作需要 source、day、index，因為同一個 room.items 會同時放「正式行程抽出的景點」與「旅伴新增候選景點」。
- 多人協作外層的 title、text 與 metadata 裡的 title、text 有重複，主要是為了列表顯示、summary、投票統計時不用每次進 metadata 取資料。

### 未來可考慮統一
目前單人暫存區與多人協作候選景點其實都有 wrapper，只是欄位命名不同：
- 單人：id / fromDay / activity
- 多人：poi_id / day / index / metadata

未來可以考慮統一成類似：

```json
{
  "item_id": "xxx",
  "source": "manual | plan | candidate",
  "origin": {
    "day": null,
    "index": null
  },
  "activity": {
    "text": "• 景點名稱",
    "title": "景點名稱",
    "address": "...",
    "rating": 4.3
  },
  "added_by": null
}
```

如果未來要調整程式，主要會動到：
- __手動新增景點後端__：api/services/manual_attraction_service.py
- __多人協作候選後端__：api_collaboration.py
- __協作 room item 結構__：collaboration/trip_room_store.py
- __單人暫存區拖拉資料__：my-travel-app/src/composables/useDragItinerary.js
- __手動新增景點前端入口__：my-travel-app/src/App.vue 的 handleManualParkingAdd()
- __暫存區顯示__：my-travel-app/src/components/ParkingLotPanel.vue
- __協作面板顯示與投票__：my-travel-app/src/components/CollaborationPanel.vue

## 飯店搜尋／住宿規劃（tools/search_hotel.py）
### 主要設計方向
目前住宿邏輯應該採用「先行程、後住宿」：
- __初始規劃階段不應該交給 LLM 呼叫 search_hotels__。<br>
  /api/plan 只負責產生航班候選（如需要）、景點/餐廳候選、每日行程草案。住宿會先標成 `lodging_mode = "draft"`。
- __行程定稿後才查住宿__。<br>
  使用者確認整趟旅程與每日活動後，前端呼叫 POST /api/plan_lodging，再由後端明確呼叫 search_hotels。
- __LLM 可以協助摘要住宿偏好，但不負責決定何時查飯店__。<br>
  飯店搜尋是明確的後置 stage，應由後端根據已定稿 itinerary、日期、目的地、住宿晚數與交通偏好觸發。

這樣做的原因是：飯店位置高度依賴每日活動區域。如果太早讓 LLM 搜飯店，容易先選到便宜住宿，但後續行程每天跨區移動，反而讓整體動線變差。

### 目前流程
目前有兩段住宿相關流程：

- __初始規劃時__：前端呼叫 API (api/routers/planning.py) &rarr; planning_service.build_planning_state() 建立 PlanningState。<br>
  若使用者需要住宿，constraints 會設定 `defer_lodging = true`，代表本階段只排行程，不查飯店。
- __PlannerAgent 產生工具計畫時__：main.py 的 _available_tools_for_state() 會在 `defer_lodging = true` 時不暴露 search_hotels；即使 LLM 偷產生 search_hotels，generate_initial_plan() 後段也會把它移除。
- __/api/plan 回傳時__：planning_service 會把 final payload 改成住宿草案狀態：

```json
{
  "lodging_mode": "draft",
  "hotel": null,
  "hotel_options": [],
  "hotel_segments": [],
  "lodging_summary": "行程草案已建立；請在行程定稿後再規劃住宿。"
}
```

- __行程定稿後__：前端 App.vue 的 planLodgingAfterFinalize() 呼叫 POST /api/plan_lodging。<br>
  後端路徑為 api/routers/lodging.py &rarr; api/services/lodging_service.py &rarr; build_hotel_segments_after_finalize() &rarr; search_hotels.invoke(...)。

### search_hotels 工具輸入與輸出
search_hotels 是實際查飯店的工具，底層使用 SerpApi 的 Google Hotels。

工具參數：
```json
{
  "destination": "東京",
  "checkin_date": "2026-03-10",
  "checkout_date": "2026-03-14",
  "sort_by": "price",
  "sort_order": "asc"
}
```

回傳格式大致為飯店列表：
```json
[
  {
    "name": "飯店名稱",
    "price": 3200,
    "rating": 4.3,
    "reviews": 1200,
    "description": "...",
    "address": "35.6812, 139.7671"
  }
]
```

若查詢失敗會回傳：
```json
{
  "error": "錯誤原因"
}
```

### 行程定稿後住宿 API
API：POST /api/plan_lodging

前端送出的主要資料：
```json
{
  "query": "2026 年 3 月東京五天四夜",
  "itinerary": [
    {
      "day": 1,
      "title": "抵達與市區初探",
      "content": "上午：抵達東京\n下午：上野公園\n晚上：阿美橫町"
    }
  ],
  "trip_scope": "international",
  "need_hotel": true,
  "transport_pref": "public",
  "pace": "normal",
  "flight": {
    "flight_number": "BRxxx",
    "price": 12000
  }
}
```

後端回傳的主要資料：
```json
{
  "status": "success",
  "hotel": {
    "name": "主選飯店",
    "price": 3200,
    "rating": 4.3
  },
  "hotel_options": [
    {
      "label": "最便宜",
      "hotel": {
        "name": "飯店 A",
        "price": 2800
      }
    },
    {
      "label": "CP值最高",
      "hotel": {
        "name": "飯店 B",
        "price": 3200
      }
    }
  ],
  "hotel_segments": [
    {
      "segment_id": "s1",
      "start_day": 1,
      "end_day": 4,
      "checkin_date": "2026-03-10",
      "checkout_date": "2026-03-14",
      "nights": 4,
      "area_hint": "東京",
      "hotel": {
        "name": "主選飯店",
        "price": 3200
      },
      "hotel_options": [],
      "estimated_cost": 12800
    }
  ],
  "lodging_mode": "single_hotel",
  "lodging_summary": "單住宿段（4 晚）",
  "total_cost": 24800,
  "cost_breakdown": "航班 TWD 12000 + 住宿 TWD 12800"
}
```

### 單住宿與分段住宿
目前 lodging_service 裡有漸進式住宿模型：
- __single_hotel__：短天數或只有一段住宿時使用。
- __multi_hotel__：住宿晚數較長時切成多段，目前邏輯是 4 晚以上會切成前半/後半。
- __no_hotel__：使用者選擇自理住宿或不需要住宿。
- __draft__：行程草案階段，表示還沒查住宿。

hotel_segments 是真正比較適合前端長期使用的資料結構，因為它可以支援：
- 同一趟旅程只住一間飯店。
- 長天數旅程分區住不同飯店。
- 每段住宿有自己的 checkin/checkout、候選清單與 estimated_cost。

### 目前限制
目前住宿後置流程已經有基本架構，但仍有幾個地方比較像 placeholder：

- __日期還沒有吃使用者真正旅遊日期__：build_hotel_segments_after_finalize() 目前用 `date.today() + 10` 當 base_checkin。未來應該從使用者 query、航班日期、或 final_itinerary 的 date_range 推出真正入住/退房日。
- __住宿區域還沒有根據每日行程推導__：目前 `area_hint` 只是目的地城市，例如「東京」。未來應該依每日活動、POI 地址、route_legs 或最後停留區域推住宿區。
- __multi_hotel 目前只按晚數切段__：目前 4 晚以上切前半/後半，但還沒有根據「前幾天在東區、後幾天在西區」這種真實動線切。
- __距離當日景點最方便是簡易估分__：目前主要看飯店名稱/地址是否含 station、downtown、市中心、捷運、車站等關鍵字，尚未真的計算飯店到每日 POI 的距離。
- __hotel_options 與 hotel_segments 裡的 hotel_options 有重複__：為了前端相容，目前第一段住宿選項會放在外層 hotel_options，每段也各自有 hotel_options。長期可以統一以前端讀 hotel_segments 為主。

### 未來建議調整
住宿階段可以改成更完整的 deterministic lodging pipeline：

1. 從 final itinerary / selected flight / query 取得真正日期區間。
2. 將每日活動轉成 POI 清單，優先使用已有的 address、place_id、route_legs。
3. 依每日 POI 分布與交通偏好產生住宿區域，例如「新宿/澀谷附近」「上野/東京站附近」。
4. 依住宿段呼叫 search_hotels，而不是只用整座城市查一次。
5. 每段候選飯店用以下指標排序：
   - 價格
   - 評分
   - 評論數
   - 到該段每日景點的平均距離
   - 到車站/機場/返程點的便利性
   - 是否符合親子、長輩、輕鬆節奏等 constraints
6. 回傳 hotel_segments，讓前端以「每段住宿」為主體顯示與選擇。

如果未來要調整程式，主要會動到：
- __住宿後端入口__：api/routers/lodging.py
- __住宿規劃服務__：api/services/lodging_service.py
- __飯店搜尋工具__：tools/search_hotel.py
- __初始規劃住宿草案狀態__：api/services/planning_service.py
- __PlannerAgent 防止初始階段查飯店__：main.py 的 _available_tools_for_state() 與 generate_initial_plan()
- __前端住宿觸發__：my-travel-app/src/App.vue 的 planLodgingAfterFinalize()
- __前端住宿選擇狀態__：my-travel-app/src/composables/useLodgingSelection.js
