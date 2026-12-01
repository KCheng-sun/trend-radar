"""知乎热榜采集器。"""

import re
from datetime import datetime

from trendradar.collectors.base import BaseCollector, CollectorError
from trendradar.models import RawEntry

API_URL = "https://api.zhihu.com/topstory/hot-list?limit=50"

_NUM = re.compile(r"(\d+(?:\.\d+)?)")


class ZhihuCollector(BaseCollector):
    platform = "zhihu"

    def collect(self) -> list[RawEntry]:
        response = self.client.get(API_URL)
        try:
            payload = response.json()
            data = payload["data"]
            if not isinstance(data, list):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            raise CollectorError(f"zhihu: unexpected payload shape: {response.text[:200]}") from None

        now = datetime.now()
        entries: list[RawEntry] = []
        for item in data:
            target = item.get("target") or {}
            term = target.get("title")
            if not term:
                continue
            heat = self._parse_heat(item.get("detail_text", ""))
            entries.append(
                RawEntry(
                    platform=self.platform,
                    term=str(term),
                    rank=len(entries) + 1,
                    heat=heat,
                    captured_at=now,
                    url=self._target_url(target),
                )
            )
        if not entries:
            raise CollectorError("zhihu: no entries parsed")
        return entries

    @staticmethod
    def _parse_heat(text: str) -> int | None:
        match = _NUM.search(str(text))
        return int(float(match.group(1))) if match else None

    @staticmethod
    def _target_url(target: dict) -> str | None:
        """知乎 api 返回的 target.url 转人类可访问页面。"""
        url = str(target.get("url") or "").strip()
        if url.startswith("https://api.zhihu.com/questions/"):
            return "https://www.zhihu.com/question/" + url.rsplit("/", 1)[-1]
        if url.startswith("http"):
            return url
        tid = target.get("id")
        return f"https://www.zhihu.com/question/{tid}" if tid else None


if __name__ == "__main__":  # spike 入口
    import httpx

    from trendradar.collectors.base import UA

    for e in ZhihuCollector(httpx.Client(headers={"User-Agent": UA})).collect():
        print(f"#{e.rank} {e.term} (heat={e.heat})")
