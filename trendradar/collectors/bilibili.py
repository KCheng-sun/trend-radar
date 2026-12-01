"""B站热搜（搜索方块榜）采集器。"""

from datetime import datetime

from trendradar.collectors.base import BaseCollector, CollectorError
from trendradar.models import RawEntry

API_URL = "https://api.bilibili.com/x/web-interface/search/square?limit=30"


class BilibiliCollector(BaseCollector):
    platform = "bilibili"

    def collect(self) -> list[RawEntry]:
        response = self.client.get(API_URL)
        try:
            payload = response.json()
            items = payload["data"]["list"]
        except (ValueError, KeyError, TypeError):
            raise CollectorError(f"bilibili: unexpected payload shape: {response.text[:200]}") from None

        now = datetime.now()
        entries: list[RawEntry] = []
        for item in items:
            term = item.get("keyword")
            if not term:
                continue
            position = item.get("position")
            entries.append(
                RawEntry(
                    platform=self.platform,
                    term=str(term),
                    rank=int(position) if isinstance(position, int) and position > 0 else len(entries) + 1,
                    heat=None,
                    captured_at=now,
                )
            )
        if not entries:
            raise CollectorError("bilibili: no entries parsed")
        return entries


if __name__ == "__main__":  # spike 入口
    import httpx

    for e in BilibiliCollector(httpx.Client()).collect():
        print(f"#{e.rank} {e.term}")
