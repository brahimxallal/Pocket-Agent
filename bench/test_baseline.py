"""Regression checks for the synthetic baseline report."""

from bench.baseline import benchmark, summarize


def test_summary_retains_failures_and_uses_nearest_rank_percentile():
    assert summarize([1, 2, 3, 4, 20]) == {"median": 3, "p95": 20, "n": 5}


def test_smoke_covers_each_profile_layout_and_records_outcomes():
    result = benchmark(repeats=1)
    cases = result["cases"]
    assert 15 <= len(cases) <= 30
    assert len({case["name"] for case in cases}) == len(cases)
    assert {(case["profile"], case["layout"]) for case in cases if case["name"].startswith("type-")} == {
        (profile, layout) for profile in ("robotic", "normal", "human") for layout in ("us", "fr")
    }
    for case in cases:
        assert case["wall_ms"]["n"] == 1
        assert case["successes"] == 1, case
        assert len(case["samples"]) == 1
    assert sum(sample["reasoning_model_calls"] for case in cases for sample in case["samples"]) == 0
