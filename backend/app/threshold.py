from app.routers.positions import ScoringConfig

PLANES = ("hard", "soft", "cultural")


def evaluate(scores: dict, config: dict) -> tuple[float | None, bool]:
    """Weighted mean of the scored planes and whether the application passes.

    A null plane (no values profile) drops its weight and the rest renormalize.
    Returns (None, False) when no weight is left to score with.
    """
    cfg = ScoringConfig.model_validate(config)
    weights = cfg.weights.model_dump()
    present = [(weights[p], scores[p]) for p in PLANES if scores[p] is not None]
    total = sum(weight for weight, _ in present)
    if total <= 0:
        return None, False
    # ponytail: round so a mean that is exactly the threshold is not lost to float noise
    weighted = round(sum(weight * score for weight, score in present) / total, 6)
    passed = weighted >= cfg.threshold and scores["hard"] >= cfg.hard_floor
    return weighted, passed
