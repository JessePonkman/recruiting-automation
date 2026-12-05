import pytest

from app.threshold import evaluate

DEFAULT_WEIGHTS = {"hard": 0.5, "soft": 0.2, "cultural": 0.3}


def config(*, threshold=65, hard_floor=50, weights=DEFAULT_WEIGHTS):
    return {"weights": weights, "hard_floor": hard_floor, "threshold": threshold}


def scores(hard, soft, cultural):
    return {"hard": hard, "soft": soft, "cultural": cultural}


@pytest.mark.parametrize(
    "case_scores, case_config, expected_weighted, expected_passed",
    [
        pytest.param(
            scores(72, 55, 60),
            config(threshold=65),
            65.0,
            True,
            id="exactly at threshold passes",
        ),
        pytest.param(
            scores(72, 55, 60),
            config(threshold=65.5),
            65.0,
            False,
            id="just below threshold fails",
        ),
        pytest.param(
            scores(40, 100, 100),
            config(threshold=65),
            70.0,
            False,
            id="high mean but hard below floor fails",
        ),
        pytest.param(
            scores(50, 100, 100),
            config(threshold=65),
            75.0,
            True,
            id="hard exactly at floor passes",
        ),
        pytest.param(
            scores(72, 55, None),
            config(threshold=67),
            47 / 0.7,
            True,
            id="null cultural renormalizes the other weights",
        ),
        pytest.param(
            scores(72, 55, None),
            config(threshold=68),
            47 / 0.7,
            False,
            id="null cultural renormalized mean still checked against threshold",
        ),
        pytest.param(
            scores(70, 0, 0),
            config(weights={"hard": 1, "soft": 0, "cultural": 0}),
            70.0,
            True,
            id="weights 1/0/0 equals hard only (soft and cultural ignored)",
        ),
        pytest.param(
            scores(70, 100, 100),
            config(weights={"hard": 1, "soft": 0, "cultural": 0}),
            70.0,
            True,
            id="weights 1/0/0 ignores soft and cultural when they are high",
        ),
        pytest.param(
            scores(72, 55, 60),
            {},
            65.0,
            True,
            id="empty config uses the default weights, floor and threshold",
        ),
    ],
)
def test_evaluate_returns_weighted_score_and_pass_flag(
    case_scores, case_config, expected_weighted, expected_passed
):
    weighted, passed = evaluate(case_scores, case_config)

    assert weighted == pytest.approx(expected_weighted, abs=1e-5)
    assert passed is expected_passed


def test_no_effective_weight_gives_no_score_and_fails():
    cultural_only = {"weights": {"hard": 0, "soft": 0, "cultural": 1}}

    assert evaluate(scores(72, 55, None), cultural_only) == (None, False)
