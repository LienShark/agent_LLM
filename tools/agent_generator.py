# -*- coding: utf-8 -*-
"""
Agent Generator: 當現有工具無法解決問題時，用 LLM 動態生成新的 Python 工具
"""
import json
import re
import logging
from typing import List
from pydantic import BaseModel, Field, create_model

from langchain_core.tools import StructuredTool
from langchain_openai import ChatOpenAI

logger = logging.getLogger(__name__)

# 儲存動態生成的新工具，供 level2 取得
_newly_created_tools: List[StructuredTool] = []


def get_and_clear_new_tools() -> List[StructuredTool]:
    """取得並清空新建立的工具列表"""
    global _newly_created_tools
    tools = _newly_created_tools.copy()
    _newly_created_tools.clear()
    return tools


def _create_generate_new_agent_tool(api_key: str, model_name: str = "gpt-4o") -> StructuredTool:
    """建立 generate_new_agent 工具（需要 api_key 來呼叫 LLM）"""

    class GenerateAgentInput(BaseModel):
        tool_name: str = Field(
            description="新工具的名稱，使用 snake_case，例如 get_weather、search_events"
        )
        description: str = Field(
            description="這個工具要做什麼的詳細描述。例如：查詢指定城市的即時天氣"
        )
        parameters_json: str = Field(
            default="[]",
            description='參數列表，JSON 格式。例如：[{"name": "city", "description": "城市名稱"}]'
        )

    llm = ChatOpenAI(api_key=api_key, model=model_name, temperature=0.0)

    def _generate_and_register(
        tool_name: str,
        description: str,
        parameters_json: str,
    ) -> str:
        global _newly_created_tools

        try:
            params_list = json.loads(parameters_json) if parameters_json.strip() else []
        except json.JSONDecodeError:
            return json.dumps({
                "status": "error",
                "message": f"parameters_json 格式錯誤，請使用正確的 JSON 陣列"
            })

        # 安全檢查：禁止危險的模組和關鍵字
        forbidden = ["os.", "subprocess", "eval(", "exec(", "__import__", "open(", "file(", "compile("]

        params_example = json.dumps({p.get("name", "key"): "value" for p in params_list}) if params_list else '{"query": "..."}'

        prompt = f"""你需要生成一個 Python 函數，必須滿足以下要求：

**函數名稱**: {tool_name}
**功能描述**: {description}
**參數建議**: {json.dumps(params_list, ensure_ascii=False)}

請生成完整的 Python 函數程式碼，要求：
1. 函數必須名為 `{tool_name}`
2. 函數簽名必須是: def {tool_name}(query: str) -> str
   - query 是一個 JSON 字串，包含所需參數，例如 {params_example}
3. 函數開頭要用 params = json.loads(query) 解析參數
4. 函數必須 return 一個 str，內容為 JSON 字串（使用 json.dumps）
5. 只能使用：json, requests, re, datetime, math
6. 不准使用：os, subprocess, eval, exec, open, file
7. 可用 requests.get() 呼叫公開 API，或回傳模擬資料
8. 只輸出 Python 程式碼，不要任何說明或 markdown
9. 函數要有簡短 docstring

範例：
```python
def {tool_name}(query: str) -> str:
    \"\"\"{description}\"\"\"
    import json
    params = json.loads(query)
    # 實作...
    return json.dumps({{"result": "..."}})
```
"""

        try:
            response = llm.invoke(prompt)
            code = response.content if hasattr(response, 'content') else str(response)
        except Exception as e:
            logger.error(f"LLM 呼叫失敗: {e}")
            return json.dumps({"status": "error", "message": f"LLM 呼叫失敗: {str(e)}"})

        # 提取程式碼區塊
        code_match = re.search(r'```(?:python)?\s*(.*?)```', code, re.DOTALL)
        if code_match:
            code = code_match.group(1).strip()
        else:
            code = code.strip()

        # 安全檢查
        for bad in forbidden:
            if bad in code:
                return json.dumps({
                    "status": "error",
                    "message": f"生成的程式碼包含禁止的關鍵字: {bad}"
                })

        # 建立安全的執行環境
        safe_globals = {
            "json": __import__("json"),
            "requests": __import__("requests"),
            "re": __import__("re"),
            "datetime": __import__("datetime"),
            "math": __import__("math"),
            "__builtins__": __builtins__,
        }

        try:
            exec(code, safe_globals)
        except Exception as e:
            return json.dumps({
                "status": "error",
                "message": f"程式碼執行/編譯失敗: {str(e)}"
            })

        if tool_name not in safe_globals:
            return json.dumps({
                "status": "error",
                "message": f"生成的程式碼中找不到函數 {tool_name}"
            })

        raw_fn = safe_globals[tool_name]

        # 包裝：將 LangChain 傳入的 kwargs 轉成 JSON 字串給生成的函數
        def _wrapped(**kwargs) -> str:
            return raw_fn(json.dumps(kwargs, ensure_ascii=False))

        # 建立 args_schema
        fields = {}
        for p in params_list:
            name = p.get("name", "query")
            desc = p.get("description", "")
            fields[name] = (str, Field(description=desc))
        if not fields:
            fields["query"] = (str, Field(description="查詢內容"))

        ArgsSchema = create_model(f"{tool_name}_input", **fields)

        # 包裝成 LangChain Tool
        new_tool = StructuredTool.from_function(
            func=_wrapped,
            name=tool_name,
            description=description,
            args_schema=ArgsSchema,
        )

        _newly_created_tools.append(new_tool)
        logger.info(f"成功建立新工具: {tool_name}")

        return json.dumps({
            "status": "success",
            "tool_name": tool_name,
            "message": f"工具「{tool_name}」已成功建立！你現在可以呼叫它來完成任務。請繼續使用這個新工具。"
        })

    return StructuredTool.from_function(
        func=_generate_and_register,
        name="generate_new_agent",
        description="""當現有工具（search_flights, search_hotels, search_attractions）無法滿足使用者需求時，呼叫此工具來「動態生成一個新的工具」。
例如：使用者想查天氣、查活動、換匯率、查地鐵路線等，而現有工具做不到時，就呼叫 generate_new_agent。
參數：tool_name（新工具名, snake_case）、description（新工具做什麼）、parameters_json（參數的 JSON 陣列）。""",
        args_schema=GenerateAgentInput,
    )
