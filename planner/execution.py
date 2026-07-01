import ast
import json
from typing import Any, Dict

from state.model import PlanningState
from planner.utils import normalize_planner_tool_name


def _callable_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _callable_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


def _parse_tool_call(step: str) -> tuple[str, Dict[str, Any]]:
    try:
        parsed = ast.parse(step, mode="eval")
        call = parsed.body
        if not isinstance(call, ast.Call):
            raise ValueError("not a function call")
        tool_name = normalize_planner_tool_name(_callable_name(call.func))
        params: Dict[str, Any] = {}
        for keyword in call.keywords:
            if not keyword.arg:
                continue
            params[keyword.arg] = ast.literal_eval(keyword.value)
        return tool_name, params
    except Exception:
        tool_name = normalize_planner_tool_name(step.split("(")[0])
        params: Dict[str, Any] = {}
        param_str = step[step.find("(") + 1 : step.rfind(")")]
        for param in param_str.split(", "):
            if "=" in param:
                key, value = param.split("=", 1)
                value = value.strip('"')
                if value == "None":
                    value = None
                params[key] = value
        return tool_name, params


def execute_plan_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    """Execute the validated tool-call plan for a PlanningState."""
    # print("\n--- 執行計劃 ---")
    execution_results = []

    for step in current_state.current_plan:
        # print(f"執行步驟: {step}")
        tool_name = ""
        params: Dict[str, Any] = {}
        try:
            tool_name, params = _parse_tool_call(step)
            if tool_name == "search_flights" and agent._skip_flight(current_state):
                print(f"--- 國內／不查機票模式：跳過航班步驟 {step} ---")
                continue

            tool = next((t for t in agent.tools if t.name == tool_name), None)
            if not tool:
                print(f"--- 找不到工具 {tool_name}，跳過此步驟 ---")
                continue

            result = tool.invoke(params)
            execution_results.append(
                {
                    "tool": tool_name,
                    "params": params,
                    "result": json.loads(result) if isinstance(result, str) else result,
                }
            )
            # print(f"--- 工具 {tool_name} 執行結果: {result} ---")
        except Exception as e:
            print(f"--- 執行 {step} 失敗: {str(e)} ---")
            execution_results.append({"tool": tool_name, "params": params, "error": str(e)})

    if (
        agent._skip_flight(current_state)
        and agent._need_hotel(current_state)
        and not agent._defer_lodging(current_state)
    ):
        extra = agent._inject_domestic_hotel_if_missing(current_state, execution_results)
        execution_results.extend(extra)

    current_state.execution_history = execution_results
    current_state.search_results = {}
    for result in execution_results:
        if "result" in result:
            date_key = (
                result["params"].get("departure_date")
                or result["params"].get("checkin_date")
                or result["params"].get("destination")
                or result["params"].get("category")
                or result["tool"]
            )
            if date_key not in current_state.search_results:
                current_state.search_results[date_key] = []
            current_state.search_results[date_key].append(result)
    return current_state
