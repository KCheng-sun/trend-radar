"""早报构建：从事件库中选出今日最值得知道的内容。"""

from datetime import datetime, timedelta

from jinja2 import Environment

from trendradar.consensus.scoring import MIN_CONSENSUS_PLATFORMS, best_terms_by_platform, current_presence
from trendradar.consensus.translate import display_dev_board
from trendradar.links import PLATFORM_BOARD, search_url
from trendradar.models import DevBoardItem
from trendradar.store import (
    get_current_terms,
    get_current_urls,
    get_dev_board,
    get_event_terms,
    get_latest_scores,
    list_active_events,
    list_events_by_status,
)

RISING_WINDOW = timedelta(hours=24)
COOLING_WINDOW = timedelta(hours=48)
RISING_TOP_N = 5
COOLING_TOP_N = 5

_env = Environment(autoescape=True)


class DigestEvent:
    def __init__(
        self,
        event_id: int,
        title: str,
        summary: str,
        importance: int,
        platforms: list[str],
        trend: str,
    ):
        self.event_id = event_id
        self.title = title
        self.summary = summary
        self.importance = importance
        self.platforms = platforms
        self.trend = trend


class Digest:
    def __init__(
        self,
        top_events: list[DigestEvent],
        rising: list[str],
        cooling: list[str],
        dev_boards: dict[str, list[DevBoardItem]],
    ):
        self.top_events = top_events
        self.rising = rising
        self.cooling = cooling
        self.dev_boards = dev_boards


def _trend(latest: float, prev: float) -> str:
    if latest > prev:
        return "↑"
    if latest < prev:
        return "↓"
    return "—"


def build_digest(conn, top_n: int = 5) -> Digest | None:
    now = datetime.now()
    current = get_current_terms(conn)
    urls = get_current_urls(conn)
    active = list_active_events(conn)
    scores = get_latest_scores(conn, [e.event_id for e in active])

    top_events: list[DigestEvent] = []
    for event in active:
        if not event.summary:
            continue
        event_terms = get_event_terms(conn, event.event_id)
        presence = current_presence(event_terms, current)
        if len({p for p, _ in presence}) < MIN_CONSENSUS_PLATFORMS:
            continue
        latest_pair = scores.get(event.event_id)
        if latest_pair is None:
            continue
        latest, prev = latest_pair
        best_terms = best_terms_by_platform(event_terms, current)
        platforms = [
            (
                p,
                (urls.get((p, term)) if term else None)
                or (search_url(p, term) if term else None)
                or PLATFORM_BOARD.get(p)
                or "#",
            )
            for p, term, _ in best_terms
        ]
        top_events.append(
            DigestEvent(
                event_id=event.event_id,
                title=event.title,
                summary=event.summary,
                importance=event.importance,
                platforms=platforms,
                trend=_trend(latest, prev),
            )
        )
    top_events.sort(key=lambda e: (-e.importance, -_latest_of(scores, e.event_id)))
    top_events = top_events[:top_n]

    def _latest(e):
        pair = scores.get(e.event_id)
        return pair[0] if pair else 0.0

    rising = [
        e.title
        for e in sorted(
            (e for e in active if now - e.first_seen_at <= RISING_WINDOW),
            key=_latest,
            reverse=True,
        )[:RISING_TOP_N]
    ]
    cooling_events = [
        e for e in list_events_by_status(conn, "cooling")
        if now - e.last_seen_at <= COOLING_WINDOW
    ]
    cooling = [
        e.title
        for e in sorted(cooling_events, key=_latest, reverse=True)[:COOLING_TOP_N]
    ]
    dev_boards = display_dev_board(conn, get_dev_board(conn))

    if not top_events and not dev_boards:
        return None
    return Digest(top_events=top_events, rising=rising, cooling=cooling, dev_boards=dev_boards)


def _latest_of(scores: dict, event_id: int) -> float:
    pair = scores.get(event_id)
    return pair[0] if pair else 0.0


DIGEST_TEMPLATE = """
<h2>热点早报 · {{ date }}</h2>
{% if top_events %}
<h3>最值得知道的 {{ top_events|length }} 件事</h3>
<ol>
  {% for e in top_events %}
  <li>
    <b>{{ e.title }}</b> {{ "⭐" * e.importance }} {{ e.trend }}<br/>
    {{ e.summary }}<br/>
    <small>来源：{% for p, url in e.platforms %}<a href="{{ url }}">{{ p }}↗</a>{% if not loop.last %} · {% endif %}{% endfor %}</small>
  </li>
  {% endfor %}
</ol>
{% endif %}
{% if rising %}
<h3>新上榜</h3>
<ul>{% for t in rising %}<li>{{ t }}</li>{% endfor %}</ul>
{% endif %}
{% if cooling %}
<h3>降温中</h3>
<ul>{% for t in cooling %}<li>{{ t }}</li>{% endfor %}</ul>
{% endif %}
{% for platform, items in dev_boards.items() %}
<h3>{{ platform }} 榜</h3>
<ol>
  {% for i in items[:10] %}
  <li><a href="{{ i.url }}">{{ i.title }}</a>{% if i.extra %}（{{ i.extra }}）{% endif %}</li>
  {% endfor %}
</ol>
{% endfor %}
<p style="color:#888">—— 热点雷达 · 共识来自多平台热榜，无个性化推荐</p>
"""


def render_digest_html(digest: Digest, date: datetime) -> str:
    template = _env.from_string(DIGEST_TEMPLATE)
    return template.render(
        date=date.strftime("%Y-%m-%d"),
        top_events=digest.top_events,
        rising=digest.rising,
        cooling=digest.cooling,
        dev_boards=digest.dev_boards,
        board_links=PLATFORM_BOARD,
    )
