import httpx
import respx

from trendradar.collectors import DEV_COLLECTORS, build_dev_collectors, run_dev_collectors
from trendradar.config import Settings

HN_URL = "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30"
V2EX_URL = "https://www.v2ex.com/api/topics/hot.json"
GITHUB_URL = "https://github.com/trending"

HN_FIXTURE = {
    "hits": [
        {"title": "Show HN: Project A", "url": "https://a.com", "points": 512},
        {"title": "Article B", "url": "https://b.com", "points": 300},
        {"title": "No url item", "points": 100, "objectID": "39284561"},
    ]
}

V2EX_FIXTURE = [
    {"title": "话题一", "url": "https://www.v2ex.com/t/1"},
    {"title": "话题二", "url": "https://www.v2ex.com/t/2"},
]

GITHUB_HTML = """
<div class="application-main">
  <article class="Box-row">
    <h2 class="h3 lh-condensed">
      <a href="/someuser/some-repo" data-view-component="true">someuser / some-repo</a>
    </h2>
    <p class="col-9 color-fg-muted my-1 pr-4">
      An awesome CLI tool for managing servers
    </p>
    <span class="d-inline-block float-sm-right">
      <svg class="octicon octicon-star"></svg>
      <span>1,234</span>
    </span>
  </article>
  <article class="Box-row">
    <h2 class="h3 lh-condensed">
      <a href="/another/repo2">another / repo2</a>
    </h2>
    <span class="d-inline-block float-sm-right"></span>
  </article>
</div>
"""


@respx.mock
def test_hackernews_parses_front_page():
    respx.get(HN_URL).respond(json=HN_FIXTURE)
    items = DEV_COLLECTORS["hackernews"](httpx.Client()).collect()
    assert [(i.title, i.rank, i.extra) for i in items] == [
        ("Show HN: Project A", 1, "512 pts"),
        ("Article B", 2, "300 pts"),
        ("No url item", 3, "100 pts"),
    ]
    assert items[0].url == "https://a.com"
    assert all(i.platform == "hackernews" for i in items)


@respx.mock
def test_hackernews_malformed_raises():
    respx.get(HN_URL).respond(json={"hits": None})
    try:
        DEV_COLLECTORS["hackernews"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


@respx.mock
def test_v2ex_parses_hot():
    respx.get(V2EX_URL).respond(json=V2EX_FIXTURE)
    items = DEV_COLLECTORS["v2ex"](httpx.Client()).collect()
    assert [(i.title, i.rank) for i in items] == [("话题一", 1), ("话题二", 2)]
    assert items[0].url == "https://www.v2ex.com/t/1"
    assert all(i.platform == "v2ex" for i in items)


@respx.mock
def test_v2ex_malformed_raises():
    respx.get(V2EX_URL).respond(json={"not": "a list"})
    try:
        DEV_COLLECTORS["v2ex"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


@respx.mock
def test_github_parses_trending():
    respx.get(GITHUB_URL).respond(html=GITHUB_HTML)
    items = DEV_COLLECTORS["github"](httpx.Client()).collect()
    assert [(i.title, i.rank) for i in items] == [
        ("someuser/some-repo", 1),
        ("another/repo2", 2),
    ]
    assert items[0].url == "https://github.com/someuser/some-repo"
    assert "1,234" in items[0].extra
    assert items[0].desc == "An awesome CLI tool for managing servers"
    assert items[1].extra == ""
    assert items[1].desc == ""  # 无描述


@respx.mock
def test_github_malformed_raises():
    respx.get(GITHUB_URL).respond(html="<html><body>no articles</body></html>")
    try:
        DEV_COLLECTORS["github"](httpx.Client()).collect()
        raise AssertionError("should raise CollectorError")
    except Exception as e:
        assert type(e).__name__ == "CollectorError"


class _DevOk:
    platform = "devok"

    def collect(self):
        from datetime import datetime

        from trendradar.models import DevBoardItem

        return [DevBoardItem(platform="devok", title="t", rank=1, url="u")]


class _DevFail:
    platform = "devfail"

    def collect(self):
        from trendradar.collectors.base import CollectorError

        raise CollectorError("boom")


def test_run_dev_collectors_isolates_failures():
    result = run_dev_collectors({"devok": _DevOk(), "devfail": _DevFail()})
    assert result["devfail"] is None
    assert result["devok"] is not None and len(result["devok"]) == 1


def test_build_dev_collectors_respects_enabled_sources():
    settings = Settings(enabled_sources="github, v2ex")
    collectors = build_dev_collectors(settings)
    assert set(collectors) == {"github", "v2ex"}


@respx.mock
def test_hackernews_no_url_falls_back_to_item_page():
    respx.get(HN_URL).respond(json=HN_FIXTURE)
    items = DEV_COLLECTORS["hackernews"](httpx.Client()).collect()
    assert items[2].url == "https://news.ycombinator.com/item?id=39284561"
