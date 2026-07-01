import torch
import bitsandbytes as bnb

print(f"PyTorch version: {torch.__version__}")
print(f"CUDA available: {torch.cuda.is_available()}")
if torch.cuda.is_available():
    print(f"GPU: {torch.cuda.get_device_name(0)}")

# 檢查 bitsandbytes 是否能抓到 CUDA
try:
    # 建立一個簡單的 CUDA tensor 測試量化庫
    p = torch.nn.Parameter(torch.empty(10, 10).cuda())
    print("BitsAndBytes 載入成功！")
except Exception as e:
    print(f"BitsAndBytes 可能有問題: {e}")

print("test")

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

# 1. 載入模型 (我們先用 TinyLlama 測試，不用帳號就能下載)
model_id = "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
print(f"正在下載並載入模型: {model_id} ...")

tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModelForCausalLM.from_pretrained(
    model_id,
    device_map="auto",          # 自動分配到 4090
    load_in_4bit=True,          # 開啟省記憶體模式 (就是剛剛測試成功的 bitsandbytes)
    output_hidden_states=True,  # <--- 關鍵！告訴模型我要看「內部每一層」
    output_attentions=False
)

# 2. 準備輸入
input_text = "美國的首都是"
inputs = tokenizer(input_text, return_tensors="pt").to("cuda")

# 3. 讓模型跑一次 (Forward Pass)
with torch.no_grad():
    outputs = model(**inputs)

# 4. 觀察每一層的數值 (Hidden States)
# outputs.hidden_states 包含了每一層的輸出向量
all_layers = outputs.hidden_states
print(f"\n模型總共有 {len(all_layers)} 層 (包含 Embedding 層)")

# 我們來看看最後一個字 (is) 在第 10 層的數值分佈長怎樣
layer_idx = 10 
last_token_idx = -1 
vector = all_layers[layer_idx][0, last_token_idx, :]

print(f"\n--- 第 {layer_idx} 層的數值統計 ---")
print(f"平均值 (Mean): {vector.mean().item():.4f}")
print(f"標準差 (Std):  {vector.std().item():.4f}")
print(f"前10個數值: {vector[:10].tolist()}")

# 5. 看看模型最終預測什麼 (機率分佈)
logits = outputs.logits[:, -1, :] 
probs = torch.softmax(logits, dim=-1) # 轉成 0~1 的機率
top_k = 5
top_probs, top_indices = torch.topk(probs, top_k)

print(f"\n--- 模型預測下一個字的機率 (Top {top_k}) ---")
for prob, idx in zip(top_probs[0], top_indices[0]):
    token = tokenizer.decode([idx])
    print(f"字詞: '{token}' \t 機率: {prob.item():.4f}")