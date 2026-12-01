"""微博实时热搜榜采集器。"""

from datetime import datetime

from trendradar.collectors.base import BaseCollector, CollectorError
from trendradar.models import RawEntry

API_URL = (
    "https://m.weibo.cn/api/container/getIndex"
    "?containerid=106003type%3D25%26t%3D3%26filter_type%3Drealtimehot"
)


class WeiboCollector(BaseCollector):
    platform = "weibo"

    def collect(self) -> list[RawEntry]:
        response = self.client.get(API_URL)
        try:
            payload = response.json()
            card_group = payload["data"]["cards"][0]["card_group"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise CollectorError(f"weibo: unexpected payload shape: {response.text[:200]}") from None

        now = datetime.now()
        entries: list[RawEntry] = []
        for item in card_group:
            term = item.get("desc")
            if not term:
                continue
            heat = item.get("desc_extr")
            scheme = item.get("scheme")
            entries.append(
                RawEntry(
                    platform=self.platform,
                    term=str(term),
                    rank=len(entries) + 1,
                    heat=int(heat) if isinstance(heat, (int, float)) else None,
                    captured_at=now,
                    url=scheme if isinstance(scheme, str) and scheme.startswith("http") else None,
                )
            )
        if not entries:
            raise CollectorError("weibo: no entries parsed")
        return entries


if __name__ == "__main__":  # spike 入口：python -m trendradar.collectors.weibo
    import httpx

    for e in WeiboCollector(httpx.Client()).collect():
        print(f"#{e.rank} {e.term} (heat={e.heat})")
