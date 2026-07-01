import json
import time
import urllib.error
import urllib.request
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
import os
from typing import Any

# 連線用（與 main_llama / 實驗室 Ollama）— 可覆寫：
#   OLLAMA_BASE_URL=http://host:port
# 本機 Llama 在 ollama list 的**完整標籤**（若省略則自動從 /api/tags 比對）：
#   OLLAMA_AGENT_MODEL=llama3:8b
# 裁判模型（可改 gpt-5 等，需能 JSON 輸出）：
#   EVAL_JUDGE_MODEL=gpt-4o
load_dotenv()
API_KEY = os.environ.get("OPENAI_API_KEY")
OLLAMA_BASE_URL = (os.environ.get("OLLAMA_BASE_URL") or "http://140.113.208.116:31355").rstrip("/")


def _fetch_ollama_tags_json(base: str) -> dict[str, Any] | None:
    """GET /api/tags；失敗回 None。"""
    url = f"{base.rstrip('/')}/api/tags"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError) as e:
        print(f"[Ollama] 無法取得 /api/tags ({url}): {e}")
        return None


def _resolve_llama_model_name(base: str, preferred: str) -> str | None:
    """
    讓本機模型名與 ollama list 一致。preferred 若已存在則直接用；
    否則依序嘗試常見別名，最後退而求其次選第一個名稱含 'llama' 的映像。
    """
    data = _fetch_ollama_tags_json(base)
    if not data:
        return None
    names = [m.get("name", "") for m in (data.get("models") or []) if m.get("name")]
    if not names:
        print("[Ollama] /api/tags 回傳的模型列表為空（請在伺服器執行 ollama pull llama3）。")
        return None
    p = (preferred or "llama3").strip()
    if p in names:
        return p
    candidates = [
        p,
        "llama3:latest",
        "llama3:8b",
        "llama3:8b-instruct-q4_0",
        "llama3.1:8b",
        "llama3.2:latest",
        "llama3.2:3b",
        "llama3",
    ]
    for c in candidates:
        if c in names:
            if c != p:
                print(f"[Ollama] 偏好 '{p}' 未安裝，改用伺服器上存在的標籤: {c}")
            return c
    for n in names:
        if "llama" in n.lower():
            print(f"[Ollama] 未找到常見 llama3 標籤，改用: {n}")
            return n
    print(f"[Ollama] 已安裝模型: {names} — 沒有名稱含 llama 的映像，請 ollama pull 或設定 OLLAMA_AGENT_MODEL。")
    return None


def _make_judge_llm(model: str) -> ChatOpenAI:
    """gpt-5 會先佔用 reasoning tokens，需給足 max_completion_tokens 才會有可见 JSON。"""
    kwargs: dict[str, Any] = {
        "api_key": API_KEY,
        "model": model,
        "temperature": 0.0,
    }
    if model.startswith("gpt-5"):
        kwargs["max_completion_tokens"] = 8192
    return ChatOpenAI(**kwargs)


def _env_list(name: str) -> list[str]:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return []
    return [x.strip() for x in raw.split(",") if x.strip()]


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _run_agent_pipeline(planner: Any, state: Any) -> Any:
    """
    Eval pipeline must mirror api_server.py, otherwise benchmark scores the old
    free-form itinerary generator instead of the timetable/slot-filling path.
    """
    state = planner.generate_initial_plan(state)
    state = planner.execute_plan(state)
    state = planner.find_best_option(state)
    if hasattr(planner, "build_timetable_skeleton") and hasattr(planner, "fill_timetable_slots"):
        state = planner.build_timetable_skeleton(state)
        state = planner.fill_timetable_slots(state)
        if "creative_plan" not in state.final_itinerary:
            state = planner.optimize_itinerary(state)
    else:
        state = planner.optimize_itinerary(state)
    return state

# ==========================================
# 1. 題庫 (Dataset)
# ==========================================
TEST_CASES = [
    {
        "id": "test_01",
        "query": "2026年12月我想去東京，幫我找最便宜的五天四夜行程，我對動漫和美食有興趣。"
    },
    {
        "id": "test_02",
        "query": "下個月一家四口（含兩個小孩）去台北玩三天兩夜，想去動物園，不要搭飛機，請安排一個好一點的行程，我們是自行駕駛從新竹出發。"
    },
    {
        "id": "test_03",
        "query": "2026年10月我想去曼谷，幫我找曼谷6天5夜行程，我對人妖秀和泰國美食有興趣，考山路夜市也是我很想去的地方。"
    },
    {
        "id": "test_04",
        "query": "2026年11月我想去香港，幫我找香港3天2夜行程，我對香港美食和夜景有興趣，中環和維多利亞港也是我很想去的地方，這次我要帶我媽媽一起去，所以行程不要太緊湊體諒老人家。"
    },
    {
        "id": "test_05",
        "query": "今年暑假我想跟朋友去台南來一躺美食與古都之旅，幫我規劃3天兩夜行程，因為我們都是年輕人而且人多，可以的話活動安排有趣一點然後不太需要限制音量的地方。"
    }
]

# ==========================================
# 2. 網頁版對照組 (Baselines)
# 這裡讓你貼上直接問 ChatGPT/Gemini 的純文字結果
# ==========================================
WEB_BASELINES = {
    "test_01": {
        "ChatGPT_Web": """下面幫你規劃一個**「最低預算 + 動漫 + 美食」東京五天四夜自由行（2026年12月）」**，全部用最省錢邏輯設計（偏小資但不痛苦）。

        ---

        # 一、總預算（先講結論）

        👉 目標：**NT$20,000～28,000（不含大量購物）**

        * 機票（廉航）：約 8,000～12,000
        * 住宿（膠囊/青年旅館）：約 4,000～7,000
        * 吃+交通+門票：約 8,000～10,000

        📊 整體五天四夜小資旅行通常落在約 **2萬～3萬台幣** ([UpToGo][1])

        👉 你如果控制得好（不去迪士尼、少買周邊）
        **可以壓到 ~22K 左右**

        ---

        # 二、省錢核心策略（很重要）

        這趟行程便宜的關鍵：

        1. ✈️ **12月避開聖誕+跨年**

        * 建議：12月上旬 or 中旬
        2. 🛏️ **住上野 / 淺草**

        * 比新宿便宜很多
        3. 🍜 **吃平價神店，不吃高級壽司**
        4. 🚇 **地鐵券 + Suica**
        5. 🎮 **主打免費/低門票動漫景點**

        ---

        # 三、五天四夜行程（動漫 + 美食版）

        ## Day 1（抵達 + 淺草）

        * 抵達成田 → 搭電車進市區
        * 淺草寺（免費）
        * 晚餐：拉麵（600～1000日圓）

        👉 重點：第一天不排太多

        ---

        ## Day 2（動漫核心：秋葉原）

        * 秋葉原一整天（重點）

        * Animate
        * Gamers
        * Mandarake（二手神店）
        * 扭蛋 + 模型店

        🍜 美食：

        * 牛丼（松屋/すき家）
        * 或平價燒肉午餐

        👉 這天會花最多錢（周邊）

        ---

        ## Day 3（澀谷 + 新宿）

        * 澀谷十字路口
        * 任天堂商店 / Pokémon Center
        * 新宿逛街

        🍜 美食：

        * 一蘭拉麵 / AFURI 柚子拉麵

        👉 夜景免費看：東京都廳展望台

        ---

        ## Day 4（動漫+文化混合）

        👉 選一：

        ### 選項A（推薦）

        * 池袋（動漫宅天堂）

        * Animate 本店（超大）
        * Sunshine City

        ### 選項B

        * 台場（鋼彈）
        * 或吉卜力美術館（需預約）

        ---

        ## Day 5（回程）

        * 早餐 + 買伴手禮
        * 回機場

        ---

        # 四、住宿推薦（省錢）

        👉 你要壓預算，直接選：

        * 淺草膠囊旅館（最便宜）
        * 上野青年旅館（交通方便）

        💡 一晚約：1000～2000台幣

        ---

        # 五、必吃（便宜但好吃）

        你這趟可以這樣吃：

        * 拉麵（800～1200日圓）
        * 牛丼（400～700日圓）
        * 便利商店（早餐神器）
        * 壽司郎（平價迴轉壽司）

        👉 東京其實吃不貴，真正貴的是住宿 ([SkySonar][2])

        ---

        # 六、如果你想更便宜（進階壓價）

        可以再砍預算：

        * ✈️ 搭紅眼航班（更便宜）
        * 🛏️ 4晚全住膠囊（可壓到 4000內）
        * 🍜 一天一餐超商

        👉 最極限：
        **NT$18,000左右也做得到**

        ---

        # 七、行程定位（幫你總結）

        這個版本的特色：

        * ✔ 動漫濃度高（秋葉原 + 池袋）
        * ✔ 美食有但不奢侈
        * ✔ 行程不累
        * ✔ 預算極低

        ---

        如果你想，我可以幫你再優化成：
        👉「宅到爆版本（全動漫景點）」
        👉 或「加迪士尼但不爆預算版」

        [1]: https://uptogo.com.tw/%E6%97%85%E9%81%8A/%E6%97%A5%E6%9C%AC%E6%97%85%E9%81%8A/%E5%8E%BB%E4%B8%80%E8%B6%9F%E6%9D%B1%E4%BA%AC%E8%A6%81%E8%8A%B1%E5%A4%9A%E5%B0%91%E9%8C%A2%EF%BC%9F/?utm_source=chatgpt.com "去一趟東京要花多少錢？五天四夜自由行花費與省錢祕訣 - UpToGo"
        [2]: https://skysonar.com/en-us/guides/itineraries/tokyo-itinerary-5-day-plan-2026?utm_source=chatgpt.com "Tokyo Itinerary: 5-Day Plan That Works (2026)"
"""
    },
    "test_02": {
        "ChatGPT_Web": """
            我幫你用「**親子友善＋自駕順路＋不累**」的原則，排了一個很實用的三天兩夜台北行程（已包含動物園），適合兩大兩小。
            核心邏輯：**Day1輕鬆進城、Day2重點景點（動物園）、Day3順路回新竹**，這樣最舒服 ([酷派旅遊 Cool Price][1])

            ---

            # 🚗 行程總覽（新竹出發）

            * 移動方式：全程自駕（約1～1.5小時到台北）
            * 節奏：每天 2–3 個點（避免小孩爆炸）
            * 住宿建議：台北市區（信義 / 松山 / 大安）

            ---

            # 🗓 Day 1：新竹 → 台北（輕鬆進城）

            👉 重點：不要排太滿，讓小孩適應

            ### 上午

            * 新竹出發（建議 9:00 左右）
            * 約 10:30 抵達台北

            ### 中午

            * 信義區或東區吃飯（方便停車）

            ### 下午（選一個就好）

            👉 親子推薦：

            * **台北市立兒童新樂園**

            * 小孩最愛，類似小型遊樂園
            * 或
            * **華山1914文化創意產業園區**

            * 有展覽＋草地可放風

            ### 晚上

            * **士林夜市**

            * 小孩吃東西＋遊戲攤位
            * 回飯店休息

            ---

            # 🗓 Day 2：動物園＋貓空（主行程🔥）

            👉 重點：整天給動物園，這天最累但最好玩

            ### 上午

            * **台北市立動物園**

            * 建議 9:00 一開園就到
            * 必看：

                * 熊貓 🐼
                * 企鵝館
                * 兒童動物區（小孩最愛）
            * 園區很大，**至少抓 4–5 小時**（真的會走很多）

            👉 小技巧

            * 推車一定要帶
            * 可以搭園內遊園車（減少走路）

            ### 下午

            * 直接接：

            * **貓空纜車**
            * 上山喝茶、看風景（小孩會覺得像冒險）

            ### 晚上

            * 回市區
            * 吃：

            * 東區 / 信義美食（比較乾淨舒適）
            * 早點休息（這天會爆累）

            👉 這條動線是經典親子路線 ([LINE GO][2])

            ---

            # 🗓 Day 3：輕鬆＋順路回新竹

            👉 重點：不要趕，玩半天就好

            ### 方案 A（推薦）

            * **國立故宮博物院**

            * 小孩看恐龍/文物（其實家長比較愛😂）

            👉 搭配：

            * **大直美麗華**

            * 摩天輪＋吃飯

            ---

            ### 方案 B（更輕鬆）

            * **松山文創園區**

            * 草地＋簡單展覽
            * 或附近百貨（吹冷氣）

            ---

            ### 下午

            * 約 14:00–15:00 回程新竹

            ---

            # 🏨 住宿建議（自駕重點）

            選「好停車」比地點更重要：

            ### 推薦區域

            * 信義區（最方便）
            * 松山（靠高速公路）
            * 大安（吃的多）

            👉 親子飯店挑選重點：

            * 有停車場
            * 房間空間大
            * 有浴缸（小孩很加分）

            ---

            # 💡 行程優化建議（很重要）

            這些是帶小孩差很多的地方：

            ### 1️⃣ 景點數量控制

            * 每天最多 2–3 個
            👉 帶小孩時間會慢 30% ([酷派旅遊 Cool Price][1])

            ### 2️⃣ 動物園安排在第2天

            * 體力最好
            * 不然會崩潰

            ### 3️⃣ 避開塞車時間

            * 新竹 → 台北

            * 9點前或10點後出發
            * 回程

            * 15:00 前走

            ---

            # 🎯 如果你想再升級行程

            我可以幫你客製更強版本，例如：

            * 加「溫泉飯店（北投）」
            * 加「九份一日遊」
            * 或「完全小孩導向（幾乎不逛大人景點）」
            只要跟我說👇
            👉 小孩年齡 + 預算 + 想不想住好一點

            我可以幫你把這趟直接優化成「幾乎不踩雷版本」。

            [1]: https://www.coolprice.com.tw/guides/taiwan-family-3-day-2-night-itinerary?utm_source=chatgpt.com "2026 台灣親子三天兩夜行程推薦｜北中南東 4 條經典路線 — 酷派旅遊 Blog"
            [2]: https://www.linego.me/news/416?utm_source=chatgpt.com "〖台北租車推薦〗2025台北租車費用、車款及行程安排全攻略！"
"""
    },
    "test_03": {
        "ChatGPT_Web": """
                很好，你的需求其實很清楚（**人妖秀＋泰國美食＋考山路夜生活**），我幫你設計一個「第一次去曼谷也很順」的 **6天5夜完整行程**，節奏不會太累，同時把重點都塞進去。

        ---

        # 🇹🇭 曼谷 6天5夜行程（偏美食＋夜生活版）

        ## 🗓 Day 1：抵達＋暖身＋考山路初體驗

        * 抵達 曼谷，入住飯店（建議住市中心或河畔）
        * 下午：按摩（泰式按摩超便宜）
        * 晚上：前往 考山路
        👉 曼谷最有名的背包客夜生活區

        🍜 必吃：

        * Pad Thai（炒河粉）
        * 芒果糯米飯
        * 香蕉煎餅
        👉 這裡食物便宜又多樣，幾乎是觀光客第一站 ([曼谷旅遊指南][1])

        🍺 晚上：

        * 路邊酒吧 + bucket 調酒（經典體驗）

        ---

        ## 🗓 Day 2：曼谷經典景點＋夜市吃爆

        * 上午：

        * 大皇宮
        * 臥佛寺
        * 鄭王廟

        * 下午：回飯店休息（避免中暑）

        * 晚上：夜市（推薦）

        * JODD FAIRS 夜市

        🍜 必吃：

        * 火山排骨
        * 海鮮燒烤
        * 泰奶

        👉 曼谷夜市通常傍晚開始營業，晚上最熱鬧 ([KhaosanRoad.com][2])

        ---

        ## 🗓 Day 3：美食重點日（在地＋米其林＋唐人街）

        這天專門給你「吃」

        * 上午：

        * 洽圖洽週末市集（如果是假日）

        * 下午：

        * 按摩 or 咖啡廳放鬆

        * 晚上：
        👉 前往 耀華力路

        🍜 必吃清單：

        * 粿條（船麵）
        * 烤鴨
        * 泰式炒河粉
        * 冬蔭功

        👉 曼谷街頭美食遍布市場與夜晚街道，非常多樣 ([KhaosanRoad.com][2])

        ---

        ## 🗓 Day 4：人妖秀＋河畔夜景（重點日✨）

        👉 這天安排你的重點「人妖秀」

        ### 晚上：

        推薦兩個（選一）：

        * Calypso Cabaret
        * Golden Dome Cabaret

        👉 特色：

        * 表演精緻（歌舞＋變裝）
        * 可拍照（需小費）

        ---

        ### 行程安排：

        * 下午：逛 ICONSIAM
        * 晚上：看秀＋河邊夜景

        🍜 ICONSIAM內也有「室內水上市場美食區」

        ---

        ## 🗓 Day 5：近郊一日遊（選一）

        ### A. 歷史派（推薦）

        * 大城府
        👉 世界文化遺產＋泰國古都

        ### B. 體驗派

        * 美功鐵道市場 + 水上市場

        ---

        ## 🗓 Day 6：最後購物＋回程

        * 上午：Siam 商圈

        * Siam Paragon
        * 吃最後一餐泰國菜
        * 回程 ✈️

        ---

        # 🍜 曼谷必吃整理（幫你重點整理）

        👉 你這趟一定會吃到：

        * Pad Thai（炒河粉）
        * Som Tum（青木瓜沙拉）
        * Mango Sticky Rice（芒果糯米）
        * 烤肉串（Satay）
        * 冬蔭功

        👉 曼谷街頭美食價格便宜又多樣，是旅遊核心體驗之一 ([曼谷旅遊指南][1])

        ---

        # 🎯 行程重點（幫你抓精華）

        這個版本特別符合你：

        ✔ 有安排人妖秀（Day 4）
        ✔ 有兩次夜市（Day 1＋Day 2）
        ✔ 有考山路夜生活
        ✔ 有完整美食路線（Khao San + 夜市 + 唐人街）
        ✔ 不會太累（有休息時間）

        ---

        # 👍 小建議（很重要）

        * 10月是曼谷**雨季尾聲** → 記得帶雨傘
        * Grab 很方便（比計程車安全）
        * 小費文化存在（按摩、表演）

        ---

        如果你願意，我可以幫你進一步優化：
        👉「飯店推薦（CP值/交通最方便）」
        👉「人妖秀哪個比較好看（真實差異）」
        👉「吃貨進階版（米其林＋隱藏店）」

        [1]: https://www.bangkok-travel-guide.com/guide/khao-san-road-guide/?utm_source=chatgpt.com "Khao San Road Bangkok: Complete Guide for First-Time Visitors (2026 Update) | Bangkok Travel"
        [2]: https://www.khaosanroad.com/articles/bangkok-street-food-guide-khao-san-road-and-beyond-2026-03-25?utm_source=chatgpt.com "Khao San Road Street Food Guide — Bangkok Eats"

        """
    },
    "test_04": {
        "ChatGPT_Web": """
                我幫你規劃一個**「輕鬆版香港3天2夜」行程**，重點放在你想要的：✔美食 ✔夜景 ✔中環 ✔維多利亞港，而且**步調放慢、適合帶媽媽**（避免一天走爆2萬步那種行程）。

        ---

        # 🇭🇰 香港3天2夜（輕鬆版行程）

        ## 🟡 Day 1：中環＋維多利亞港夜景（重點日）

        👉 這天安排你最想去的，中間留休息時間

        ### ☀️ 上午：抵達 → 飯店休息

        * 建議住：尖沙咀 / 中環（交通方便）
        * 抵達後先**放行李＋午餐＋休息1～2小時**

        ---

        ### 🌿 下午：中環輕鬆散步（不趕）

        📍重點：

        * 中環海濱長廊（平坦好走）
        * 半山手扶梯（不用爬坡）
        * PMQ 元創方（文青＋咖啡休息）

        👉 這條路線是「一路慢慢逛＋可隨時坐下」的設計 ([溫馨旅行社][1])

        🍜 推薦美食（中環）：

        * 港式燒臘
        * 絲襪奶茶＋菠蘿油
        * 蛋撻（很有名）

        ---

        ### 🌆 傍晚：過海到尖沙咀（超推薦）

        👉 搭「天星小輪」

        * 便宜又舒服
        * 還能看海景（長輩也很適合） ([子安の生活旅圖][2])

        ---

        ### 🌃 晚上：維多利亞港夜景

        📍必做：

        * 星光大道散步
        * 晚上8點「幻彩詠香江」燈光秀 ([子安の生活旅圖][2])

        🍽️ 晚餐建議：

        * 海景餐廳（輕鬆）
        或
        * 廟街大排檔（在地感強）

        👉 這天是整趟最重要的一天 ✔

        ---

        ## 🟡 Day 2：輕鬆美食＋市區（不操）

        👉 這天主打「吃＋慢慢逛」

        ### ☀️ 上午：港式早餐

        必吃：

        * 港式飲茶（點心）
        * 奶茶＋蛋塔

        👉 香港本來就是美食天堂，像：

        * 蘿蔔糕
        * 燒賣
        * 菠蘿包
        都是經典 ([Eater][3])

        ---

        ### 🛍️ 中午～下午：兩個區擇一（不要貪多）

        #### ✔ 選項A（推薦）：尖沙咀悠閒版

        * 海港城（室內逛街＋休息）
        * K11（文青＋藝術）
        👉 有冷氣＋座位 → 長輩友善

        #### ✔ 選項B：旺角（比較熱鬧）

        * 女人街
        * 金魚街
        👉 比較擠，不建議久待 ([Trip.com][4])

        ---

        ### ☕ 下午：安排咖啡/甜點休息

        👉 很重要（避免太累）

        ---

        ### 🌃 晚上：SOHO / 蘭桂坊（輕鬆版）

        * 不一定要喝酒
        * 主要是看看夜生活氛圍

        👉 中環這區晚上很有國際感 ([Quinnie's Odyssey][5])

        🍽️ 晚餐建議：

        * 餐酒館（舒服坐著）
        * 或回飯店附近吃

        ---

        ## 🟡 Day 3：收尾＋輕景點

        👉 這天不要排太滿

        ### ☀️ 上午：輕鬆景點

        推薦擇一：

        ✔ 西九文化區（海邊＋很悠閒）
        ✔ 上環老街（文青＋咖啡）

        ---

        ### 🍜 午餐：最後美食補完

        * 雲吞麵
        * 粥
        * 點心

        ---

        ### ✈️ 下午：回程

        ---

        # 💡 行程設計重點（很重要）

        這份是幫你「刻意優化」過的：

        ### ✅ 1. 減少移動

        * 主要集中：中環＋尖沙咀
        👉 避免一直搭車

        ### ✅ 2. 每天都有休息點

        * 咖啡廳 / 商場 / 海邊
        👉 對長輩很重要

        ### ✅ 3. 把夜景放第一天

        👉 以防天氣或體力影響

        ---

        # 🍜 必吃清單（幫你整理）

        去香港建議至少吃到：

        * 港式飲茶（點心）
        * 燒臘
        * 菠蘿油＋奶茶
        * 蛋撻
        * 雲吞麵
        * 街頭小吃（咖哩魚蛋）

        ---

        # 🧠 小建議（很實用）

        * 一定買八達通（交通＋付款）
        * 穿好走的鞋（但行程已幫你壓低）
        * 11月天氣很好（微涼最舒服）

        ---

        如果你願意，我可以幫你再升級👇
        👉 幫你「直接排餐廳清單（米其林＋在地）」
        👉 或「幫你選適合帶媽媽住的飯店（高CP＋交通方便）」

        [1]: https://www.no1tour.com.tw/travel-assistant/hongkong-3d2n-travel-guide?utm_source=chatgpt.com "香港三天兩夜自由行攻略｜3D2N （3天2夜）行程配置＋精選住宿方案整理｜溫馨旅行社"
        [2]: https://irtrips.tw/blogs/4706?utm_source=chatgpt.com "香港三天兩夜行程規劃：必遊景點與實用貼士全攻略"
        [3]: https://www.eater.com/travel-guides/947211/hong-kong-restaurants-food-guide-itinerary?utm_source=chatgpt.com "Three Perfect Days of Dim Sum, Hikes, and Bar Hopping in Hong Kong"
        [4]: https://tw.trip.com/blog/%E9%A6%99%E6%B8%AF%E6%99%AF%E9%BB%9E?utm_source=chatgpt.com "〖香港景點好去處〗2026 香港三天兩夜行程景點推薦！附香港交通、住宿總整理"
        [5]: https://quinniesodyssey.com/hk-3-days/?utm_source=chatgpt.com "香港三天兩夜：快閃自由行行程懶人包，景點/美食/交通介紹 – Quinnie's Odyssey"

        """
    },
    "test_05": {
        "ChatGPT_Web": """
                        台南這種地方如果只走「古蹟＋吃小吃」其實有點浪費，尤其你們是年輕人又人多，可以直接把它玩成「白天吃爆＋晚上放飛」的版本。我幫你排一個 **3天2夜：美食 × 古都 × 夜生活 × 有趣體驗** 的行程，節奏會偏熱鬧、不拘束。

                ---

                # 🗺️ 台南 3 天 2 夜行程（年輕人放鬆版）

                ## 📍 Day 1：老城區掃蕩＋夜市開局（超經典但不無聊）

                ### ☀️ 白天：台南市區美食＋散步

                * 🥢 早餐：阿堂鹹粥
                👉 台南超代表性，但要早起排隊（不然會賣完）

                * 🥤 飲料：雙全紅茶
                👉 很在地的古早味紅茶

                * 🏛️ 古蹟散步：

                * 赤崁樓
                * 神農街
                    👉 神農街晚上氣氛更好，可以留到晚上再來

                ---

                ### 🍜 午餐（吃爆模式）

                * 富盛號碗粿
                * 葉家小卷米粉

                👉 建議多人分食，一路吃

                ---

                ### 🌇 下午：文青＋拍照＋輕鬆行程

                * 藍晒圖文創園區
                👉 拍照＋逛文創

                ---

                ### 🌙 晚上：夜市直接開嗨

                * 大東夜市 或 花園夜市
                👉 看日期選（台南夜市輪流開）

                ✔ 適合你們原因：

                * 可以邊吃邊走邊吵（完全沒人管）
                * 很多遊戲攤＋酒精飲料

                ---

                # 🏝️ Day 2：安平＋海邊＋夜生活（重點：放開玩）

                ### ☀️ 上午：安平區探險

                * 安平古堡
                * 安平老街

                必吃：

                * 周氏蝦捲
                * 文章牛肉湯

                ---

                ### 🌊 下午：海邊 chill ＋耍廢

                * 漁光島

                👉 這裡是關鍵：

                * 可以放音樂
                * 可以聊天耍廢
                * 很適合一群人拍照／玩水／喝點小酒

                ---

                ### 🌆 傍晚：夕陽＋咖啡

                * 四草綠色隧道（或改咖啡廳）

                ---

                ### 🌙 晚上：重頭戲（夜生活）

                選一個：

                #### 🎤 1. KTV（最適合人多）

                * 好樂迪KTV 台南店
                👉 可大吵大鬧、喝酒、玩整晚

                #### 🍺 2. 酒吧（比較 chill）

                * TCRC
                👉 台南超有名調酒 bar

                #### 🔥 3. 夜衝＋再吃一輪

                👉 台南晚上很多店開到很晚，直接續攤

                ---

                # 🏖️ Day 3：輕鬆收尾（但還是吃）

                ### ☀️ 早午餐

                * 勝利早點
                或
                * 毛丼（比較高級）

                ---

                ### 🧊 甜點收尾

                * 蜷尾家
                👉 台南必吃冰淇淋

                ---

                ### 🛍️ 回程前

                * 再去一次：

                * 神農街（白天版）
                * 或買伴手禮

                ---

                # 🎯 行程特色（為什麼這樣排）

                這份行程刻意幫你做到：

                ✔ 吃很多（台南核心）
                ✔ 有古都感（但不無聊）
                ✔ 有可以大聲玩的地方（夜市 / KTV / 海邊）
                ✔ 有 chill 時間（海邊＋咖啡）
                ✔ 有夜生活（不是只有觀光）

                ---

                # ⚠️ 小提醒（很重要）

                * 台南很熱（真的很熱）👉 一定排飲料＆休息
                * 夜市要查日期（不是每天同一個）
                * 建議租機車或汽車（人多更方便）
                * 牛肉湯建議早上吃（最強）

                ---

                如果你想，我可以幫你再優化一版更「進階玩法」：
                👉 比如加：包棟民宿、烤肉、桌遊、甚至小型 party 行程（會更瘋一點）

                """
    }
}

# ==========================================
# 3. 裁判函數
# ==========================================
def evaluate_itinerary_with_judge(user_query: str, generated_itinerary: dict | str, judge_model: str = "gpt-4o") -> dict:
    print(f"\n👨‍⚖️ 裁判 ({judge_model}) 正在評分中...")
    judge_llm = _make_judge_llm(judge_model)

    judge_prompt = ChatPromptTemplate.from_messages([
        (
            "system",
            """你是公正、細心的「旅遊規劃系統」評審。評估對象可能是：
(1) 結合查價／工具／API 的結構化輸出（例如 JSON，含 flight、hotel、creative_plan）
(2) 使用者貼上的純文字攻略
(3) 僅錯誤訊息或近乎無內容

請給 1～100 分，並維持可比性：**不要因排版像部落客長文就自動高分；也不要因為是機器可讀 JSON 就自動低分。**

【維度與建議權重】
1. 需求對齊（約 35%）：天數、目的地、族群／限制（例如親子、長輩步調、明確寫「不要搭飛機／國內自駕」等）是否被落實。
2. 行程可執行性與動線（約 25%）：每日安排是否合理、會不會過滿或過空；若為 JSON，請依 itinerary／activities 判斷，不要求文章式段落。
3. 可查證與透明（約 25%）：
   - 若輸出包含來自查詢／API 欄位的航班、飯店、總價 breakdown，應視為**可追溯的真實資料優勢**，給予正面評價。
   - 若為純文字攻略中的概括預算區間、無來源的「大概機票價」，可接受為參考，但不應因此拿到比「有結構化查價結果」更高的透明性分數。
   - 若捏造特定航班號／訂位狀態或假裝已訂票而無來源，須明確扣分。
4. 內容具體度（約 15%）：景點、區域、餐廳或活動是否具體；充斥「知名餐廳」「適當休息」等空洞敘述則扣分。

【特別規則】
- 若產出主要是錯誤物件（例如僅含 error、找不到組合等），代表規劃管線失敗：總分應偏低，且在 reasoning 註明是「未取得有效行程」，而非單純「文字寫得差」。
- 對照組純文字若寫得詳盡，可在「具體度／動線」得分，但若缺少任何可查證的訂位／價格線索，「可查證與透明」不應給滿分。

請務必輸出純 JSON（不要用 Markdown 程式碼區塊包圍）：
{{ "score": <int>, "reasoning": "<優點與缺點簡述>" }}
""",
        ),
        ("human", "使用者需求：{query}\n\n產出的行程：\n{itinerary}"),
    ])
    
    chain = judge_prompt | judge_llm | StrOutputParser()
    
    # 處理 agent 的 JSON 或是 web 版的純文字
    if isinstance(generated_itinerary, dict):
        itinerary_str = json.dumps(generated_itinerary, ensure_ascii=False, indent=2)
    else:
        itinerary_str = str(generated_itinerary)
        
    try:
        response = chain.invoke({
            "query": user_query,
            "itinerary": itinerary_str
        })
        return json.loads(response.strip("```json\n").strip("```"))
    except Exception as e:
        print(f"評分失敗：{e}")
        return {"score": 0, "reasoning": "裁判解析失敗"}

# ==========================================
# 4. 主測試迴圈
# ==========================================
def run_benchmarks():
    # 選手：Llama 模型名必須與實驗室 ollama list 完全一致；下方會自動向 /api/tags 解析
    _pref = (os.environ.get("OLLAMA_AGENT_MODEL") or "llama3").strip()
    _llama = _resolve_llama_model_name(OLLAMA_BASE_URL, _pref)
    agent_models_to_test = _env_list("EVAL_AGENT_MODELS") or ["gpt-4o-mini", "gpt-4o", "gpt-5"]
    if _llama:
        agent_models_to_test = _env_list("EVAL_AGENT_MODELS") or ["gpt-4o-mini", _llama, "gpt-4o"]
    else:
        print("[提示] 已跳過本地 Llama（連線失敗或伺服器未安裝 Llama 映像）；仍可跑 OpenAI 選手。")

    JUDGE_MODEL = (os.environ.get("EVAL_JUDGE_MODEL") or "gpt-4o").strip()
    selected_test_ids = set(_env_list("EVAL_TEST_IDS"))
    skip_web_baselines = _env_bool("EVAL_SKIP_WEB_BASELINES", False)
    output_path = (os.environ.get("EVAL_OUTPUT") or "benchmark_results.json").strip()
    print(f"設定：OLLAMA_BASE_URL={OLLAMA_BASE_URL}  |  OLLAMA_AGENT_MODEL 偏好={_pref}  |  EVAL_JUDGE_MODEL={JUDGE_MODEL}")
    if selected_test_ids:
        print(f"僅測試: {sorted(selected_test_ids)}")
    print(f"Agent 選手: {agent_models_to_test} | skip_web_baselines={skip_web_baselines} | output={output_path}")
    if _llama:
        print(f"本地 Llama 實際使用: {_llama}")
    results_report = []

    for test_case in TEST_CASES:
        tid = test_case["id"]
        if selected_test_ids and tid not in selected_test_ids:
            continue
        q = test_case["query"]
        print(f"\n{'='*50}\n開始測試：{tid}\n問題：{q}\n{'='*50}")
        
        # --- 階段 A: 測試你自己的 Agent 系統 ---
        for model_name in agent_models_to_test:
            print(f"\n🤖 當前 Agent 選手: {model_name} ...")
            start_time = time.time()
            try:
                # 動態切換使用的 Agent 檔案
                if "llama" in model_name.lower():
                    from main_llama import PlannerAgent as LocalAgent
                    from state.model import PlanningState
                    planner = LocalAgent(local_ollama_url=OLLAMA_BASE_URL, model_name=model_name)
                else:
                    from main import PlannerAgent as OpenAIAgent
                    from state.model import PlanningState
                    planner = OpenAIAgent(api_key=API_KEY, model_name=model_name)
                
                state = PlanningState(user_query=q)
                
                # 執行流程：與 api_server.py 對齊，優先使用 timetable/slot_filling
                state = _run_agent_pipeline(planner, state)
                
                final_plan = state.final_itinerary
                exec_time = time.time() - start_time
                
                eval_result = evaluate_itinerary_with_judge(q, final_plan, JUDGE_MODEL)
                
                results_report.append({
                    "test_id": tid,
                    "model_used": f"Agent_{model_name}",
                    "execution_time_seconds": round(exec_time, 2),
                    "judge_score": eval_result.get("score"),
                    "judge_reasoning": eval_result.get("reasoning"),
                    "total_cost_found": final_plan.get("total_cost", 0),
                    "generated_itinerary": final_plan
                })
                print(f"✅ {model_name} 得分: {eval_result.get('score')} | 耗時: {exec_time:.1f}秒")
            except Exception as e:
                print(f"❌ {model_name} 崩潰: {e}")
                results_report.append({"test_id": tid, "model_used": f"Agent_{model_name}", "error": str(e)})

        # --- 階段 B: 測試網頁版原生回答 (Baselines) ---
        baselines = WEB_BASELINES.get(tid, {})
        for web_model, web_text in baselines.items():
            if skip_web_baselines or not web_text.strip():
                continue # 如果你沒貼上文字或明確跳過就略過
                
            print(f"\n🌐 當前網頁版對照組: {web_model} ...")
            try:
                # 直接拿貼上的文字去給裁判評分
                eval_result = evaluate_itinerary_with_judge(q, web_text, JUDGE_MODEL)
                
                results_report.append({
                    "test_id": tid,
                    "model_used": web_model,
                    "execution_time_seconds": 0, # 手動貼上的算 0 秒
                    "judge_score": eval_result.get("score"),
                    "judge_reasoning": eval_result.get("reasoning"),
                    "total_cost_found": 0, # 原生模型不會有精確的 total_cost
                    "generated_itinerary": web_text # 紀錄原汁原味的回答
                })
                print(f"✅ {web_model} 得分: {eval_result.get('score')}")
            except Exception as e:
                print(f"❌ {web_model} 評分失敗: {e}")

    # ==========================================
    # 輸出成績單
    # ==========================================
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results_report, f, ensure_ascii=False, indent=2)
    print(f"\n📁 包含 Agent 與網頁版對照組的成績已儲存至 {output_path}")

if __name__ == "__main__":
    run_benchmarks()
