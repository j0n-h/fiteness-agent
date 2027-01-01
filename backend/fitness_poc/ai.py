"""連到外部 AI。目前只有 Google Gemini。

總開關預設關閉，每次送出與重試前都會再檢查一次。金鑰只放在請求標頭，不會出現在網址、紀錄與錯誤訊息。
這裡的方法都在同一個事件迴圈執行，關閉開關時才能立刻中止進行中的請求。
"""

from __future__ import annotations

import asyncio
import os
import re

import httpx

from .store import Store
from .vault import Vault

ENDPOINT = "https://generativelanguage.googleapis.com"
REVISION = "2026-05-20"          # Interactions API 的版本
DEFAULTS = {"enabled": False, "model": "gemini-helium"}
TIMEOUT_S = 180                  # 實測 Google 忙碌時，一份報告要等 80 秒左右
RETRIES = 2
BACKOFF_S = 1
MAX_OUTPUT_TOKENS = 16384        # 含模型思考的用量，太小會寫到一半
KEY_NAME = "gemini"
KEY_FORMAT = re.compile(r"[\x21-\x7e]{20,500}")
# 名稱含這些字的模型用途不同（語音、圖片、機器人等），不能寫報告
OTHER_USES = re.compile(r"tts|image|banana|transcribe|robotics|computer-use|omni|live|audio|embedding|customtools")


class AiError(Exception):
    """status 給程式判斷，message 直接顯示給使用者。retry 代表稍後重送可能會成功。"""

    def __init__(self, status: str, message: str, retry: bool = False):
        super().__init__(message)
        self.status, self.message, self.retry = status, message, retry


class Gemini:
    def __init__(self, store: Store, vault: Vault):
        self._store, self._vault = store, vault
        self._running: set[asyncio.Task] = set()

    # ---- 設定 ----

    def state(self) -> dict:
        source, key = self._find_key()
        return {**self._settings(), "key": {"source": source, "hint": key and key[-4:]} if source else None}

    def configure(self, **changes) -> None:
        settings = self._settings() | changes
        self._store.save_setting("ai", settings)
        if not settings["enabled"]:
            for task in self._running:
                task.cancel()

    def save_key(self, key: str) -> None:
        key = key.strip()
        if not KEY_FORMAT.fullmatch(key):
            raise ValueError("金鑰格式不對。請從 Google AI Studio 重新複製，中間不能有空白或中文")
        self._store.save_secret(KEY_NAME, self._vault.lock(key))

    def forget_key(self) -> None:
        self._store.delete_secret(KEY_NAME)

    def _settings(self) -> dict:
        return DEFAULTS | self._store.setting("ai")

    def _find_key(self) -> tuple[str | None, str | None]:
        """在網頁存的優先，沒有才用 .env 裡的。"""
        if token := self._store.secret(KEY_NAME):
            key = self._vault.unlock(token)
            return ("saved" if key else "unreadable"), key
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        return ("env", key) if KEY_FORMAT.fullmatch(key) else (None, None)

    def _require_key(self) -> str:
        if not self._settings()["enabled"]:
            raise AiError("off", "外部 AI 已關閉，沒有送出任何內容")
        source, key = self._find_key()
        if not key:
            raise AiError("no_key", "存下的金鑰解不開，請重新輸入" if source else "還沒有設定金鑰")
        return key

    # ---- 請求 ----

    async def models(self) -> list[dict]:
        """只讀取模型清單，不送出任何量測內容。"""
        data = await self._call("GET", "/v1beta/models?pageSize=1000")
        try:
            names = [(m["name"].removeprefix("models/"), m.get("displayName")) for m in data["models"]
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
        except (KeyError, TypeError, AttributeError):
            raise AiError("other", "Google 回覆的模型清單格式不符") from None
        return [{"id": name, "name": shown or name} for name, shown in names
                if name.startswith("gemini-") and not OTHER_USES.search(name)]

    async def write(self, text: str, schema: dict) -> dict:
        data = await self._call("POST", "/v1beta/interactions", {
            "model": self._settings()["model"],
            "input": text,
            "store": False,   # 不指定的話，Google 會保存內容 1 到 55 天
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
            # 深度思考會更久、用量更多。實測 low 寫的內容就能通過核對
            "generation_config": {"max_output_tokens": MAX_OUTPUT_TOKENS, "thinking_level": "low"},
        })
        try:
            status = data["status"]
            written = "".join(part["text"] for step in data["steps"] if step["type"] == "model_output"
                              for part in step["content"] if part["type"] == "text")
        except (KeyError, TypeError):
            raise AiError("other", "AI 回覆的格式不符，請再試一次") from None
        if status == "incomplete":
            raise AiError("other", "AI 沒有寫完就停了，請再試一次或換一個模型")
        if status != "completed":
            raise AiError("other", f"AI 沒有完成這次回覆（{status}），請再試一次")
        return {"text": written, "model": data.get("model") or self._settings()["model"], "usage": {
            key: data.get("usage", {}).get(f"total_{key}_tokens") for key in ("input", "output", "thought")}}

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        task = asyncio.create_task(self._send(method, path, body))
        self._running.add(task)
        try:
            return await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():   # 是整個服務要關閉，不是使用者關掉開關
                raise
            raise AiError("off", "外部 AI 已關閉，這次請求已中止。已經送出的內容無法收回，Google 仍可能計費") from None
        finally:
            self._running.discard(task)

    async def _send(self, method: str, path: str, body: dict | None) -> dict:
        endpoint = os.environ.get("GEMINI_API_ENDPOINT", "").strip().rstrip("/") or ENDPOINT
        async with httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_S, connect=min(TIMEOUT_S, 10))) as client:
            for attempt in range(RETRIES + 1):
                key = self._require_key()
                try:
                    response = await client.request(method, endpoint + path, json=body,
                                                    headers={"x-goog-api-key": key, "Api-Revision": REVISION})
                    if response.is_success:
                        return response.json()
                    error = _explain(response, key)
                except ValueError:
                    raise AiError("other", "AI 回覆的格式不符，請再試一次") from None
                except httpx.TimeoutException:
                    # 對方可能已經在處理，重送會重複計費
                    raise AiError("timeout", f"等了 {TIMEOUT_S:g} 秒沒有回應，請稍後再試，或到 AI 設定換一個模型") from None
                except httpx.ConnectError:
                    error = AiError("network", "連不上 Google，請確認網路", retry=True)
                except (httpx.TransportError, httpx.InvalidURL):
                    raise AiError("network", "和 Google 的連線中斷，請確認網路後再試") from None
                if not error.retry or attempt == RETRIES:
                    raise error
                await asyncio.sleep(BACKOFF_S * 2 ** attempt)


def _explain(response: httpx.Response, key: str) -> AiError:
    """Google 有兩種錯誤格式，舊的那種外面可能還多包一層陣列。"""
    try:
        data = response.json()
        error = (data[0] if isinstance(data, list) else data)["error"]
        code, detail = str(error.get("code", "")), str(error.get("message", ""))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        code = detail = ""
    status = response.status_code
    if status == 401 or "API_KEY_INVALID" in response.text:
        return AiError("key_invalid", "Google 不接受這把金鑰，可能打錯、過期或已被停用")
    if status == 403:
        return AiError("forbidden", "這把金鑰沒有使用權限，請到 Google AI Studio 檢查專案狀態")
    if status == 402 or code == "quota_exceeded":
        return AiError("quota", "額度已用完，請等額度重新計算，或到 Google AI Studio 檢查付款設定")
    if status == 429:
        return AiError("rate_limited", "短時間內請求太多，請過一兩分鐘再試", retry=True)
    if status >= 500:
        return AiError("busy", "Google 暫時忙碌，請稍後再試，或到 AI 設定換一個模型", retry=True)
    if status == 404:
        return AiError("other", "選用的模型不能用，可能已經停止提供，請到 AI 設定換一個模型")
    return AiError("other", f"Google 不接受這次請求（{status}）：{detail.replace(key, '***')[:200]}")
