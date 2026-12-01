import sqlite3
from datetime import datetime, timedelta

from trendradar.digest.builder import build_digest, render_digest_html
from trendradar.models import DevBoardItem, RawEntry
from trendradar.store import (
    add_event_score,
    attach_term,
    create_event,
    init_db,
    save_dev_items,
    save_raw_entries,
    set_event_status,
    update_event_details,
)

NOW = datetime.now()


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    return conn


def _seed_boards(conn):
    boards = {
        "weibo": [("词条E1", 1), ("词条E2", 5), ("词条E3", 7), ("词条E4", 9)],
        "zhihu": [("词条E1", 1), ("词条E2", 3), ("词条E3", 2), ("词条E4", 4)],
        "baidu": [("词条E1", 2), ("词条E2", 6), ("词条E4", 8)],
    }
    now = datetime.now()
    entries = [
        RawEntry(platform=p, term=t, rank=r, heat=None, captured_at=now)
        for p, terms in boards.items()
        for t, r in terms
    ]
    save_raw_entries(conn, entries)
    return boards


def _make_event(conn, term: str, platforms: list[str], title: str, summary: str, importance: int) -> int:
    eid = create_event(conn, term, platforms[0])
    for p in platforms:
        attach_term(conn, eid, term, p)
    update_event_details(conn, eid, title, summary, importance)
    return eid


def _set_first_seen(conn, eid: int, when: datetime):
    conn.execute("UPDATE events SET first_seen_at = ? WHERE id = ?", (when.isoformat(), eid))
    conn.commit()


def _seed_full(conn):
    _seed_boards(conn)
    boards = {
        "weibo": [("词条E1", 1), ("词条E2", 5), ("词条E3", 7), ("词条E4", 9)],
        "zhihu": [("词条E1", 1), ("词条E2", 3), ("词条E3", 2), ("词条E4", 4)],
        "baidu": [("词条E1", 2), ("词条E2", 6), ("词条E4", 8)],
    }

    # E1：imp5、3 平台、分数上升 → 榜首 + ↑
    e1 = _make_event(conn, "词条E1", ["weibo", "zhihu", "baidu"], "事件一标题", "事件一摘要", 5)
    add_event_score(conn, e1, 90.0)
    add_event_score(conn, e1, 120.0)
    _set_first_seen(conn, e1, NOW - timedelta(days=2))

    # E2：imp4、3 平台、分数下降 → 第二 + ↓
    e2 = _make_event(conn, "词条E2", ["weibo", "zhihu", "baidu"], "事件二标题", "事件二摘要", 4)
    add_event_score(conn, e2, 80.0)
    add_event_score(conn, e2, 60.0)
    _set_first_seen(conn, e2, NOW - timedelta(days=2))

    # E3：imp5 但只有 2 平台 → 被 ≥3 门槛过滤
    e3 = _make_event(conn, "词条E3", ["weibo", "zhihu"], "事件三标题", "事件三摘要", 5)
    add_event_score(conn, e3, 100.0)
    _set_first_seen(conn, e3, NOW - timedelta(days=2))

    # E4：刚上榜（first_seen 2h 前）、无摘要 → 进 rising
    e4 = _make_event(conn, "词条E4", ["weibo", "zhihu", "baidu"], "词条E4", "", 0)
    add_event_score(conn, e4, 50.0)
    _set_first_seen(conn, e4, NOW - timedelta(hours=2))

    # E5：cooling、10h 前 last_seen → 进 cooling 区
    e5 = _make_event(conn, "词条E5", ["weibo"], "事件五标题", "事件五摘要", 3)
    add_event_score(conn, e5, 40.0)
    set_event_status(conn, e5, "cooling")
    conn.execute(
        "UPDATE events SET last_seen_at = ? WHERE id = ?",
        ((NOW - timedelta(hours=10)).isoformat(), e5),
    )
    conn.commit()

    save_dev_items(
        conn,
        "github",
        [DevBoardItem(platform="github", title="user/repo", rank=1, url="https://github.com/user/repo", extra="100 stars today")],
    )
    return {"e1": e1, "e2": e2, "e3": e3, "e4": e4, "e5": e5}


def test_top_events_ordering_and_fields():
    conn = _conn()
    ids = _seed_full(conn)

    digest = build_digest(conn, top_n=5)

    assert digest is not None
    assert [e.title for e in digest.top_events] == ["事件一标题", "事件二标题"]  # E3 被 3 平台门槛过滤
    top1 = digest.top_events[0]
    assert {p for p, _ in top1.platforms} == {"weibo", "zhihu", "baidu"}
    assert top1.trend == "↑"
    assert digest.top_events[1].trend == "↓"
    assert top1.summary == "事件一摘要"
    assert top1.importance == 5


def test_rising_and_cooling_sections():
    conn = _conn()
    _seed_full(conn)

    digest = build_digest(conn, top_n=5)

    assert digest.rising == ["词条E4"]  # 唯一 24h 内首见的活动事件
    assert digest.cooling == ["事件五标题"]


def test_empty_store_returns_none():
    conn = _conn()
    assert build_digest(conn) is None


def test_dev_only_digest_is_not_none():
    conn = _conn()
    save_dev_items(
        conn,
        "github",
        [DevBoardItem(platform="github", title="u/r", rank=1, url="https://github.com/u/r")],
    )
    digest = build_digest(conn)
    assert digest is not None
    assert digest.top_events == []
    assert "github" in digest.dev_boards


def test_render_contains_title_and_sections():
    conn = _conn()
    _seed_full(conn)
    digest = build_digest(conn, top_n=5)

    html = render_digest_html(digest, NOW)

    assert "热点早报" in html
    assert NOW.strftime("%Y-%m-%d") in html
    assert "事件一标题" in html
    assert "⭐" in html
    assert "新上榜" in html
    assert "词条E4" in html
    assert "降温中" in html
    assert "user/repo" in html
    assert "事件二摘要" in html


def test_render_platforms_linked_to_boards():
    """无原始链接时优先链接到该词条的搜索页。"""
    conn = _conn()
    _seed_full(conn)
    digest = build_digest(conn)
    html = render_digest_html(digest, datetime.now())
    assert 'href="https://www.zhihu.com/search?q=%E8%AF%8D%E6%9D%A1E1' in html
    assert 's.weibo.cn/weibo?q=' in html


def test_digest_dev_boards_translated():
    from trendradar.models import DevBoardItem
    from trendradar.store import save_dev_items, save_translation

    conn = _conn()
    save_dev_items(
        conn, "hackernews", [DevBoardItem(platform="hackernews", title="user/repo", rank=1, url="https://github.com/user/repo")]
    )
    save_translation(conn, "user/repo", "用户/仓库")
    digest = build_digest(conn)
    html = render_digest_html(digest, datetime.now())
    assert "用户/仓库" in html
    assert ">user/repo<" not in html


def test_digest_platforms_link_to_original_urls():
    conn = _conn()
    _seed_full(conn)
    save_raw_entries(
        conn,
        [RawEntry(platform="zhihu", term="词条E1", rank=1, heat=None, captured_at=datetime.now(), url="https://www.zhihu.com/question/777")],
    )
    digest = build_digest(conn)
    html = render_digest_html(digest, datetime.now())
    assert 'href="https://www.zhihu.com/question/777"' in html


def test_digest_platforms_dedup_by_platform_name():
    """同平台多条词条只出一个徽章（取排名最靠前词条的链接）。"""
    conn = _conn()
    now = datetime.now()
    save_raw_entries(
        conn,
        [
            RawEntry("weibo", "词A", 1, None, now),
            RawEntry("zhihu", "词A", 2, None, now),
            RawEntry("baidu", "词A", 3, None, now),
            RawEntry("baidu", "词A延伸", 5, None, now),
        ],
    )
    eid = create_event(conn, "词A", "weibo")
    attach_term(conn, eid, "词A", "weibo")
    attach_term(conn, eid, "词A", "zhihu")
    attach_term(conn, eid, "词A", "baidu")
    attach_term(conn, eid, "词A延伸", "baidu")
    update_event_details(conn, eid, "事件标题", "事件摘要", 4)
    add_event_score(conn, eid, 100.0)

    digest = build_digest(conn)
    ps = [p for p, _ in digest.top_events[0].platforms]
    assert ps.count("baidu") == 1
    assert set(ps) == {"weibo", "zhihu", "baidu"}
