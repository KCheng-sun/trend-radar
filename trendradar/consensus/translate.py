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
    "产品名、库名、公司名等专有名词保留原文。"
    '输出 JSON，格式：{"translations": [{"orig": 原文, "zh": 中文译文}]}，'
    "逐条对应输入 texts，不要遗漏。只输出 JSON。"
)


def _parse_response(response: dict, pending: list[str]) -> dict[str, str]:
    """兼容两种返回：[{orig, zh}] 对象数组，或按序字符串数组。"""
    zh_map: dict[str, str] = {}
    items = response.get("translations")
    if isinstance(items, list):
        if items and all(isinstance(x, str) for x in items) and len(items) == len(pending):
            return dict(zip(pending, [x.strip() for x in items]))
        for item in items:
            if not isinstance(item, dict):
                continue
            orig, zh = item.get("orig"), item.get("zh")
            if orig in set(pending) and isinstance(zh, str) and zh.strip():
                zh_map[orig] = zh.strip()
    return zh_map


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
    max_calls: int = 3,
) -> dict[str, str]:
    """分批翻译并写缓存；仅缓存成功翻译，未翻条目下轮重试。"""
    unique = [t for t in dict.fromkeys(texts) if t]
    cached = get_translations(conn, unique)
    pending = [t for t in unique if t not in cached]
    result = dict(cached)

    for _ in range(max_calls):
        if not pending:
            break
        chunk = pending[:batch_limit]
        response = llm.chat_json(
            SYSTEM_PROMPT, json.dumps({"texts": chunk}, ensure_ascii=False)
        )
        zh_map = _parse_response(response, chunk)
        for text, zh in zh_map.items():
            save_translation(conn, text, zh)
            result[text] = zh
        pending = [t for t in pending if t not in zh_map]

    if pending:
        logger.warning("translate: %d texts unresolved (will retry next cycle)", len(pending))
    logger.info("translate: %d translated this call, %d cached", len(result) - len(cached), len(cached))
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
            text = trans.get(item.desc) if item.desc else None
            if text is None and item.desc and _has_cjk(item.desc):
                text = item.desc  # 本就是中文的描述直接展示
            title = f"{item.title} — {text}" if text else item.title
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
