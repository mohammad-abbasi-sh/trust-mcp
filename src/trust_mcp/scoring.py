"""Transparent trust scoring: base 50 + sum of signal effects, clamped 0-100.

The score is a summary of public signals, never a guarantee. Agents should
surface the signals and the recommendation to their user, especially in the
caution/risky bands.
"""
from __future__ import annotations

BASE_SCORE = 50

# (min_score, verdict, agent_recommendation)
_BANDS = (
    (75, "legit_likely", "proceed"),
    (58, "probably_ok", "proceed_with_caution"),
    (42, "caution", "ask_user_before_paying"),
    (28, "risky", "do_not_pay_without_user_confirmation"),
    (0, "likely_scam", "do_not_pay"),
)


def score_signals(signals: list[dict]) -> dict:
    score = max(0, min(100, BASE_SCORE + sum(int(s.get("effect", 0)) for s in signals)))
    verdict, recommendation = next(
        (v, r) for floor, v, r in _BANDS if score >= floor
    )
    positives = [s for s in signals if s.get("effect", 0) > 0]
    negatives = [s for s in signals if s.get("effect", 0) < 0]
    return {
        "score": score,
        "verdict": verdict,
        "agent_recommendation": recommendation,
        "positive_signals": len(positives),
        "negative_signals": len(negatives),
    }
