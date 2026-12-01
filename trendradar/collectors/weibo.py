"""微博实时热搜榜采集器（含新浪访客系统 Cookie 流程）。"""

import json
import random
import re
from datetime import datetime

from trendradar.collectors.base import BaseCollector, CollectorError
from trendradar.models import RawEntry

API_URL = (
    "https://m.weibo.cn/api/container/getIndex"
    "?containerid=106003type%3D25%26t%3D3%26filter_type%3Drealtimehot"
)
GENVISITOR_URL = "https://visitor.passport.weibo.cn/visitor/genvisitor"
INCARNATE_URL = "https://visitor.passport.weibo.cn/visitor/visitor"


class WeiboCollector(BaseCollector):
    platform = "weibo"

    def collect(self) -> list[RawEntry]:
        response = self.client.get(API_URL)
        if response.status_code != 200 or not response.text.lstrip().startswith("{"):
            # 302 到访客系统 → 换取访客 Cookie 后重试一次
            self._visitor_auth()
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

    def _visitor_auth(self) -> None:
        """新浪访客系统：genvisitor 换 tid → incarnate 换 SUB Cookie（失败则静默，交由解析报错）。"""
        try:
            r1 = self.client.post(
                GENVISITOR_URL,
                data={
                    "cb": "gen_callback",
                    "fp": json.dumps({"os": "2", "browser": "Chrome124", "fonts": "false", "plugins": ""}),
                },
            )
            m = re.search(r'"tid":"([^"]+)"', r1.text)
            if not m:
                return
            tid = m.group(1)
            self.client.get(
                INCARNATE_URL,
                params={
                    "a": "incarnate",
                    "t": tid,
                    "w": "2",
                    "c": "095",
                    "gc": "",
                    "cb": "cross_domain",
                    "from": "weibo",
                    "entry": "sinawap",
                    "_rand": str(random.random()),
                },
            )
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":  # spike 入口：python -m trendradar.collectors.weibo
    import httpx

    from trendradar.collectors.base import UA

    for e in WeiboCollector(httpx.Client(headers={"User-Agent": UA})).collect():
        print(f"#{e.rank} {e.term} (heat={e.heat})")
