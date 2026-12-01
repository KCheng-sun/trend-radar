"""开发者板块翻译：批量 LLM 翻译 + 缓存 + 展示合成。"""

import json
import logging
import sqlite3

from trendradar.ai.llm import LLMClient
from trendradar.models import DevBoardItem
from trendradar.store import get_dev_board, get_translations, save_translation

logger = logging.getLogger(__name__)

BATCH_LIMIT = 40

SYSTEM_PROMPT = (
    "你是标题翻译器。把输入的英文标题或描述翻译成简洁自然的简体中文；"
    "产品名、库名、公司名等专有名词保留原文。只输出 JSON。"
)


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def needs_translation(text: str) -> bool:
    """无任何中文字符的文本才需要翻译（含部分中文的跳过）。"""
    return bool(text) and not _has_cjk(text)


def translate_texts(
    conn: sqlite3.Connection,
    llm: LLMClient,
    texts: list[str],
    batch_limit: int = BATCH_LIMIT,
) -> dict[str, str]:
    """批量翻译并写缓存；返回命中+新翻的并集（未翻文本映射为原文）。"""
    unique = [t for t in dict.fromkeys(texts) if t]
    cached = get_translations(conn, unique)
    pending = [t for t in unique if t not in cached][:batch_limit]
    if not pending:
        return cached

    response = llm.chat_json(
        SYSTEM_PROMPT, json.dumps({"texts": pending}, ensure_ascii=False)
    )
    pending_set = set(pending)
    zh_map: dict[str, str] = {}
    for item in response.get("translations", []):
        if not isinstance(item, dict):
            continue
        orig = item.get("orig")
        zh = item.get("zh")
        if orig in pending_set and isinstance(zh, str) and zh.strip():
            zh_map[orig] = zh.strip()

    result = dict(cached)
    for text in pending:
        final = zh_map.get(text, text)  # 缺译文 → 存原文，避免每轮重复询问
        save_translation(conn, text, final)
        result[text] = final
    logger.info("translate: %d texts (%d from llm, rest cached/fallback)", len(pending), len(zh_map))
    return result


def display_dev_board(
    conn: sqlite3.Connection,
    boards: dict[str, list[DevBoardItem]],
) -> dict[str, list[DevBoardItem]]:
    """渲染用：合并翻译缓存后的开发者板块（github→`repo — 中文描述`）。"""
    texts: list[str] = []
    for items in boards.values():
        for item in items:
            texts.append(item.title)
            if item.desc:
                texts.append(item.desc)
    trans = get_translations(conn, texts)
    return {p: apply_display(items, trans) for p, items in boards.items()}


def apply_display(
    items: list[DevBoardItem],
    trans: dict[str, str],
) -> list[DevBoardItem]:
    """合成展示标题：github → `repo — 中文描述`；其余 → 中文译文或原标题。"""
    out: list[DevBoardItem] = []
    for item in items:
        if item.platform == "github":
            zh = trans.get(item.desc) if item.desc else None
            title = f"{item.title} — {zh}" if zh else item.title
        else:
            title = trans.get(item.title) or item.title
        out.append(
            DevBoardItem(
                platform=item.platform,
                title=title,
                rank=item.rank,
                url=item.url,
                extra=item.extra,
                desc=item.desc,
            )
        )
    return out
