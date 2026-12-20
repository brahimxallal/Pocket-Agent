"""Reproducible synthetic-only Holo benchmark; never connects to KVM hardware.

Run each profile sequentially after stopping only the verified previous Holo
process. This command verifies/starts the requested local profile via its launcher.
It does not stop processes and cannot select a non-loopback inference endpoint.
"""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
GENERATOR_ROOT = Path.home() / 'herdr-work/public/grounding-bench'
sys.path.insert(0, str(ROOT))

from agent_kit.grounding_client import GroundingClient, GroundingConfig, GroundingError  # noqa: E402


def measure_cases(cases, dataset_root, client, score_case, *, clock=time.perf_counter,
                  progress=None):
    """Keep every outcome, with no retries and independent image-change timings."""
    results, changed, same = [], [], []
    previous_image = None
    png = None
    for index, case in enumerate(cases):
        image_changed = case.image != previous_image
        if image_changed:
            png = case.read_png_bytes(dataset_root)
        started = clock()
        status, error, prediction = 'ok', None, None
        try:
            point = client.ground(image_png=png, target=case.description,
                                  original_width=case.width, original_height=case.height)
            prediction = (point.x, point.y)
        except GroundingError as exc:
            status = 'timeout' if exc.code == 'grounding_timeout' else 'error'
            error = exc.code
        except Exception as exc:
            status, error = 'error', type(exc).__name__
        elapsed = (clock() - started) * 1000
        results.append(score_case(case, prediction, elapsed, status=status, error=error))
        (changed if image_changed else same).append(elapsed)
        previous_image = case.image
        if progress is not None:
            progress(index + 1, len(cases), elapsed)
    return results, {
        'first_request_ms': results[0].latency_ms if results else None,
        'changed_image_ms': changed, 'same_image_ms': same,
        'changed_image_median_ms': statistics.median(changed) if changed else None,
        'same_image_median_ms': statistics.median(same) if same else None,
    }


def compare_profiles(baseline, candidate):
    """Predeclared conservative gate; repeat and holdout are separate runs."""
    base_cases, new_cases = baseline['cases'], candidate['cases']
    if (baseline['dataset_sha256'] != candidate['dataset_sha256']
            or len(base_cases) != len(new_cases)):
        raise ValueError('Profiles must use the identical dataset and case order')
    lost = [i for i, (old, new) in enumerate(zip(base_cases, new_cases))
            if old['hit'] and not new['hit']]
    baseline_hits = sum(case['hit'] for case in base_cases)
    candidate_hits = sum(case['hit'] for case in new_cases)
    failures = sum(case['status'] != 'ok' for case in new_cases)
    old_latency = statistics.median(baseline['timing']['changed_image_ms'])
    new_latency = statistics.median(candidate['timing']['changed_image_ms'])
    reduction = 1 - new_latency / old_latency
    return {'eligible': (not lost and candidate_hits >= max(53, baseline_hits)
                         and failures == 0 and new_latency <= old_latency * .8),
            'baseline_hits': baseline_hits, 'candidate_hits': candidate_hits,
            'lost_baseline_hits': lost, 'failures': failures,
            'changed_image_reduction': reduction}


def verify_profile(tokens):
    launcher = str(ROOT / 'wireless_kvm/start-holo.ps1').replace("'", "''")
    command = f"& '{launcher}' -ImageTokens {tokens} | ConvertTo-Json -Compress"
    result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, text=True, timeout=65)
    if result.returncode:
        raise RuntimeError('Expected local model profile is not ready; no benchmark run')
    profile = json.loads(result.stdout)
    if not profile.get('ready') or profile.get('image_tokens') != tokens:
        raise RuntimeError('Expected local model profile was not verified')
    return profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image-tokens', type=int, choices=(256, 512, 768, 1024), required=True)
    parser.add_argument('--seed', choices=('20261111', '20261112'), default='20261111')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(GENERATOR_ROOT))
    from grounding_bench.dataset import generate_dataset
    from grounding_bench.scorer import score_case, summarize
    import PIL

    source_hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                     for name in ('agent_kit/grounding_client.py', 'agent_kit/perception.py',
                                  'tests/benchmark_holo_profiles.py')}
    profile = verify_profile(args.image_tokens)
    client = GroundingClient(GroundingConfig(
        endpoint_url='http://127.0.0.1:8080/v1/chat/completions',
        model='holo2-4b-local', model_family='holo2', timeout=20))

    def progress(done, count, elapsed):
        if done % 4 == 0:
            print(json.dumps({'completed': done, 'count': count,
                              'last_request_ms': round(elapsed, 2)}), flush=True)

    with tempfile.TemporaryDirectory(prefix='localkvm-holo-synthetic-') as directory:
        dataset_root = Path(directory)
        cases = generate_dataset(dataset_root, num_cases=60, seed=args.seed, targets_per_screen=4)
        digest = hashlib.sha256((dataset_root / 'manifest.jsonl').read_bytes())
        image_hashes = {}
        for name in dict.fromkeys(case.image for case in cases):
            image_hashes[name] = hashlib.sha256((dataset_root / name).read_bytes()).hexdigest()
            digest.update(bytes.fromhex(image_hashes[name]))
        started_utc = datetime.now(timezone.utc).isoformat()
        results, timing = measure_cases(cases, dataset_root, client, score_case, progress=progress)
        report = summarize(results)
        report.update(synthetic_only=True, seed=args.seed, dataset_sha256=digest.hexdigest(),
                      image_sha256=image_hashes, cases=[asdict(result) for result in results],
                      timing=timing, profile=profile, started_utc=started_utc,
                      python=platform.python_version(), pillow=PIL.__version__,
                      source_sha256=source_hashes,
                      generator_sources_sha256={name: hashlib.sha256(
                          (GENERATOR_ROOT / 'grounding_bench' / name).read_bytes()).hexdigest()
                          for name in ('generator.py', 'dataset.py', 'scorer.py')})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'image_tokens': args.image_tokens, 'seed': args.seed,
                      'overall': report['overall'], 'timing': {
                          name: value for name, value in timing.items() if not isinstance(value, list)}}),
          flush=True)


if __name__ == '__main__':
    main()
