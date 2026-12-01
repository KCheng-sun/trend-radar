import json
import sqlite3

from trendradar.models import DevBoardItem
from trendradar.store import get_translations, init_db, save_translation
from trendradar.consensus.translate import (
    apply_display,
    display_dev_board,
    needs_translation,
    translate_texts,
)


class FakeLLM:
    def __init__(self, responses: list):
        self.responses = list(responses)
        self.calls = 0

    def chat_json(self, system: str, user: str, max_retries: int = 2) -> dict:
        self.calls += 1
        item = self.responses.pop(0)
        return item(user) if callable(item) else item


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    return conn


def test_needs_translation():
    assert needs_translation("Show HN: Project A") is True
    assert needs_translation("长春事件") is False
    assert needs_translation("中文 with English words") is False  # 含中文即跳过
    assert needs_translation("") is False


def test_translate_texts_calls_llm_and_caches():
    conn = _conn()

    def _resp(user: str) -> dict:
        payload = json.loads(user)
        return {"translations": [{"orig": t, "zh": f"译[{t}]"} for t in payload["texts"]]}

    llm = FakeLLM([_resp])
    result = translate_texts(conn, llm, ["Hello world"])
    assert result == {"Hello world": "译[Hello world]"}
    assert llm.calls == 1

    # 第二次：缓存命中，不再调 LLM
    llm2 = FakeLLM([])
    result2 = translate_texts(conn, llm2, ["Hello world"])
    assert result2 == {"Hello world": "译[Hello world]"}
    assert llm2.calls == 0


def test_translate_texts_hallucination_and_blank_skipped():
    conn = _conn()
    bad = {"translations": [{"orig": "ghost", "zh": "幽灵"}, {"orig": "Real", "zh": ""}]}
    llm = FakeLLM([bad, bad, bad])  # 三次重试都不匹配

    result = translate_texts(conn, llm, ["Real"])

    assert result == {}  # 未翻不进返回值
    assert get_translations(conn, ["ghost"]) == {}  # 幻觉 orig 不入库
    assert get_translations(conn, ["Real"]) == {}  # 失败不缓存 → 下轮重试


def test_apply_display():
    items = [
        DevBoardItem("github", "user/repo", 1, "https://github.com/user/repo", "1,234 stars", "A great tool"),
        DevBoardItem("hackernews", "English title", 1, "https://hn", "100 pts"),
        DevBoardItem("v2ex", "中文话题", 1, "https://v2ex.com/t/1"),
        DevBoardItem("github", "cn/repo", 2, "https://cn", "5 stars", "两小时训出大模型"),
    ]
    trans = {"A great tool": "一个很棒的工具", "English title": "英文标题"}

    out = apply_display(items, trans)

    assert out[0].title == "user/repo — 一个很棒的工具"
    assert out[1].title == "英文标题"
    assert out[2].title == "中文话题"  # 无译文原样
    assert out[3].title == "cn/repo — 两小时训出大模型"  # 中文描述直接展示
    assert items[1].title == "English title"  # 入参不被修改
    assert out[0].desc == "A great tool" and out[0].extra == "1,234 stars"


def test_display_dev_board():
    conn = _conn()
    save_translation(conn, "A great tool", "一个很棒的工具")
    save_translation(conn, "English title", "英文标题")
    boards = {
        "github": [DevBoardItem("github", "user/repo", 1, "https://github.com/user/repo", "1,234 stars", "A great tool")],
        "hackernews": [DevBoardItem("hackernews", "English title", 1, "https://hn", "100 pts")],
    }

    shown = display_dev_board(conn, boards)

    assert shown["github"][0].title == "user/repo — 一个很棒的工具"
    assert shown["hackernews"][0].title == "英文标题"


def test_translate_texts_accepts_list_format():
    conn = _conn()
    llm = FakeLLM([{"translations": ["第一译文", "第二译文"]}])  # 字符串数组（按序对应）

    result = translate_texts(conn, llm, ["First text", "Second text"])

    assert result == {"First text": "第一译文", "Second text": "第二译文"}


def test_unresolved_texts_not_cached():
    conn = _conn()
    bad = {"translations": [{"orig": "ghost", "zh": "幽灵"}]}  # 全部不匹配
    llm = FakeLLM([bad, bad, bad])

    result = translate_texts(conn, llm, ["Real text"])

    assert result == {}  # 未翻条目返回缺省（渲染时回退原文）
    assert get_translations(conn, ["Real text"]) == {}  # 不缓存失败 → 下轮重试


def test_translate_texts_multiple_batches():
    conn = _conn()
    texts = [f"Text number {i}" for i in range(90)]

    def _resp(user: str) -> dict:
        payload = json.loads(user)
        return {"translations": [f"译{i}" for i in range(len(payload["texts"]))]}

    llm = FakeLLM([_resp, _resp, _resp])  # 90 条 → 40+40+10 → 3 次调用
    result = translate_texts(conn, llm, texts)
    assert llm.calls == 3
    assert len(result) == 90
