"""百度实时热搜榜采集器。"""

from datetime import datetime

from trendradar.collectors.base import BaseCollector, CollectorError
from trendradar.models import RawEntry

API_URL = "https://top.baidu.com/api/board?platform=pc&tab=realtime"


class BaiduCollector(BaseCollector):
    platform = "baidu"

    def collect(self) -> list[RawEntry]:
        response = self.client.get(API_URL)
        try:
            payload = response.json()
            card = payload["data"]["cards"][0]
            items = list(card.get("topContent") or []) + list(card.get("content") or [])
        except (ValueError, KeyError, IndexError, TypeError):
            raise CollectorError(f"baidu: unexpected payload shape: {response.text[:200]}") from None

        now = datetime.now()
        entries: list[RawEntry] = []
        for item in items:
            term = item.get("word")
            if not term:
                continue
            heat = item.get("hotScore")
            item_url = item.get("url")
            entries.append(
                RawEntry(
                    platform=self.platform,
                    term=str(term),
                    rank=len(entries) + 1,
                    heat=int(heat) if isinstance(heat, (int, float)) or (isinstance(heat, str) and heat.isdigit()) else None,
                    captured_at=now,
                    url=str(item_url) if isinstance(item_url, str) and item_url.startswith("http") else None,
                )
            )
        if not entries:
            raise CollectorError("baidu: no entries parsed")
        return entries


if __name__ == "__main__":  # spike 入口
    import httpx

    from trendradar.collectors.base import UA

    for e in BaiduCollector(httpx.Client(headers={"User-Agent": UA})).collect():
        print(f"#{e.rank} {e.term} (heat={e.heat})")
