"""抖音热点榜采集器（spike 把关：真实接口可能风控，可用 enabled_sources 停用）。"""

from datetime import datetime

from trendradar.collectors.base import BaseCollector, CollectorError
from trendradar.models import RawEntry

API_URL = (
    "https://www.douyin.com/aweme/v1/web/hot/search/list/"
    "?device_platform=webapp&aid=6383&channel=channel_pc_web&source=6393"
    "&pc_client_type=1&version_code=170034&version_type=0&cookie_enabled=true"
    "&screen_width=1920&screen_height=1080&browser_language=zh-CN"
    "&browser_platform=Win32&browser_name=Chrome&browser_version=124.0.0.0"
)

REQUEST_HEADERS = {"Referer": "https://www.douyin.com/hot"}


class DouyinCollector(BaseCollector):
    platform = "douyin"

    def collect(self) -> list[RawEntry]:
        response = self.client.get(API_URL, headers=REQUEST_HEADERS)
        try:
            payload = response.json()
            word_list = payload["data"]["word_list"]
            if not isinstance(word_list, list):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            raise CollectorError(f"douyin: unexpected payload shape: {response.text[:200]}") from None

        now = datetime.now()
        entries: list[RawEntry] = []
        for item in word_list:
            term = item.get("word")
            if not term:
                continue
            position = item.get("position")
            heat = item.get("hot_value")
            sentence_id = item.get("sentence_id")
            entries.append(
                RawEntry(
                    platform=self.platform,
                    term=str(term),
                    rank=int(position) if isinstance(position, int) and position > 0 else len(entries) + 1,
                    heat=int(heat) if isinstance(heat, (int, float)) else None,
                    captured_at=now,
                    # 官方热点详情页：话题视频流聚合，优于搜索页
                    url=f"https://www.douyin.com/hot/{sentence_id}" if sentence_id else None,
                )
            )
        if not entries:
            raise CollectorError("douyin: no entries parsed")
        return entries


if __name__ == "__main__":  # spike 入口
    import httpx

    for e in DouyinCollector(httpx.Client()).collect():
        print(f"#{e.rank} {e.term} (heat={e.heat})")
