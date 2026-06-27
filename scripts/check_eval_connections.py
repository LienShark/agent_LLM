#!/usr/bin/env python3
"""
檢查 eval / benchmark 相關連線（可在你已連 VPN 的本機執行）。

  python scripts/check_eval_connections.py
  OLLAMA_BASE_URL=http://host:port python scripts/check_eval_connections.py
  python scripts/check_eval_connections.py --openai
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

from dotenv import load_dotenv

load_dotenv()

DEFAULT_OLLAMA = "http://140.113.208.116:31355"


def fetch_ollama_tags(base: str) -> dict[str, Any]:
    base = base.rstrip("/")
    url = f"{base}/api/tags"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def check_openai_gpt5() -> int:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        print("OPENAI_API_KEY 未設定")
        return 1
    try:
        from openai import OpenAI
    except ImportError:
        print("請安裝: pip install openai")
        return 1
    client = OpenAI(api_key=key)
    r = client.chat.completions.create(
        model="gpt-5",
        messages=[{"role": "user", "content": "只回一個字：好"}],
        max_completion_tokens=2000,
    )
    text = (r.choices[0].message.content or "").strip()
    u = getattr(r, "usage", None)
    print("OpenAI gpt-5: OK")
    print("  回覆預覽:", repr(text[:120]))
    if u:
        print("  usage:", u)
    if not text:
        print("  警告: 內容為空，可嘗試提高 max_completion_tokens（gpt-5 會先耗用 reasoning tokens）")
        return 2
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="檢查 Ollama / OpenAI 連線")
    p.add_argument(
        "--ollama-url",
        default=os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA).rstrip("/"),
        help=f"Ollama base（預設 {DEFAULT_OLLAMA} 或環境變數 OLLAMA_BASE_URL）",
    )
    p.add_argument("--openai", action="store_true", help="額外測試 OpenAI gpt-5 與金鑰")
    p.add_argument(
        "--skip-ollama",
        action="store_true",
        help="略過 Ollama（僅測 OpenAI 時使用）",
    )
    args = p.parse_args()

    ret = 0
    if not args.skip_ollama:
        print("Ollama base:", args.ollama_url)
        try:
            data = fetch_ollama_tags(args.ollama_url)
        except urllib.error.URLError as e:
            print("Ollama: 連線失敗 —", e)
            print("  若你本機已開 VPN，請在「你的電腦」上執行此腳本；遠端沙箱常無法走你的 VPN。")
            ret = 1
        except Exception as e:
            print("Ollama: 錯誤 —", e)
            ret = 1
        else:
            models = data.get("models") or []
            print("Ollama: OK，已安裝模型數:", len(models))
            for m in models[:30]:
                name = m.get("name", "?")
                size = m.get("size", 0)
                print(f"  - {name}  ({size} bytes)")
            if len(models) > 30:
                print(f"  ... 其餘 {len(models) - 30} 個略")

    if args.openai:
        oa = check_openai_gpt5()
        if oa != 0:
            ret = max(ret, oa)
    return ret


if __name__ == "__main__":
    sys.exit(main())
