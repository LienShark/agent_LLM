# Multi-Agent 旅遊規劃系統架構設計

## 系統概述

這是一個基於多 Agent 協作的旅遊規劃系統，使用 LLM 作為統籌者（Orchestrator），協調多個專用 Agent 來完成複雜的旅遊規劃任務。

## 核心架構

```
使用者
  ↓
Orchestrator LLM (統籌者)
  ↓
├── Phase 1: 需求理解與規劃
│   ├── RequirementAgent (需求分析)
│   └── PlanningAgent (階段規劃)
│
├── Phase 2: 資訊搜尋
│   ├── FlightAgent (航班搜尋)
│   ├── HotelAgent (飯店搜尋)
│   └── AttractionAgent (景點搜尋)
│
├── Phase 3: 優化與選擇
│   ├── OptimizationAgent (成本優化)
│   └── SelectionAgent (最佳選項選擇)
│
├── Phase 4: 行程生成
│   ├── ItineraryAgent (詳細行程生成)
│   └── LinkGenerationAgent (訂票連結生成)
│
└── Phase 5: 互動微調
    └── DialogueAgent (使用者互動與微調)
```

## 主要組件

### 1. Orchestrator LLM
- **職責**：統籌整個規劃流程，決定每個階段使用哪些 Agent
- **特點**：
  - 理解使用者需求
  - 規劃執行階段
  - 處理不確定性和彈性因素
  - 協調 Agent 之間的協作
  - 生成新的 Agent（如果需要的話）

### 2. 專用 Agent 類別

#### FlightAgent
- 搜尋航班資訊
- 比較不同日期和航空公司
- 提供訂票連結

#### HotelAgent
- 搜尋飯店資訊
- 比較價格和評分
- 提供預訂連結

#### AttractionAgent
- 根據興趣搜尋景點
- 提供景點詳細資訊
- 建議遊覽時間

#### OptimizationAgent
- 分析多個選項
- 計算最佳組合（成本、時間等）
- 提供優化建議

#### ItineraryAgent
- 生成詳細的每天每時段行程
- 考慮交通時間
- 平衡活動強度

#### LinkGenerationAgent
- 生成訂票/預訂連結
- 提供操作指南

#### DialogueAgent
- 處理使用者互動
- 理解微調需求
- 調用相應 Agent 進行調整

### 3. State Management (PlanningState)

擴展的狀態模型包含：
- `user_query`: 使用者原始需求
- `phases`: 執行階段列表
- `current_phase`: 當前階段
- `checklist`: 進度檢查清單
- `agent_execution_history`: Agent 執行歷史
- `itinerary`: 詳細行程（每天每時段）
- `booking_links`: 訂票連結
- `dialogue_history`: 對話歷史

### 4. Checklist 機制

每個階段都有對應的 checklist：
- Phase 1: 需求理解 ✓ / 階段規劃 ✓
- Phase 2: 航班搜尋 ✓ / 飯店搜尋 ✓ / 景點搜尋 ✓
- Phase 3: 選項分析 ✓ / 最佳選項 ✓
- Phase 4: 行程生成 ✓ / 連結生成 ✓
- Phase 5: 使用者確認 ✓

## 執行流程

1. **初始化**：使用者提出需求 → Orchestrator 理解需求
2. **階段規劃**：Orchestrator 決定需要哪些階段和 Agent
3. **逐步執行**：每個階段按順序執行，更新 checklist
4. **結果整合**：所有 Agent 的結果整合成完整行程
5. **互動微調**：使用者可以提出修改，DialogueAgent 調用相應 Agent 調整

## 進階功能（未來擴展）

### Agent Generator LLM
- 當現有 Agent 無法解決問題時
- 生成新的 Python 小程式
- 動態整合到系統中

### Collaborative LLM
- 多個 LLM 協作
- 一個負責統籌
- 一個負責生成 Agent
- 一個負責驗證結果

## 實施優先順序

1. **Phase 1**: 擴展 PlanningState，建立 Checklist 機制
2. **Phase 2**: 建立專用 Agent 類別（FlightAgent, HotelAgent 等）
3. **Phase 3**: 實現 Orchestrator LLM
4. **Phase 4**: 實現詳細行程生成（每天每時段）
5. **Phase 5**: 實現互動式對話系統
6. **Phase 6**: 實現連結生成
7. **Phase 7**: 實現 Agent Generator（進階功能）
