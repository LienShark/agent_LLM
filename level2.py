import os
from dotenv import load_dotenv

# LangChain 核心導入
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain.agents import AgentExecutor, create_tool_calling_agent

# 導入工具
from tools.search_flights import search_flights
from tools.search_hotel import search_hotels
from tools.search_attractions import search_attractions
from tools.agent_generator import _create_generate_new_agent_tool, get_and_clear_new_tools


def create_react_agent(api_key: str, model_name: str = "gpt-4o", tools: list = None):
    """
    創建一個 Level 2 的 ReAct Agent（使用 LangChain AgentExecutor）
    若傳入 tools，則使用該列表（可包含動態生成的新工具）；否則使用預設工具 + Agent Generator
    """
    llm = ChatOpenAI(api_key=api_key, model=model_name, temperature=0.0)

    if tools is None:
        # 預設：搜尋工具 + Agent Generator（可動態生成新工具）
        generate_tool = _create_generate_new_agent_tool(api_key=api_key, model_name=model_name)
        tools = [search_flights, search_hotels, search_attractions, generate_tool]

    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                """你是一位頂級的行程規劃師。你的任務是根據使用者的請求，一步一步地完成任務。

                **你擁有的工具**：
                - search_flights: 搜尋航班
                - search_hotels: 搜尋飯店（注意：工具名稱是 search_hotels）
                - search_attractions: 搜尋景點（動漫、美食等）
                - generate_new_agent: 當上述工具無法滿足需求時（例如：查天氣、換匯、活動、地鐵等），可呼叫此工具來「動態建立一個新工具」

                **旅遊規劃流程**（若使用者要規劃行程）：
                1. 分析請求：目的地、時間、興趣
                2. 制定策略：生成 2-3 個日期範圍比較
                3. 逐步執行：先 search_flights，再 search_hotels
                4. 找出最便宜組合
                5. 呼叫 search_attractions 搜尋景點
                6. 總結報告

                **當需求超出既有工具時**：
                - 例如使用者問「東京現在天氣如何」「日幣匯率多少」→ 先呼叫 generate_new_agent 建立對應工具
                - 參數：tool_name（snake_case）、description、parameters_json（如 [{{"name":"city","description":"城市"}}]）
                - 建立成功後，系統會自動讓你在下一輪使用新工具

                **重要規則**：
                * 一步一步呼叫工具，觀察結果再決定下一步
                * 日期格式必須是 "YYYY-MM-DD"
                """
            ),
            ("human", "{input}"),
            MessagesPlaceholder(variable_name="agent_scratchpad"),
        ]
    )

    agent = create_tool_calling_agent(llm, tools, prompt)
    agent_executor = AgentExecutor(agent=agent, tools=tools, verbose=True)
    return agent_executor


def run_agent_with_generator(api_key: str, user_query: str, max_rounds: int = 3):
    """
    執行 Agent，若 Agent 建立了新工具則自動重新執行（讓新工具生效）
    """
    base_tools = [search_flights, search_hotels, search_attractions]
    generate_tool = _create_generate_new_agent_tool(api_key=api_key)
    dynamic_tools = []  # 累積所有動態建立的工具
    tools = base_tools + [generate_tool]

    current_input = user_query
    last_output = None

    for round_num in range(max_rounds):
        print(f"\n{'='*60}")
        print(f"--- 第 {round_num + 1} 輪執行 ---")
        print(f"{'='*60}\n")

        agent_executor = create_react_agent(api_key=api_key, tools=tools)
        result = agent_executor.invoke({"input": current_input})
        last_output = result["output"]

        # 檢查是否有新工具被建立
        new_tools = get_and_clear_new_tools()
        if new_tools:
            print(f"\n>>> 偵測到 {len(new_tools)} 個新工具已建立！將以擴充後的工具重新執行...")
            for t in new_tools:
                print(f"    - 新工具: {t.name}")
            dynamic_tools.extend(new_tools)  # 累積保留
            tools = base_tools + dynamic_tools + [generate_tool]
            current_input = f"""【重要】你剛才已成功建立了新工具，現在可以使用了。
請使用這些新工具來完成使用者的原始需求。

使用者的原始需求：{user_query}

請立即呼叫剛建立的新工具來回答。"""
        else:
            # 沒有新工具，結束
            break

    return last_output


if __name__ == '__main__':
    print("--- 執行 Level 2 (ReAct Agent + Agent Generator) 測試 ---")

    load_dotenv()
    local_api_key = os.environ.get("OPENAI_API_KEY")

    if not local_api_key:
        print("請先在 .env 檔案中設定 OPENAI_API_KEY")
    else:
        # 選項 1：純旅遊規劃（不會觸發 Agent Generator）
        user_query_travel = "今年2026年的四月想去東京，幫我找最便宜的五天四夜行程，我對動漫和美食有興趣。"

        # 選項 2：會觸發 Agent Generator（建立天氣查詢工具）
        user_query_weather = "東京現在天氣怎麼樣？我想知道適不適合出門玩。"

        import sys
        if len(sys.argv) > 1 and sys.argv[1] == "weather":
            choice = "2"
        else:
            print("請選擇測試模式：")
            print("  1. 旅遊規劃（既有工具）")
            print("  2. 查天氣（會觸發 Agent Generator 建立新工具）")
            print("  （也可執行: python level2.py weather 直接測試模式 2）")
            try:
                choice = input("輸入 1 或 2（直接 Enter 預設 1）: ").strip() or "1"
            except EOFError:
                choice = "1"

        user_query = user_query_weather if choice == "2" else user_query_travel

        output = run_agent_with_generator(api_key=local_api_key, user_query=user_query)

        print("\n\n--- 任務完成 ---")
        print(f"Agent 的最終回覆：\n{output}")