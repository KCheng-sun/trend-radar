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
            items = payload["data"]["trending"]["list"]
        except (ValueError, KeyError, TypeError):
            raise CollectorError(f"bilibili: unexpected payload shape: {response.text[:200]}") from None

        now = datetime.now()
        entries: list[RawEntry] = []
        for item in items:
            term = item.get("keyword")
            if not term:
                continue
            heat = item.get("heat_score")
            entries.append(
                RawEntry(
                    platform=self.platform,
                    term=str(term),
                    rank=len(entries) + 1,
                    heat=int(heat) if isinstance(heat, (int, float)) else None,
                    captured_at=now,
                )
            )
        if not entries:
            raise CollectorError("bilibili: no entries parsed")
        return entries


if __name__ == "__main__":  # spike 入口
    import httpx

    from trendradar.collectors.base import UA

    for e in BilibiliCollector(httpx.Client(headers={"User-Agent": UA})).collect():
        print(f"#{e.rank} {e.term}")
