"""Synthetic benchmark accounting and conservative profile selection."""
from types import SimpleNamespace

from agent_kit.grounding_client import GroundingError


def test_benchmark_keeps_failures_and_separates_changed_images():
    from benchmark_holo_profiles import measure_cases

    cases = [SimpleNamespace(image=image, width=100, height=100, description='synthetic',
                             read_png_bytes=lambda root: b'synthetic')
             for image in ('a.png', 'a.png', 'b.png')]
    outcomes = iter([SimpleNamespace(x=1, y=2), GroundingError('grounding_timeout'),
                     GroundingError('grounding_invalid_response')])
    calls = []

    def ground(**kwargs):
        calls.append(kwargs)
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    def score(case, prediction, latency_ms, **kwargs):
        return SimpleNamespace(image=case.image, prediction=prediction,
                               latency_ms=latency_ms, status=kwargs.get('status', 'ok'))

    clock = iter([0, 1, 2, 2.5, 3, 5])
    results, timing = measure_cases(cases, '.', SimpleNamespace(ground=ground), score,
                                    clock=lambda: next(clock))
    assert len(calls) == 3  # No timeout replay or omitted failure.
    assert [r.status for r in results] == ['ok', 'timeout', 'error']
    assert results[0].prediction == (1, 2)
    assert timing['first_request_ms'] == 1000
    assert timing['changed_image_ms'] == [1000, 2000]
    assert timing['same_image_ms'] == [500]


def test_profile_gate_rejects_regression_even_if_total_hits_improve():
    from benchmark_holo_profiles import compare_profiles

    baseline = report([True] * 53 + [False] * 7, 1000)
    candidate = report([False] + [True] * 54 + [False] * 5, 500)
    decision = compare_profiles(baseline, candidate)
    assert decision['eligible'] is False
    assert decision['lost_baseline_hits'] == [0]


def test_profile_gate_requires_accuracy_latency_and_no_errors():
    from benchmark_holo_profiles import compare_profiles

    baseline = report([True] * 53 + [False] * 7, 1000)
    candidate = report([True] * 53 + [False] * 7, 800)
    assert compare_profiles(baseline, candidate)['eligible'] is True
    candidate['timing']['changed_image_ms'] = [810]
    assert compare_profiles(baseline, candidate)['eligible'] is False
    candidate['timing']['changed_image_ms'] = [790]
    candidate['cases'][0]['status'] = 'timeout'
    assert compare_profiles(baseline, candidate)['eligible'] is False


def test_profile_gate_requires_identical_dataset_and_order():
    import pytest
    from benchmark_holo_profiles import compare_profiles

    baseline = report([True] * 60, 1000)
    candidate = report([True] * 60, 500)
    candidate['dataset_sha256'] = 'other'
    with pytest.raises(ValueError, match='dataset'):
        compare_profiles(baseline, candidate)


def report(hits, changed_ms):
    return {'dataset_sha256': 'synthetic',
            'cases': [{'hit': hit, 'status': 'ok'} for hit in hits],
            'timing': {'changed_image_ms': [changed_ms]}}
