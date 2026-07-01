# Current Goal: Stateful Interactive Travel Planning Workspace

本文件專門整理目前專案的短中期目標。重點是把系統從「一次性產生行程」推進成「可持續討論、比較、修訂、手動調整」的互動式旅遊規劃工作台。

## 核心方向

目前系統不應再追求第一次就輸出 90 或 100 分的完美行程，而是先產生一份可用的 60 分初版，再讓使用者透過自然語言與手動操作逐步修成真正想要的版本。

核心價值：

```text
current plan 不被直接覆蓋
AI 產生 proposed revision
使用者確認後才套用
使用者可手動拖拉與微調
系統保留狀態並可重新檢查合理性
```

## 目前最重要的 Demo 閉環

第一階段必須先穩定打通這條流程：

```text
1. 使用者輸入初始旅遊需求
2. 系統產生初版行程
3. 使用者繼續用自然語言提出修改
4. 後端 /api/trip_adjust 產生 AI 修訂提案
5. 前端 RevisionPanel 顯示 before / after
6. 使用者可選擇：
   - 全部套用
   - 套用勾選天數
   - 保留原方案
7. 正式行程 planResult 只有在使用者確認後才更新
```

這是下次 meeting 最應該展示的主線。

## 完整拖拉功能目標

拖拉功能不是單純 UI 特效，而是使用者參與行程修訂的 manual merge/editing 機制。完整版本應支援下列操作。

### 1. 同一天內活動重新排序

使用者可以在同一天內拖拉活動順序。

範例：

```text
Day 2 原本：
1. 上野公園
2. 東京國立博物館
3. 晴空塔

拖拉後：
1. 東京國立博物館
2. 上野公園
3. 晴空塔
```

套用後應更新：

```text
day.activities
day.content
manuallyEditedDays[day] = true
```

拖拉後應顯示提示：

```text
此日已手動調整，建議重新檢查交通與時間。
```

### 2. 跨天拖拉活動

使用者可以把某天的活動拖到另一日。

範例：

```text
把 Day 2 下午的「晴空塔」拖到 Day 3 晚上。
```

拖拉後應更新：

```text
source day 移除該活動
target day 插入該活動
source day / target day 都標記為 dirty
```

需要注意：

```text
跨天拖拉後不應立刻假裝合理
應標示需要重新檢查：
- 營業時間
- 交通銜接
- 行程密度
- 是否重複景點
```

### 3. 從 AI 建議版本拖到目前正式版本

當 RevisionPanel 顯示 before / after 時，使用者應能從 AI 建議版本中拖單個活動到目前正式行程。

用途：

```text
AI 建議版有 4 個修改
使用者只喜歡其中 1 個活動
可以直接拖進 current plan
```

這比「全部套用」更細緻。

資料概念：

```text
proposedRevision.day_patches[].after.content
  ↓ 拆成 activities
拖入 planResult.itinerary[day].activities
```

### 4. 從候選替代活動拖入行程

目前系統已經有 alternatives / candidate pool 的概念。完整拖拉應支援：

```text
可改選候選 chip
  ↓ 拖入某一天某個位置
正式行程插入或替換該活動
```

操作模式：

```text
拖到活動上：替換該活動
拖到活動之間：插入新活動
```

### 5. 拖到暫存區 / 移除區

使用者不一定要直接刪除活動，可以拖到暫存區。

建議 UI：

```text
Parking Lot / 暫存區
- 被移出的活動
- 可以再拖回任一天
- 可以最後一起刪除
```

用途：

```text
保留使用者猶豫中的活動
避免誤刪
讓行程編輯更像 workspace
```

### 6. 拖拉後的重新檢查

拖拉不是結束，而是進入 revalidation。

每次拖拉後，該天應標記：

```text
dirty_days = [2, 3]
```

前端顯示：

```text
Day 2 已手動調整，尚未重新檢查
[請 AI 檢查 Day 2]
```

後端可新增或重用 API：

```text
POST /api/trip_adjust
message = "請檢查 Day 2 手動調整後是否合理，必要時提出修訂提案"
scope = "day"
day = 2
current_plan = planResult
```

AI 應回傳：

```text
是否有時間衝突
是否有營業時間問題
交通是否太遠
是否建議微調順序
```

## 拖拉功能實作階段

### Phase 1: Same-day reorder

最小可用拖拉。

範圍：

```text
只支援同一天內活動排序
不支援跨天
不支援 proposed -> current
```

前端狀態：

```js
const draggingActivity = ref(null)
const manuallyEditedDays = ref({})
```

核心函式：

```js
function onActivityDragStart(day, index) {
  draggingActivity.value = { day, index }
}

function onActivityDrop(day, targetIndex) {
  const src = draggingActivity.value
  if (!src || src.day !== day) return

  const dayObj = planResult.value.itinerary.find((d) => Number(d.day) === Number(day))
  ensureDayActivities(dayObj)

  const activities = [...dayObj.activities]
  const [moved] = activities.splice(src.index, 1)
  activities.splice(targetIndex, 0, moved)

  dayObj.activities = activities
  syncDayContentFromActivities(dayObj)

  planResult.value = { ...planResult.value }
  manuallyEditedDays.value = { ...manuallyEditedDays.value, [day]: true }
  draggingActivity.value = null
}
```

### Phase 2: Cross-day move

範圍：

```text
支援從 Day A 拖到 Day B
拖完標記兩天 dirty
不自動保證合理
```

核心邏輯：

```text
source day remove
target day insert
sync both day content
dirty_days add source and target
```

### Phase 3: Proposed revision manual merge

範圍：

```text
RevisionPanel 的 AI 建議活動可拖到 current plan
使用者可單活動採納
```

需要先把：

```text
patch.after.content
```

拆成：

```js
[
  { text: "• 上午 東京國立博物館", source: "revision", patchDay: 2 },
]
```

### Phase 4: Candidate pool drag-in

範圍：

```text
從 alternatives / candidates 拖入正式行程
可插入或替換
```

需要活動資料帶有：

```js
{
  title,
  description,
  address,
  rating,
  reason,
  source,
}
```

### Phase 5: Revalidation workflow

範圍：

```text
拖拉後按「請 AI 檢查」
後端產生 revision proposal
使用者確認後套用
```

這會把 manual editing 和 AI revision 結合起來。

## 建議新增/調整的檔案

### 前端

```text
my-travel-app/src/components/DraggableActivityList.vue
```

用途：

```text
顯示某一天的 activities
支援同日排序與未來跨天拖拉
```

```text
my-travel-app/src/composables/useDragItinerary.js
```

用途：

```text
集中管理拖拉狀態
onDragStart
onDrop
dirtyDays
parkingLot
```

```text
my-travel-app/src/components/ParkingLotPanel.vue
```

用途：

```text
暫存被拖出的活動
未來可再拖回行程
```

```text
my-travel-app/src/components/RevisionPanel.vue
```

未來擴充：

```text
讓 after 版本中的單個活動可拖出
```

### 後端

短期不一定要新增 API，可以先重用：

```text
POST /api/trip_adjust
```

用自然語言 prompt：

```text
請檢查 Day N 手動調整後的行程是否合理。
```

中期可新增：

```text
POST /api/validate_day
POST /api/validate_itinerary
```

但不要太早拆，先讓 workflow 成立。

## 拖拉與 Revision 的關係

拖拉不是取代 AI revision，而是補足 AI revision。

```text
AI revision:
  系統主動提出 before / after 修改

Drag editing:
  使用者手動合併或微調活動

Revalidation:
  系統檢查手動結果是否合理
```

完整互動應該長這樣：

```text
AI 提出修訂提案
  ↓
使用者全部套用 / 部分套用 / 拖拉微調
  ↓
系統標記 dirty days
  ↓
使用者要求 AI 檢查
  ↓
AI 再提出修訂提案
  ↓
使用者確認
```

## 下次 Meeting 可講法

可以這樣向老師說明：

> 我目前把系統調整為 revision-based interactive planning。系統不再把每次使用者輸入都當成新 query，也不直接覆蓋原行程，而是保留 current plan，產生 proposed revision，讓使用者確認後才套用。接下來我會加入 manual merge 功能，讓使用者可以透過拖拉在 current plan、AI 建議版本與候選活動之間手動調整。拖拉後系統會標記需要重新檢查的天數，並透過 AI revalidation 確認時間、動線與營業時間是否合理。

## 當前優先順序

建議照這個順序做：

```text
1. 先確認 RevisionPanel workflow 可穩定跑
2. 做 DraggableActivityList，同一天內排序
3. 拖拉後標記 dirty day
4. 加入「請 AI 檢查此日」按鈕
5. 支援跨天拖拉
6. 支援 proposed revision 單活動拖入 current plan
7. 支援候選活動拖入行程
8. 加入 Parking Lot
```

不要一開始就做完整跨天 + candidates + revalidation，會很容易卡住。先讓每個階段都能 demo，再逐步擴大。

