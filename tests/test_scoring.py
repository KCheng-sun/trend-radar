from trendradar.consensus.scoring import (
    MIN_CONSENSUS_PLATFORMS,
    ScoringWeights,
    compute_score,
    current_presence,
)
from trendradar.models import EventTerm

W = ScoringWeights(w_platform=10.0, w_rank=50.0, w_velocity=1.0)


def test_min_consensus_platforms_constant():
    assert MIN_CONSENSUS_PLATFORMS == 3


def test_single_platform():
    # coverage 10*1 + rank 50/1 = 60，无 prev → velocity 0
    assert compute_score([("weibo", 1)], None, W) == 60.0


def test_two_platforms():
    # coverage 10*2 + rank 50*(1/1 + 1/5) = 20 + 60 = 80
    assert compute_score([("weibo", 1), ("zhihu", 5)], None, W) == 80.0


def test_rising_velocity():
    # rank 10→1：cur_rank_score(50) − prev_rank_score(5) = +45 → 60+45=105
    assert compute_score([("weibo", 1)], [("weibo", 10)], W) == 105.0


def test_falling_clamps_zero():
    # rank 1→50：10 + 50/50 + (1 − 50) = −38 → clamp 0
    assert compute_score([("weibo", 50)], [("weibo", 1)], W) == 0.0


def test_current_presence_filters():
    terms = [
        EventTerm(event_id=1, term="事件A", platform="weibo"),
        EventTerm(event_id=1, term="事件A官宣", platform="zhihu"),
        EventTerm(event_id=1, term="已掉榜词", platform="weibo"),  # 不在当前 weibo 榜
    ]
    current = {
        "weibo": [("事件A", 3), ("别人的词", 9)],
        "zhihu": [("事件A官宣", 1)],
    }
    # 只有 (term, platform) 都命中才计入；rank 取当前榜单值
    assert current_presence(terms, current) == [("weibo", 3), ("zhihu", 1)]
