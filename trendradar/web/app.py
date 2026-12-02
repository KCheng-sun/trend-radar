"""Web 仪表盘：事件总榜 / 事件详情 / 开发者板块。"""

import sqlite3
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from trendradar.config import Settings
from trendradar.consensus.scoring import best_terms_by_platform, current_presence
from trendradar.consensus.translate import display_dev_board
from trendradar.links import board_url, search_url
from trendradar.store import (
    get_current_terms,
    get_current_urls,
    get_event,
    get_event_scores,
    get_event_terms,
    get_latest_scores,
    get_dev_board,
    list_active_events,
)
from trendradar.web.svg import curve_svg, sparkline_svg

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

SPARKLINE_POINTS = 24

PLATFORMS = ["weibo", "baidu", "zhihu", "bilibili", "douyin"]


def _check_token(settings: Settings, token: str | None, x_token: str | None) -> None:
    if not settings.dashboard_token:
        return
    supplied = token or x_token
    if supplied != settings.dashboard_token:
        raise HTTPException(status_code=401, detail="invalid token")


def create_app(settings: Settings, conn: sqlite3.Connection) -> FastAPI:
    app = FastAPI(title="热点雷达", docs_url=None, redoc_url=None)

    def _authorize(token: str | None, x_token: str | None) -> None:
        _check_token(settings, token, x_token)

    @app.get("/", response_class=HTMLResponse)
    async def board(
        request: Request,
        token: str | None = Query(default=None),
        x_token: str | None = Header(default=None),
    ):
        _authorize(token, x_token)
        current = get_current_terms(conn)
        urls = get_current_urls(conn)
        active = list_active_events(conn)
        scores = get_latest_scores(conn, [e.event_id for e in active])

        cards = []
        for event in active:
            event_terms = get_event_terms(conn, event.event_id)
            presence = current_presence(event_terms, current)
            best_terms = best_terms_by_platform(event_terms, current)
            pair = scores.get(event.event_id)
            latest, prev = pair if pair else (0.0, 0.0)
            trend = "↑" if latest > prev else ("↓" if latest < prev else "—")
            history = [s for _, s in get_event_scores(conn, event.event_id, limit=SPARKLINE_POINTS)]
            platforms = [
                {
                    "name": p,
                    "url": (urls.get((p, term)) if term else None)
                    or (search_url(p, term) if term else None)
                    or board_url(p)
                    or "#",
                }
                for p, term, _ in best_terms
            ]
            cards.append(
                {
                    "event_id": event.event_id,
                    "title": event.title,
                    "summary": event.summary or "（摘要待生成）",
                    "importance": event.importance,
                    "stars": "⭐" * event.importance if event.importance else "",
                    "platforms": platforms,
                    "trend": trend,
                    "score": latest,
                    "spark": sparkline_svg(history),
                }
            )
        cards.sort(key=lambda c: c["score"], reverse=True)
        cards = cards[: settings.candidate_pool_size]  # 与摘要候选池同口径，池外小事件不露脸
        return templates.TemplateResponse(
            request,
            "board.html",
            {"cards": cards, "board_links": {p: board_url(p) for p in PLATFORMS}, "has_token": bool(settings.dashboard_token)},
        )

    @app.get("/events/{event_id}", response_class=HTMLResponse)
    async def detail(
        request: Request,
        event_id: int,
        token: str | None = Query(default=None),
        x_token: str | None = Header(default=None),
    ):
        _authorize(token, x_token)
        event = get_event(conn, event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="event not found")
        history = [s for _, s in get_event_scores(conn, event_id)]
        urls = get_current_urls(conn)
        term_rows = [
            {
                "platform": t.platform,
                "term": t.term,
                "url": urls.get((t.platform, t.term)) or search_url(t.platform, t.term),
            }
            for t in get_event_terms(conn, event_id)
        ]
        return templates.TemplateResponse(
            request,
            "detail.html",
            {
                "event": event,
                "stars": "⭐" * event.importance if event.importance else "",
                "curve": curve_svg(history),
                "terms": term_rows,
            },
        )

    @app.get("/dev", response_class=HTMLResponse)
    async def dev(
        request: Request,
        token: str | None = Query(default=None),
        x_token: str | None = Header(default=None),
    ):
        _authorize(token, x_token)
        boards = display_dev_board(conn, get_dev_board(conn))
        return templates.TemplateResponse(request, "dev.html", {"boards": boards})

    return app
