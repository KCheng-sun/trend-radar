"""GitHub trending 仓库榜采集（HTML 解析，无官方 API）。"""

from bs4 import BeautifulSoup

from trendradar.collectors.base import CollectorError
from trendradar.collectors.dev_base import BaseDevCollector
from trendradar.models import DevBoardItem

PAGE_URL = "https://github.com/trending"


class GithubTrendingCollector(BaseDevCollector):
    platform = "github"

    def collect(self) -> list[DevBoardItem]:
        response = self.client.get(PAGE_URL)
        soup = BeautifulSoup(response.text, "html.parser")
        articles = soup.select("article.Box-row")
        if not articles:
            raise CollectorError(f"github: no trending rows parsed: {response.text[:200]}")

        items: list[DevBoardItem] = []
        for article in articles:
            link = article.select_one("h2 a")
            href = (link.get("href") or "").strip() if link else ""
            if not href.startswith("/"):
                continue
            repo = href.lstrip("/")
            star_text = ""
            star_span = article.select_one("span.d-inline-block.float-sm-right")
            if star_span:
                star_text = star_span.get_text(" ", strip=True)
            desc_p = article.select_one("p")
            desc = desc_p.get_text(" ", strip=True) if desc_p else ""
            items.append(
                DevBoardItem(
                    platform=self.platform,
                    title=repo,
                    rank=len(items) + 1,
                    url=f"https://github.com{href}",
                    extra=star_text,
                    desc=desc,
                )
            )
        if not items:
            raise CollectorError("github: no repo links parsed")
        return items


if __name__ == "__main__":  # spike 入口
    import httpx

    for i in GithubTrendingCollector(httpx.Client()).collect():
        print(f"#{i.rank} {i.title} ★{i.extra} {i.url}\n    {i.desc}")
