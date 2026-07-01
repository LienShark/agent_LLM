# Pydantic 是什麼？為什麼需要它？

## 問題解釋

你看到的錯誤是因為：
1. **你的系統預設使用 Python 2.7**（已停止維護）
2. **pydantic 需要 Python 3.6+**
3. **解決方法**：使用 `pip3` 或 `python3 -m pip` 來安裝

## Pydantic 是什麼？

**Pydantic** 是一個 Python 資料驗證庫，用於：
- ✅ **資料驗證**：確保資料類型正確（例如：確保日期是日期格式，不是字串）
- ✅ **資料模型**：定義結構化的資料模型（類似於資料庫的表結構）
- ✅ **自動轉換**：自動轉換資料類型（例如：字串 "123" 自動轉成數字 123）
- ✅ **錯誤處理**：當資料不符合要求時，會自動報錯

## 在你的專案中的用途

在你的專案中，Pydantic 主要用於：

### 1. 定義狀態模型（State Model）

```python
# state/model.py
from pydantic import BaseModel

class PlanningState(BaseModel):
    user_query: str              # 必須是字串
    constraints: Dict = {}       # 必須是字典
    current_plan: List[str] = [] # 必須是字串列表
    global_score: Optional[float] = None  # 可以是浮點數或 None
```

**好處**：
- 確保 `user_query` 一定是字串，不會是其他類型
- 如果傳入錯誤類型，會自動報錯
- 自動生成 JSON 序列化/反序列化功能

### 2. 定義工具參數（Tool Parameters）

```python
# tools/search_flights.py
from pydantic import BaseModel, Field

class FlightSearchInput(BaseModel):
    departure_city: str = Field(description="出發城市")
    destination_city: str = Field(description="目的地城市")
    departure_date: str = Field(description="出發日期，格式為 YYYY-MM-DD")
```

**好處**：
- LangChain 可以根據這個模型自動驗證參數
- 確保傳入的參數格式正確
- 自動生成 API 文檔

### 3. 在你新建立的 enhanced_model.py 中

```python
class ChecklistItem(BaseModel):
    task_name: str
    phase: Phase
    status: TaskStatus = TaskStatus.PENDING
    agent_name: Optional[str] = None
```

**好處**：
- 確保 checklist 項目的結構一致
- 自動驗證資料類型
- 可以輕鬆轉換為 JSON

## 為什麼需要 Pydantic？

### 沒有 Pydantic 的問題：

```python
# 如果沒有 Pydantic，你可能會這樣寫：
state = {}
state["user_query"] = "我要去東京"
state["global_score"] = "95.5"  # 應該是數字，但寫成字串了
# 後續使用時會出錯，但錯誤可能在很晚才發現
```

### 使用 Pydantic 的好處：

```python
# 使用 Pydantic：
state = PlanningState(
    user_query="我要去東京",
    global_score="95.5"  # ❌ 會立即報錯：應該是 float，不是 str
)
# 錯誤會立即被發現，不需要等到執行時
```

## 正確的安裝方法

### 方法 1：使用 pip3（推薦）

```bash
pip3 install pydantic
```

### 方法 2：使用 python3 -m pip

```bash
python3 -m pip install pydantic
```

### 方法 3：從 requirements.txt 安裝（最佳）

```bash
pip3 install -r requirements.txt
```

這樣會安裝所有需要的套件，包括 pydantic。

## 總結

- **Pydantic** 是一個資料驗證庫，確保資料類型正確
- 在你的專案中用於定義**狀態模型**和**工具參數**
- 可以**自動驗證**和**轉換資料類型**
- 需要 **Python 3.6+**，所以要用 `pip3` 安裝
