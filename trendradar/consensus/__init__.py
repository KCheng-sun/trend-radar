"""共识层：评分与事件归并。"""

from trendradar.consensus.scoring import (
    MIN_CONSENSUS_PLATFORMS,
    ScoringWeights,
    compute_score,
    current_presence,
)
