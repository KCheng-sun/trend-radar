"""存储层：SQLite schema 与 repository 函数（纯标准库 sqlite3）。"""

import os
import sqlite3
from datetime import datetime, timedelta

from trendradar.models import DevBoardItem, Event, EventTerm, RawEntry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    term TEXT NOT NULL,
    rank INTEGER NOT NULL,
    heat INTEGER,
    captured_at TEXT NOT NULL,
    url TEXT
);
CREATE INDEX IF NOT EXISTS idx_raw_platform_time ON raw_entries(platform, captured_at);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    importance INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
);
CREATE INDEX IF NOT EXISTS idx_events_status ON events(status, last_seen_at);

CREATE TABLE IF NOT EXISTS event_terms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id),
    term TEXT NOT NULL,
    platform TEXT NOT NULL,
    UNIQUE(event_id, term, platform)
);

CREATE TABLE IF NOT EXISTS event_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL REFERENCES events(id),
    score REAL NOT NULL,
    computed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scores_event ON event_scores(event_id, computed_at);

CREATE TABLE IF NOT EXISTS dev_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    rank INTEGER NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    extra TEXT NOT NULL DEFAULT '',
    desc TEXT NOT NULL DEFAULT '',
    board_time TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dev_platform ON dev_items(platform, board_time);

CREATE TABLE IF NOT EXISTS translations (
    orig TEXT PRIMARY KEY,
    zh TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS push_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    subject TEXT NOT NULL,
    html TEXT NOT NULL,
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect(path: str = "data/trendradar.db") -> sqlite3.Connection:
    """创建跨线程可用连接（Web 路由/调度器共享）并初始化 schema。"""
    if path != ":memory:":
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    _migrate_dev_items_desc(conn)
    _migrate_raw_entries_url(conn)
    conn.commit()


def _migrate_raw_entries_url(conn: sqlite3.Connection) -> None:
    """老库 raw_entries 无 url 列时补列（幂等）。"""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(raw_entries)")}
    if "url" not in cols:
        conn.execute("ALTER TABLE raw_entries ADD COLUMN url TEXT")


def _migrate_dev_items_desc(conn: sqlite3.Connection) -> None:
    """老库 dev_items 无 desc 列时补列（幂等）。"""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(dev_items)")}
    if "desc" not in cols:
        conn.execute("ALTER TABLE dev_items ADD COLUMN desc TEXT NOT NULL DEFAULT ''")


def _now() -> str:
    return datetime.now().isoformat()


def _to_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


# ---------- 原始词条 ----------

def save_raw_entries(conn: sqlite3.Connection, entries: list[RawEntry]) -> None:
    conn.executemany(
        "INSERT INTO raw_entries(platform, term, rank, heat, captured_at, url) VALUES (?,?,?,?,?,?)",
        [
            (e.platform, e.term, e.rank, e.heat, e.captured_at.isoformat(), e.url)
            for e in entries
        ],
    )
    conn.commit()


def get_current_terms(conn: sqlite3.Connection) -> dict[str, list[tuple[str, int]]]:
    """每个平台最近一次快照的 (term, rank) 列表。"""
    rows = conn.execute(
        """
        SELECT platform, term, rank FROM raw_entries
        WHERE captured_at = (
            SELECT MAX(captured_at) FROM raw_entries r2
            WHERE r2.platform = raw_entries.platform
        )
        ORDER BY platform, id
        """
    ).fetchall()
    result: dict[str, list[tuple[str, int]]] = {}
    for platform, term, rank in rows:
        result.setdefault(platform, []).append((term, rank))
    return result


def get_current_urls(conn: sqlite3.Connection) -> dict[tuple[str, str], str]:
    """每个平台最近一次快照中词条的原始 URL：{(platform, term): url}（无 url 的跳过）。"""
    rows = conn.execute(
        """
        SELECT platform, term, url FROM raw_entries
        WHERE captured_at = (
            SELECT MAX(captured_at) FROM raw_entries r2
            WHERE r2.platform = raw_entries.platform
        )
        ORDER BY platform, id
        """
    ).fetchall()
    return {(platform, term): url for platform, term, url in rows if url}


def prune_raw_entries(conn: sqlite3.Connection, days: int) -> None:
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    conn.execute("DELETE FROM raw_entries WHERE captured_at < ?", (cutoff,))
    conn.commit()


# ---------- 开发者板块 ----------

def save_dev_items(conn: sqlite3.Connection, platform: str, items: list[DevBoardItem]) -> None:
    """整板替换：删除该平台旧条目后写入新板。"""
    now = _now()
    conn.execute("DELETE FROM dev_items WHERE platform = ?", (platform,))
    conn.executemany(
        "INSERT INTO dev_items(platform, rank, title, url, extra, desc, board_time) VALUES (?,?,?,?,?,?,?)",
        [(platform, i.rank, i.title, i.url, i.extra, i.desc, now) for i in items],
    )
    conn.commit()


def get_dev_board(conn: sqlite3.Connection) -> dict[str, list[DevBoardItem]]:
    rows = conn.execute(
        "SELECT platform, rank, title, url, extra, desc FROM dev_items ORDER BY platform, rank"
    ).fetchall()
    result: dict[str, list[DevBoardItem]] = {}
    for platform, rank, title, url, extra, desc in rows:
        result.setdefault(platform, []).append(
            DevBoardItem(platform=platform, title=title, rank=rank, url=url, extra=extra, desc=desc)
        )
    return result


# ---------- 翻译缓存 ----------

def save_translation(conn: sqlite3.Connection, orig: str, zh: str) -> None:
    conn.execute(
        "INSERT INTO translations(orig, zh) VALUES (?,?) "
        "ON CONFLICT(orig) DO UPDATE SET zh = excluded.zh",
        (orig, zh),
    )
    conn.commit()


def get_translations(conn: sqlite3.Connection, texts: list[str]) -> dict[str, str]:
    """批量查翻译缓存，仅返回命中项。"""
    result: dict[str, str] = {}
    for text in set(texts):
        if not text:
            continue
        row = conn.execute("SELECT zh FROM translations WHERE orig = ?", (text,)).fetchone()
        if row:
            result[text] = row[0]
    return result


# ---------- 事件 ----------

def _row_to_event(row) -> Event:
    return Event(
        event_id=row[0],
        title=row[1],
        summary=row[2],
        importance=row[3],
        first_seen_at=_to_dt(row[4]),
        last_seen_at=_to_dt(row[5]),
        status=row[6],
    )


def list_active_events(conn: sqlite3.Connection) -> list[Event]:
    rows = conn.execute(
        "SELECT id, title, summary, importance, first_seen_at, last_seen_at, status "
        "FROM events WHERE status = 'active' ORDER BY last_seen_at DESC"
    ).fetchall()
    return [_row_to_event(r) for r in rows]


def list_events_by_status(conn: sqlite3.Connection, status: str) -> list[Event]:
    rows = conn.execute(
        "SELECT id, title, summary, importance, first_seen_at, last_seen_at, status "
        "FROM events WHERE status = ? ORDER BY last_seen_at DESC",
        (status,),
    ).fetchall()
    return [_row_to_event(r) for r in rows]


def list_open_events(conn: sqlite3.Connection) -> list[Event]:
    """未归档事件（active + cooling），last_seen 倒序。"""
    rows = conn.execute(
        "SELECT id, title, summary, importance, first_seen_at, last_seen_at, status "
        "FROM events WHERE status IN ('active','cooling') ORDER BY last_seen_at DESC"
    ).fetchall()
    return [_row_to_event(r) for r in rows]


def create_event(conn: sqlite3.Connection, term: str, platform: str) -> int:
    now = _now()
    cur = conn.execute(
        "INSERT INTO events(title, summary, importance, first_seen_at, last_seen_at, status) "
        "VALUES (?, '', 0, ?, ?, 'active')",
        (term, now, now),
    )
    conn.execute(
        "INSERT OR IGNORE INTO event_terms(event_id, term, platform) VALUES (?,?,?)",
        (cur.lastrowid, term, platform),
    )
    conn.commit()
    return int(cur.lastrowid)


def attach_term(conn: sqlite3.Connection, event_id: int, term: str, platform: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO event_terms(event_id, term, platform) VALUES (?,?,?)",
        (event_id, term, platform),
    )
    conn.commit()


def update_event_details(
    conn: sqlite3.Connection, event_id: int, title: str, summary: str, importance: int
) -> None:
    conn.execute(
        "UPDATE events SET title = ?, summary = ?, importance = ? WHERE id = ?",
        (title, summary, importance, event_id),
    )
    conn.commit()


def touch_event(conn: sqlite3.Connection, event_id: int) -> None:
    conn.execute("UPDATE events SET last_seen_at = ? WHERE id = ?", (_now(), event_id))
    conn.commit()


def set_event_status(conn: sqlite3.Connection, event_id: int, status: str) -> None:
    conn.execute("UPDATE events SET status = ? WHERE id = ?", (status, event_id))
    conn.commit()


def get_event_terms(conn: sqlite3.Connection, event_id: int) -> list[EventTerm]:
    rows = conn.execute(
        "SELECT event_id, term, platform FROM event_terms WHERE event_id = ? ORDER BY id",
        (event_id,),
    ).fetchall()
    return [EventTerm(event_id=r[0], term=r[1], platform=r[2]) for r in rows]


def get_event(conn: sqlite3.Connection, event_id: int) -> Event | None:
    row = conn.execute(
        "SELECT id, title, summary, importance, first_seen_at, last_seen_at, status "
        "FROM events WHERE id = ?",
        (event_id,),
    ).fetchone()
    return _row_to_event(row) if row else None


# ---------- 事件得分 ----------

def add_event_score(conn: sqlite3.Connection, event_id: int, score: float) -> None:
    conn.execute(
        "INSERT INTO event_scores(event_id, score, computed_at) VALUES (?,?,?)",
        (event_id, score, _now()),
    )
    conn.commit()


def get_event_scores(
    conn: sqlite3.Connection, event_id: int, limit: int = 96
) -> list[tuple[datetime, float]]:
    rows = conn.execute(
        "SELECT computed_at, score FROM event_scores WHERE event_id = ? "
        "ORDER BY computed_at DESC LIMIT ?",
        (event_id, limit),
    ).fetchall()
    return [(_to_dt(t), s) for t, s in reversed(rows)]


def get_latest_scores(
    conn: sqlite3.Connection, event_ids: list[int]
) -> dict[int, tuple[float, float] | None]:
    """每个事件的 (最新分, 前一分)；无得分事件映射为 None。"""
    result: dict[int, tuple[float, float] | None] = {}
    for eid in event_ids:
        rows = conn.execute(
            "SELECT score FROM event_scores WHERE event_id = ? ORDER BY computed_at DESC LIMIT 2",
            (eid,),
        ).fetchall()
        if not rows:
            result[eid] = None
        elif len(rows) == 1:
            result[eid] = (rows[0][0], rows[0][0])
        else:
            result[eid] = (rows[0][0], rows[1][0])
    return result


# ---------- 推送日志与 kv ----------

def log_push(conn: sqlite3.Connection, channel: str, subject: str, html: str) -> None:
    conn.execute(
        "INSERT INTO push_log(channel, subject, html, sent_at) VALUES (?,?,?,?)",
        (channel, subject, html, _now()),
    )
    conn.commit()


def kv_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def kv_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO kv(key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def kv_delete(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM kv WHERE key = ?", (key,))
    conn.commit()
