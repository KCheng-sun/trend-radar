"""V2EX 热门话题采集（公开 API）。"""

from trendradar.collectors.base import CollectorError
from trendradar.collectors.dev_base import BaseDevCollector
from trendradar.models import DevBoardItem

API_URL = "https://www.v2ex.com/api/topics/hot.json"


class V2exCollector(BaseDevCollector):
    platform = "v2ex"

    def collect(self) -> list[DevBoardItem]:
        response = self.client.get(API_URL)
        try:
            payload = response.json()
            if not isinstance(payload, list):
                raise TypeError
        except ValueError as e:
            raise CollectorError(f"v2ex: unexpected payload: {response.text[:200]}") from e
        except TypeError as e:
            raise CollectorError("v2ex: payload is not a list") from e

        items: list[DevBoardItem] = []
        for topic in payload:
            title = topic.get("title")
            if not title:
                continue
            items.append(
                DevBoardItem(
                    platform=self.platform,
                    title=str(title),
                    rank=len(items) + 1,
                    url=str(topic.get("url") or "https://www.v2ex.com"),
                    extra="",
                )
            )
        if not items:
            raise CollectorError("v2ex: no items parsed")
        return items


if __name__ == "__main__":  # spike 入口
    import httpx

    for i in V2exCollector(httpx.Client()).collect():
        print(f"#{i.rank} {i.title} {i.url}")
