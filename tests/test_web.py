import sqlite3

from fastapi.testclient import TestClient

from trendradar.config import Settings
from trendradar.models import DevBoardItem, RawEntry
from trendradar.store import (
    add_event_score,
    attach_term,
    create_event,
    init_db,
    save_dev_items,
    save_raw_entries,
    update_event_details,
)
from trendradar.web.app import create_app
from trendradar.web.svg import curve_svg, sparkline_svg

from datetime import datetime


def _conn() -> sqlite3.Connection:
    from trendradar.store import connect

    return connect(":memory:")


def _seed_event(conn) -> int:
    now = datetime.now()
    save_raw_entries(
        conn,
        [
            RawEntry("weibo", "词条一", 1, None, now),
            RawEntry("zhihu", "词条一", 2, None, now),
            RawEntry("baidu", "词条一", 3, None, now),
        ],
    )
    eid = create_event(conn, "词条一", "weibo")
    attach_term(conn, eid, "词条一", "zhihu")
    attach_term(conn, eid, "词条一", "baidu")
    update_event_details(conn, eid, "事件一标题", "事件一摘要", 4)
    add_event_score(conn, eid, 80.0)
    add_event_score(conn, eid, 95.0)
    return eid


def _client(settings: Settings | None = None):
    conn = _conn()
    app = create_app(settings or Settings(), conn)
    return TestClient(app), conn


# ---- svg ----

def test_sparkline_svg_shape():
    svg = sparkline_svg([1.0, 2.0, 3.0])
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "polyline" in svg


def test_sparkline_empty():
    assert sparkline_svg([]) == "<svg></svg>"


def test_curve_empty_no_crash():
    assert curve_svg([]) == "<svg></svg>"


def test_curve_shape():
    svg = curve_svg([5.0, 10.0, 7.0])
    assert svg.startswith("<svg") and "polyline" in svg


# ---- 鉴权 ----

def test_board_requires_token():
    settings = Settings(dashboard_token="secret")
    client, _ = _client(settings)
    assert client.get("/").status_code == 401
    assert client.get("/?token=wrong").status_code == 401
    assert client.get("/?token=secret").status_code == 200


def test_token_empty_allows():
    client, _ = _client()
    assert client.get("/").status_code == 200


def test_header_token_accepted():
    settings = Settings(dashboard_token="secret")
    client, _ = _client(settings)
    assert client.get("/", headers={"X-Token": "secret"}).status_code == 200


# ---- 页面 ----

def test_board_lists_events():
    client, conn = _client()
    _seed_event(conn)
    response = client.get("/")
    assert response.status_code == 200
    assert "事件一标题" in response.text
    assert "事件一摘要" in response.text
    assert "⭐" in response.text


def test_board_empty_state():
    client, _ = _client()
    response = client.get("/")
    assert response.status_code == 200
    assert "暂无数据" in response.text


def test_event_detail():
    client, conn = _client()
    eid = _seed_event(conn)
    response = client.get(f"/events/{eid}")
    assert response.status_code == 200
    assert "事件一标题" in response.text
    assert "词条一" in response.text


def test_event_detail_404():
    client, _ = _client()
    assert client.get("/events/999").status_code == 404


def test_dev_page():
    client, conn = _client()
    save_dev_items(
        conn,
        "github",
        [DevBoardItem(platform="github", title="user/repo", rank=1, url="https://github.com/user/repo")],
    )
    response = client.get("/dev")
    assert response.status_code == 200
    assert "user/repo" in response.text


def test_svg_not_escaped_on_pages():
    client, conn = _client()
    _seed_event(conn)
    board_html = client.get("/").text
    assert "<svg" in board_html  # 转义会变成 &lt;svg
    detail_html = client.get("/events/1").text
    assert "<polyline" in detail_html


def test_board_badges_link_to_platform_boards():
    """无原始链接时优先链接到该词条的搜索页。"""
    client, conn = _client()
    _seed_event(conn)
    html = client.get("/").text
    assert 's.weibo.cn/weibo?q=' in html
    assert 'href="https://www.zhihu.com/search?q=%E8%AF%8D%E6%9D%A1%E4%B8%80' in html


def test_detail_terms_link_to_platform_search():
    client, conn = _client()
    _seed_event(conn)
    html = client.get("/events/1").text
    assert "s.weibo.cn/weibo?q=%E8%AF%8D%E6%9D%A1%E4%B8%80" in html
    assert "zhihu.com/search" in html


def test_dev_page_shows_translations():
    from trendradar.models import DevBoardItem
    from trendradar.store import save_translation

    client, conn = _client()
    save_dev_items(conn, "hackernews", [DevBoardItem(platform="hackernews", title="English title", rank=1, url="https://hn")])
    save_translation(conn, "English title", "英文标题")
    html = client.get("/dev").text
    assert "英文标题" in html
    assert "English title" not in html


def test_links_prefer_original_item_urls():
    client, conn = _client()
    now = datetime.now()
    save_raw_entries(
        conn,
        [
            RawEntry("weibo", "词条一", 1, None, now, "https://m.weibo.cn/search?containerid=xyz"),
            RawEntry("zhihu", "词条一", 2, None, now, "https://www.zhihu.com/question/42"),
        ],
    )
    eid = create_event(conn, "词条一", "weibo")
    attach_term(conn, eid, "词条一", "zhihu")
    update_event_details(conn, eid, "事件标题", "摘要", 3)
    add_event_score(conn, eid, 60.0)

    board_html = client.get("/").text
    assert 'href="https://m.weibo.cn/search?containerid=xyz"' in board_html  # 徽章→原始资讯页
    assert 'href="https://www.zhihu.com/question/42"' in board_html

    detail_html = client.get(f"/events/{eid}").text
    assert 'href="https://www.zhihu.com/question/42"' in detail_html  # 词条→原始资讯页
    assert "zhihu.com/search" not in detail_html  # 不再落到搜索页


def test_board_badges_dedup_by_platform():
    """同平台多条词条只出一个徽章。"""
    client, conn = _client()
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
    update_event_details(conn, eid, "标题", "摘要", 3)
    add_event_score(conn, eid, 60.0)

    html = client.get("/").text
    assert html.count(">baidu↗</a>") == 1


def test_board_caps_to_candidate_pool():
    """板子只显示分数 Top-N（候选池）；池外小事件不露脸。"""
    client, conn = _client()
    for i in range(55):
        eid = create_event(conn, f"词条{i}", "weibo")
        update_event_details(conn, eid, f"事件标题{i:02d}", f"摘要{i}", 2)
        add_event_score(conn, eid, float(i))
    html = client.get("/").text
    assert "事件标题54" in html  # 最高分
    assert "事件标题05" in html  # 第 50 名（池内最后一名）
    assert "事件标题04" not in html  # 第 51 名，池外
    assert "事件标题00" not in html
