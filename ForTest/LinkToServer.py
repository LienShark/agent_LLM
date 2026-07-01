import openai

# 須與實驗室 ollama list / GET .../api/tags 的 name 完全一致（目前為 llama3:latest）
OLLAMA_BASE = "http://140.113.208.116:31355/v1"

client = openai.Client(
    base_url=OLLAMA_BASE,
    api_key="ollama",
    timeout=120.0,  # 實驗室共用 GPU 時首次推論可能很慢，避免無限卡住
)

try:
    response = client.chat.completions.create(
        model="llama3:latest",
        messages=[
            {"role": "user", "content": "你好，能介紹台灣的棒球實力嗎？用中文回答"}
        ],
        max_tokens=512,
    )
    msg = response.choices[0].message
    print(msg.content or "(空回覆)")
except openai.APIError as e:
    print("API 錯誤:", e)
except Exception as e:
    print("連線或執行失敗:", e)
    print("請確認：VPN、主機 140.113.208.116:31355 可達，且 docker 內 Ollama 正在運行。")
