# Stateful Trip Demo

這是一個隔離子專案，用來展示「先建立 state，再排行程，再 review/repair」的架構。

它不接原本的 `api_server.py`，也不修改現有 Vue 前端。

目前刻意拿掉：

- 機票搜尋
- 飯店搜尋
- 外部景點搜尋

流程：

```text
user_query
  ↓
StateBuilderAgent：抽 trip_brief
  ↓
ResearchAgent：建立研究方向與需要查證的資料
  ↓
ItineraryBuilderAgent：根據 state 排草稿
  ↓
ReviewAgent：對照 state 檢查問題
  ↓
RepairAgent：有問題時修正
```

## 啟動

```bash
.venv/bin/python stateful_trip_demo/backend/app.py
```

打開：

```text
http://127.0.0.1:8010/
```

## CLI 測試

```bash
.venv/bin/python stateful_trip_demo/backend/run_once.py --example 1
```

## 環境變數

需要：

```env
OPENAI_API_KEY=...
```

可選：

```env
OPENAI_STATEFUL_DEMO_MODEL=gpt-4o-mini
```
