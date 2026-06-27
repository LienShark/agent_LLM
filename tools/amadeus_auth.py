"""
Amadeus for Developers 免費測試環境 OAuth2（需註冊取得 client_id / client_secret）
https://developers.amadeus.com/
"""
import os
import time
import threading
import requests

_TOKEN = None
_TOKEN_EXPIRES_AT = 0.0
_LOCK = threading.Lock()


def get_amadeus_token() -> str:
    global _TOKEN, _TOKEN_EXPIRES_AT
    client_id = os.getenv("AMADEUS_CLIENT_ID")
    client_secret = os.getenv("AMADEUS_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise ValueError("請設定 AMADEUS_CLIENT_ID 與 AMADEUS_CLIENT_SECRET（Amadeus 開發者後台免費申請）")

    with _LOCK:
        now = time.time()
        if _TOKEN and now < _TOKEN_EXPIRES_AT - 60:
            return _TOKEN

        resp = requests.post(
            "https://test.api.amadeus.com/v1/security/oauth2/token",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        _TOKEN = data["access_token"]
        _TOKEN_EXPIRES_AT = now + int(data.get("expires_in", 1700))
        return _TOKEN
