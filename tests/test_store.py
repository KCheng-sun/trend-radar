import sqlite3
from datetime import datetime, timedelta

from trendradar.models import DevBoardItem, RawEntry
from trendradar.store import (
    add_event_score,
    attach_term,
    create_event,
    get_current_terms,
    get_current_urls,
    get_dev_board,
    get_event_scores,
    get_event_terms,
    get_translations,
    init_db,
    kv_get,
    kv_set,
    list_active_events,
    log_push,
    prune_raw_entries,
    save_dev_items,
    save_raw_entries,
    save_translation,
    set_event_status,
    touch_event,
    update_event_details,
)


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    return conn


def _entry(platform: str, term: str, rank: int, at: datetime) -> RawEntry:
    return RawEntry(platform=platform, term=term, rank=rank, heat=None, captured_at=at)


def test_init_db_idempotent():
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    init_db(conn)  # 第二次不报错


def test_save_and_get_current_terms_returns_latest_snapshot():
    conn = _conn()
    t0 = datetime(2026, 12, 1, 8, 0)
    t1 = datetime(2026, 12, 1, 8, 30)
    save_raw_entries(conn, [_entry("weibo", "事件A", 1, t0), _entry("weibo", "事件B", 2, t0)])
    save_raw_entries(conn, [_entry("weibo", "事件A", 3, t1), _entry("weibo", "事件C", 1, t1)])
    current = get_current_terms(conn)
    assert current == {"weibo": [("事件A", 3), ("事件C", 1)]}


def test_create_event_and_attach_and_terms():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    assert isinstance(eid, int) and eid > 0
    attach_term(conn, eid, "事件A", "weibo")
    attach_term(conn, eid, "事件A官宣", "zhihu")
    terms = get_event_terms(conn, eid)
    assert [(t.term, t.platform) for t in terms] == [("事件A", "weibo"), ("事件A官宣", "zhihu")]


def test_attach_term_idempotent():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    attach_term(conn, eid, "事件A", "weibo")
    attach_term(conn, eid, "事件A", "weibo")  # 幂等：不重复
    assert len(get_event_terms(conn, eid)) == 1


def test_event_details_and_status_and_touch():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    update_event_details(conn, eid, title="某事件", summary="一句话", importance=4)
    events = list_active_events(conn)
    assert events[0].title == "某事件"
    assert events[0].summary == "一句话"
    assert events[0].importance == 4

    before = events[0].last_seen_at
    touch_event(conn, eid)
    after = list_active_events(conn)[0].last_seen_at
    assert after >= before

    set_event_status(conn, eid, "cooling")
    assert list_active_events(conn) == []


def test_add_and_get_event_scores_ordered():
    conn = _conn()
    eid = create_event(conn, "事件A", "weibo")
    add_event_score(conn, eid, 10.0)
    add_event_score(conn, eid, 25.0)
    scores = get_event_scores(conn, eid)
    assert [s for _, s in scores] == [10.0, 25.0]
    assert scores[0][0] <= scores[1][0]


def test_prune_raw_entries():
    conn = _conn()
    old = datetime(2026, 12, 1, 8, 0)
    now = datetime(2026, 12, 20, 8, 0)
    save_raw_entries(conn, [_entry("weibo", "旧词条", 1, old)])
    save_raw_entries(conn, [_entry("weibo", "新词条", 1, now)])
    prune_raw_entries(conn, days=14)
    current = get_current_terms(conn)
    assert current == {"weibo": [("新词条", 1)]}


def test_kv_roundtrip():
    conn = _conn()
    assert kv_get(conn, "missing") is None
    kv_set(conn, "k", "1")
    assert kv_get(conn, "k") == "1"
    kv_set(conn, "k", "2")  # 覆盖
    assert kv_get(conn, "k") == "2"


def test_dev_items_replace_board():
    conn = _conn()
    items1 = [DevBoardItem(platform="github", title="a/b", rank=1, url="https://github.com/a/b")]
    items2 = [DevBoardItem(platform="github", title="c/d", rank=1, url="https://github.com/c/d")]
    save_dev_items(conn, "github", items1)
    save_dev_items(conn, "github", items2)  # 整板替换
    board = get_dev_board(conn)
    assert [i.title for i in board["github"]] == ["c/d"]


def test_log_push():
    conn = _conn()
    log_push(conn, "email", "早报", "<html></html>")
    rows = conn.execute("SELECT channel, subject FROM push_log").fetchall()
    assert rows == [("email", "早报")]


# ---- V1.1: desc 字段、翻译缓存表、迁移 ----

def test_dev_items_with_desc_roundtrip():
    conn = _conn()
    save_dev_items(
        conn,
        "github",
        [DevBoardItem(platform="github", title="user/repo", rank=1, url="https://github.com/user/repo", extra="1,234 stars", desc="A great tool")],
    )
    board = get_dev_board(conn)
    assert board["github"][0].desc == "A great tool"


def test_translations_roundtrip():
    conn = _conn()
    save_translation(conn, "Show HN: A new tool", "Show HN：一个新工具")
    hits = get_translations(conn, ["Show HN: A new tool", "not cached"])
    assert hits == {"Show HN: A new tool": "Show HN：一个新工具"}


def test_init_db_migrates_old_dev_items():
    conn = sqlite3.connect(":memory:")
    # 旧 schema（无 desc 列）
    conn.executescript(
        "CREATE TABLE dev_items (id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL,"
        " rank INTEGER NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, extra TEXT NOT NULL DEFAULT '',"
        " board_time TEXT NOT NULL);"
        "INSERT INTO dev_items(platform, rank, title, url, extra, board_time) VALUES ('hn', 1, 't', 'u', '', '2026-12-01');"
    )
    conn.commit()

    init_db(conn)  # 迁移

    cols = {row[1] for row in conn.execute("PRAGMA table_info(dev_items)")}
    assert "desc" in cols
    board = get_dev_board(conn)
    assert board["hn"][0].title == "t"  # 旧行保留


# ---- V1.2: 词条原始 URL ----

def test_raw_entry_url_roundtrip_and_current_urls():
    conn = _conn()
    now = datetime.now()
    save_raw_entries(
        conn,
        [
            RawEntry("zhihu", "词条A", 1, None, now, "https://www.zhihu.com/question/1"),
            RawEntry("zhihu", "词条B", 2, None, now, None),
        ],
    )
    # 新一轮快照（词条A 仍在榜）
    save_raw_entries(
        conn,
        [RawEntry("zhihu", "词条A", 3, None, now + timedelta(minutes=30), "https://www.zhihu.com/question/1")],
    )

    urls = get_current_urls(conn)

    assert urls == {("zhihu", "词条A"): "https://www.zhihu.com/question/1"}  # 无 url 的跳过


def test_init_db_migrates_raw_entries_url():
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE raw_entries (id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL,"
        " term TEXT NOT NULL, rank INTEGER NOT NULL, heat INTEGER, captured_at TEXT NOT NULL);"
        "INSERT INTO raw_entries(platform, term, rank, heat, captured_at) VALUES ('weibo','t',1,NULL,'2026-12-01');"
    )
    conn.commit()

    init_db(conn)  # 迁移

    cols = {row[1] for row in conn.execute("PRAGMA table_info(raw_entries)")}
    assert "url" in cols
    assert conn.execute("SELECT term FROM raw_entries").fetchone()[0] == "t"
