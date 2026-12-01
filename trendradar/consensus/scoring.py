"""共识评分：纯函数，公式与权重钉死于计划（经 Task 8 裁决修正 velocity 符号）。"""

from trendradar.models import EventTerm

# 规格 §7：≥3 源同时上榜共识才成立（早报与候选池过滤用；仪表盘不受限）
MIN_CONSENSUS_PLATFORMS = 3


class ScoringWeights:
    def __init__(self, w_platform: float, w_rank: float, w_velocity: float):
        self.w_platform = w_platform
        self.w_rank = w_rank
        self.w_velocity = w_velocity


def _rank_score(occurrences: list[tuple[str, int]], w_rank: float) -> float:
    return sum(w_rank / rank for _, rank in occurrences)


def best_terms_by_platform(
    event_terms: list[EventTerm],
    current: dict[str, list[tuple[str, int]]],
) -> list[tuple[str, str, int]]:
    """事件词条命中当前榜单 → 每平台保留排名最靠前的一条 (platform, term, rank)。

用于展示层（徽章去重、取最突出词条的原文链接）；评分仍用 current_presence。"""
    board_lookup = {
        platform: dict(terms) for platform, terms in current.items()
    }
    best: dict[str, tuple[str, str, int]] = {}
    for et in event_terms:
        rank = board_lookup.get(et.platform, {}).get(et.term)
        if rank is None:
            continue
        if et.platform not in best or rank < best[et.platform][2]:
            best[et.platform] = (et.platform, et.term, rank)
    return list(best.values())


def compute_score(
    occurrences: list[tuple[str, int]],
    prev_occurrences: list[tuple[str, int]] | None,
    w: ScoringWeights,
) -> float:
    """score = coverage + rank_score + velocity，下限 0。

    velocity = (cur_rank_score − prev_rank_score) × w_velocity：
    排名上升（rank 数字变小）为正——上升加分，符合规格 §8.2。
    """
    coverage = w.w_platform * len({platform for platform, _ in occurrences})
    rank_score = _rank_score(occurrences, w.w_rank)
    if prev_occurrences is None:
        velocity = 0.0
    else:
        velocity = (rank_score - _rank_score(prev_occurrences, w.w_rank)) * w.w_velocity
    return max(0.0, coverage + rank_score + velocity)


def current_presence(
    event_terms: list[EventTerm],
    current: dict[str, list[tuple[str, int]]],
) -> list[tuple[str, int]]:
    """事件词条命中当前榜单 → (platform, rank) 列表。

    只有 (term, platform) 同时命中才计入；rank 取该平台当前榜单的排名。
    """
    board_lookup = {
        platform: dict(terms) for platform, terms in current.items()
    }
    presence: list[tuple[str, int]] = []
    for et in event_terms:
        rank = board_lookup.get(et.platform, {}).get(et.term)
        if rank is not None:
            presence.append((et.platform, rank))
    return presence
