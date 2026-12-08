"""LLM 客户端：智谱 GLM OpenAI 兼容端点封装（JSON 模式 + 每日调用限额护栏）。"""

import json
import logging
import sqlite3
from datetime import datetime

import openai

from trendradar.config import Settings
from trendradar.store import kv_get, kv_set

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """LLM 调用或解析失败。"""


class LLMDailyLimitExceeded(LLMError):
    """当日调用配额用尽。"""


REQUEST_TIMEOUT_SECONDS = 120.0


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        first_newline = text.find("\n")
        if first_newline != -1:
            text = text[first_newline + 1 :]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


class LLMClient:
    """封装 openai SDK 指向智谱开放平台；conn 存在时启用每日限额护栏。"""

    def __init__(self, settings: Settings, conn: sqlite3.Connection | None = None):
        self.settings = settings
        self.conn = conn
        self._client = openai.OpenAI(
            base_url=settings.zhipu_base_url,
            api_key=settings.zhipu_api_key,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

    # ---- 护栏 ----

    def _guard(self) -> None:
        if self.conn is None:
            return
        key = f"llm_calls_{datetime.now().date()}"
        used = int(kv_get(self.conn, key) or "0")
        if used >= self.settings.llm_daily_call_limit:
            raise LLMDailyLimitExceeded(
                f"daily llm call limit reached: {used}/{self.settings.llm_daily_call_limit}"
            )
        kv_set(self.conn, key, str(used + 1))

    # ---- 调用 ----

    def chat_text(self, system: str, user: str) -> str:
        self._guard()
        response = self._client.chat.completions.create(
            model=self.settings.zhipu_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return response.choices[0].message.content or ""

    def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
        """请求 JSON 输出并解析；解析失败重试，超限抛 LLMError。"""
        self._guard()
        attempts = max_retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            response = self._client.chat.completions.create(
                model=self.settings.zhipu_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or ""
            try:
                parsed = json.loads(_strip_code_fence(content))
            except ValueError as e:
                last_error = e
                logger.warning("llm json parse failed (attempt %d/%d)", attempt + 1, attempts)
                continue
            if not isinstance(parsed, dict):
                last_error = ValueError("llm json is not an object")
                continue
            return parsed
        raise LLMError(f"llm returned invalid json after {attempts} attempts: {last_error}")


if __name__ == "__main__":  # spike 入口：python -m trendradar.ai.llm
    settings = Settings.load()
    if not settings.zhipu_api_key or not settings.zhipu_model:
        raise SystemExit("请在 .env 配置 TRENDRADAR_ZHIPU_API_KEY 与 TRENDRADAR_ZHIPU_MODEL")
    client = LLMClient(settings)
    print(chat := client.chat_text("你是一个回声机器人。", "ping"))
    result = client.chat_json("只输出 JSON。", '请输出 {"status":"ok"} 这个 JSON')
    print("json mode:", result)
