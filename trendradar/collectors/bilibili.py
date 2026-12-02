"""B站热搜（搜索方块榜）采集器。"""

import time
from datetime import datetime

from trendradar.collectors.base import BaseCollector, CollectorError
from trendradar.models import RawEntry

API_URL = "https://api.bilibili.com/x/web-interface/search/square?limit=30"
SEARCH_URL = "https://api.bilibili.com/x/web-interface/search/all/v2"
SEARCH_DELAY_S = 0.3  # 无 cookie 连续搜索的礼貌间隔，降低频控风险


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

        # 二跳：每个热词取搜索结果 top 视频的内容页（失败降级 None → 渲染层兜底搜索页）
        for index, entry in enumerate(entries):
            if index:
                time.sleep(SEARCH_DELAY_S)
            entry.url = self._top_video_url(entry.term)
        return entries

    def _top_video_url(self, term: str) -> str | None:
        try:
            response = self.client.get(
                SEARCH_URL,
                params={"keyword": term},
                headers={"Referer": "https://search.bilibili.com/"},
            )
            blocks = response.json()["data"]["result"]
        except Exception:  # noqa: BLE001  频控/风控不影响榜单采集
            return None
        for block in blocks:
            if block.get("result_type") != "video":
                continue
            for video in block.get("data") or []:
                bvid = video.get("bvid")
                if bvid:
                    return f"https://www.bilibili.com/video/{bvid}"
                arcurl = video.get("arcurl")
                if arcurl:
                    return str(arcurl)
        return None


if __name__ == "__main__":  # spike 入口
    import httpx

    from trendradar.collectors.base import UA

    for e in BilibiliCollector(httpx.Client(headers={"User-Agent": UA})).collect():
        print(f"#{e.rank} {e.term}")
