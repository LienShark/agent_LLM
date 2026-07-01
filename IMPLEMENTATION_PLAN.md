# 多 Agent 系統實施計劃

## 你的想法分析

你的想法非常完整且具有前瞻性！核心特點：

1. ✅ **多 Agent 架構**：多個專用 Agent，各司其職
2. ✅ **Orchestrator LLM**：LLM 負責統籌和處理不確定性
3. ✅ **階段性規劃**：LLM 規劃每個階段使用哪些 Agent
4. ✅ **詳細行程**：每天每個時段的詳細行程
5. ✅ **訂票連結**：提供實際可用的訂票網址
6. ✅ **Checklist 追蹤**：清楚知道進行到哪裡
7. ✅ **互動微調**：使用者可以與 LLM 討論並調整
8. ✅ **動態 Agent 生成**：當現有 Agent 無法解決時，生成新程式（進階功能）

## 下一步建議（優先順序）

### Phase 1: 基礎架構（本週）

#### 1.1 擴展 PlanningState ✅
- [x] 已創建 `enhanced_model.py`
- [ ] 將現有系統遷移到新的狀態模型
- [ ] 測試 Checklist 機制

#### 1.2 設計專用 Agent 類別
建立基礎 Agent 類別，所有專用 Agent 都繼承自它：

```python
# agents/base_agent.py
class BaseAgent:
    def __init__(self, name: str, llm: ChatOpenAI):
        self.name = name
        self.llm = llm
    
    def execute(self, state: EnhancedPlanningState, params: Dict) -> Dict:
        """執行 Agent 的任務"""
        pass
    
    def update_checklist(self, state: EnhancedPlanningState, task_name: str, status: TaskStatus):
        """更新 checklist"""
        pass
```

專用 Agent：
- `FlightAgent`: 搜尋航班、生成訂票連結
- `HotelAgent`: 搜尋飯店、生成預訂連結
- `AttractionAgent`: 搜尋景點、提供詳細資訊
- `OptimizationAgent`: 分析選項、計算最佳組合
- `ItineraryAgent`: 生成詳細行程（每天每時段）
- `LinkGenerationAgent`: 生成訂票連結

### Phase 2: Orchestrator LLM（下週）

#### 2.1 實現 Orchestrator
- 理解使用者需求
- 規劃執行階段（哪些 Agent、什麼順序）
- 協調 Agent 之間的協作
- 處理不確定性和彈性因素

#### 2.2 階段規劃邏輯
Orchestrator 根據使用者需求，決定需要哪些階段：
- 需求分析階段 → RequirementAgent
- 搜尋階段 → FlightAgent, HotelAgent, AttractionAgent
- 優化階段 → OptimizationAgent
- 行程生成階段 → ItineraryAgent, LinkGenerationAgent

### Phase 3: 詳細行程生成（2 週後）

#### 3.1 ItineraryAgent
- 生成每天每時段的詳細行程
- 考慮交通時間
- 平衡活動強度
- 輸出格式：每天包含多個時段，每個時段有活動、地點、時間

#### 3.2 LinkGenerationAgent
- 根據搜尋結果生成訂票連結
- 提供訂票指南
- 整合到行程中

### Phase 4: 互動式對話系統（3 週後）

#### 4.1 DialogueAgent
- 處理使用者互動
- 理解微調需求（例如：「把第一天改鬆一點」、「這個飯店太貴了」）
- 調用相應 Agent 進行調整

#### 4.2 狀態更新機制
- 使用者提出修改 → DialogueAgent 理解需求
- DialogueAgent 調用相應 Agent → 更新狀態
- 更新 Checklist → 重新生成相關部分

### Phase 5: 進階功能（4-6 週後）

#### 5.1 Agent Generator LLM
- 當現有 Agent 無法解決問題時
- 使用 LLM 生成 Python 小程式
- 動態整合到系統中
- 測試和驗證生成的程式

#### 5.2 Collaborative LLM
- 多個 LLM 協作
- Orchestrator LLM（統籌）
- Agent Generator LLM（生成 Agent）
- Validator LLM（驗證結果）

## 立即開始的具體步驟

### Step 1: 測試新的狀態模型（今天）

```bash
python state/enhanced_model.py
```

### Step 2: 建立基礎 Agent 框架（明天）

創建 `agents/` 目錄，建立基礎 Agent 類別：
- `agents/base_agent.py`: 基礎 Agent 類別
- `agents/flight_agent.py`: FlightAgent
- `agents/hotel_agent.py`: HotelAgent
- `agents/attraction_agent.py`: AttractionAgent

### Step 3: 實現第一個專用 Agent（後天）

選擇 FlightAgent 作為第一個：
- 整合現有的 `search_flights` 工具
- 實現 `execute` 方法
- 更新 Checklist
- 測試完整流程

### Step 4: 實現 Orchestrator 框架（本週末）

創建 `orchestrator.py`：
- 基本框架
- 階段規劃邏輯
- Agent 調用機制

## 技術考量

### 1. Agent 之間的溝通
- 透過 EnhancedPlanningState 共享狀態
- 每個 Agent 讀取和更新狀態
- 使用 Checklist 追蹤進度

### 2. 錯誤處理
- 每個 Agent 都應該處理錯誤
- 更新 Checklist 狀態為 FAILED
- Orchestrator 決定是否重試或跳過

### 3. 並行執行
- 某些 Agent 可以並行執行（例如：FlightAgent 和 HotelAgent 可以同時執行）
- 使用 async/await 實現並行

### 4. 動態 Agent 生成
- 使用 LangChain 的 Code Generation 功能
- 生成 Python 程式碼
- 動態載入和執行
- 安全性考量（沙箱執行）

## 評估指標

為了論文，需要評估：

1. **功能完整性**
   - 能否完成完整的旅遊規劃？
   - 能否處理使用者微調需求？

2. **系統效能**
   - 執行時間
   - API 調用次數
   - Token 消耗

3. **使用者滿意度**
   - 生成的行程品質
   - 訂票連結可用性
   - 互動體驗

4. **系統可靠性**
   - 錯誤處理能力
   - 穩定性
   - 動態 Agent 生成的成功率

## 論文方向建議

基於你的系統，論文可以聚焦：

1. **標題**："A Multi-Agent LLM System for Collaborative Travel Planning with Dynamic Agent Generation"

2. **核心貢獻**：
   - 多 Agent 協作框架
   - Orchestrator LLM 設計模式
   - 動態 Agent 生成機制
   - 混合式規劃系統（LLM + 傳統算法）

3. **實驗設計**：
   - 比較單 Agent vs 多 Agent 系統
   - 評估動態 Agent 生成的效果
   - 使用者研究（10-20 人）
   - 定性和定量分析

## 需要幫助的點

告訴我你想先從哪個部分開始，我可以：
1. 幫你實現基礎 Agent 框架
2. 實現第一個專用 Agent（FlightAgent）
3. 設計 Orchestrator 框架
4. 實現詳細行程生成邏輯
5. 其他你需要的部分
