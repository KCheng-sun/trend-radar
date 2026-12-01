"""核心数据模型（与数据库表一一对应）。"""

from dataclasses import dataclass
from datetime import datetime

# 事件状态
STATUS_ACTIVE = "active"
STATUS_COOLING = "cooling"
STATUS_ARCHIVED = "archived"


@dataclass
class RawEntry:
    """一条原始热榜词条快照。"""

    platform: str
    term: str
    rank: int
    heat: int | None
    captured_at: datetime
    url: str | None = None  # 该词条在原平台的资讯页链接


@dataclass
class Event:
    """归并后的热点事件。"""

    event_id: int
    title: str
    summary: str
    importance: int
    first_seen_at: datetime
    last_seen_at: datetime
    status: str


@dataclass
class EventTerm:
    """事件 ↔ 词条的关联（归并留痕）。"""

    event_id: int
    term: str
    platform: str


@dataclass
class DevBoardItem:
    """开发者板块条目（直出，不参与共识）。"""

    platform: str
    title: str
    rank: int
    url: str
    extra: str = ""
    desc: str = ""  # 原始描述（如 GitHub 仓库描述，待翻译）
