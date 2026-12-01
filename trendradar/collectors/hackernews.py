"""Hacker News 首页榜采集（Algolia API，国内可能不可达→配置代理或停用）。"""

from trendradar.collectors.base import CollectorError
from trendradar.collectors.dev_base import BaseDevCollector
from trendradar.models import DevBoardItem

API_URL = "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30"


class HackerNewsCollector(BaseDevCollector):
    platform = "hackernews"

    def collect(self) -> list[DevBoardItem]:
        response = self.client.get(API_URL)
        try:
            payload = response.json()
            hits = payload["hits"]
            if not isinstance(hits, list):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            raise CollectorError(f"hackernews: unexpected payload: {response.text[:200]}") from None

        items: list[DevBoardItem] = []
        for hit in hits:
            title = hit.get("title")
            if not title:
                continue
            items.append(
                DevBoardItem(
                    platform=self.platform,
                    title=str(title),
                    rank=len(items) + 1,
                    url=str(hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}"),
                    extra=f"{hit.get('points', 0)} pts",
                )
            )
        if not items:
            raise CollectorError("hackernews: no items parsed")
        return items


if __name__ == "__main__":  # spike 入口
    import httpx

    for i in HackerNewsCollector(httpx.Client()).collect():
        print(f"#{i.rank} {i.title} ({i.extra}) {i.url}")
