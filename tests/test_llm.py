import sqlite3
from datetime import datetime
from types import SimpleNamespace

from trendradar.ai.llm import LLMClient, LLMDailyLimitExceeded, LLMError
from trendradar.config import Settings
from trendradar.store import init_db, kv_get, kv_set


def _settings(**kw) -> Settings:
    defaults = dict(
        zhipu_api_key="test-key",
        zhipu_model="test-model",
        llm_daily_call_limit=3,
    )
    defaults.update(kw)
    return Settings(**defaults)


def _install_fake_openai(monkeypatch, responses: list[str]) -> SimpleNamespace:
    """替 openai.OpenAI 注入假 completions；返回带 calls 计数的命名空间。"""
    completions = SimpleNamespace(calls=0)

    def create(**kwargs):
        completions.calls += 1
        content = responses.pop(0) if responses else "{}"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    fake_chat = SimpleNamespace(completions=SimpleNamespace(create=create))

    class FakeOpenAI:
        def __init__(self, base_url=None, api_key=None, timeout=None):
            self.chat = fake_chat

    import trendradar.ai.llm as llm_module

    monkeypatch.setattr(llm_module.openai, "OpenAI", FakeOpenAI)
    return completions


def test_chat_json_parses(monkeypatch):
    _install_fake_openai(monkeypatch, ['{"a": 1}'])
    client = LLMClient(_settings())
    assert client.chat_json("system", "user") == {"a": 1}


def test_chat_json_strips_code_fence(monkeypatch):
    _install_fake_openai(monkeypatch, ['```json\n{"a": 1}\n```'])
    client = LLMClient(_settings())
    assert client.chat_json("system", "user") == {"a": 1}


def test_chat_json_retries_then_succeeds(monkeypatch):
    completions = _install_fake_openai(monkeypatch, ["not json at all", '{"a": 2}'])
    client = LLMClient(_settings())
    assert client.chat_json("system", "user") == {"a": 2}
    assert completions.calls == 2


def test_chat_json_retries_then_raises(monkeypatch):
    completions = _install_fake_openai(monkeypatch, ["bad", "bad", "bad", "bad"])
    client = LLMClient(_settings())
    try:
        client.chat_json("system", "user", max_retries=2)
        raise AssertionError("should raise LLMError")
    except LLMError:
        pass
    assert completions.calls == 3  # 首次 + 2 次重试


def test_chat_text(monkeypatch):
    _install_fake_openai(monkeypatch, ["hello"])
    client = LLMClient(_settings())
    assert client.chat_text("system", "user") == "hello"


def test_daily_limit_raises_and_counts(monkeypatch):
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    key = f"llm_calls_{datetime.now().date()}"

    _install_fake_openai(monkeypatch, ['{"a": 1}', "{}"])
    client = LLMClient(_settings(), conn)

    # 配额内（2/3）：调用成功且计数 +1
    kv_set(conn, key, "2")
    assert client.chat_json("system", "user") == {"a": 1}
    assert kv_get(conn, key) == "3"

    # 配额用尽（3/3）：抛 LLMDailyLimitExceeded，不再计数
    try:
        client.chat_json("system", "user")
        raise AssertionError("should raise LLMDailyLimitExceeded")
    except LLMDailyLimitExceeded:
        pass
    assert kv_get(conn, key) == "3"


def test_no_conn_skips_guard(monkeypatch):
    completions = _install_fake_openai(monkeypatch, ['{"a": 1}'])
    client = LLMClient(_settings())  # 无 conn → 不做每日限额
    assert client.chat_json("system", "user") == {"a": 1}
    assert completions.calls == 1


def test_client_sets_request_timeout(monkeypatch):
    import trendradar.ai.llm as llm_mod

    captured = {}

    class FakeOpenAI:
        def __init__(self, base_url=None, api_key=None, timeout=None):
            captured["timeout"] = timeout
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=lambda **kw: None)
            )

    monkeypatch.setattr(llm_mod.openai, "OpenAI", FakeOpenAI)
    LLMClient(Settings(zhipu_api_key="k", zhipu_model="m"))
    assert captured["timeout"] == llm_mod.REQUEST_TIMEOUT_SECONDS
