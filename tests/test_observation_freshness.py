"""No hardware or files: known-stale frames must never authorize coordinates."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from kvm.observations import Observations


def frame(freshness="unknown", at=100.0):
    return SimpleNamespace(roi=None, image_w=640, image_h=360, screen_w=1920,
                           screen_h=1080, at=at, metadata={"freshness": freshness})


def test_known_stale_observation_is_rejected():
    observations = Observations()
    with patch("kvm.observations.time.monotonic", return_value=100.0):
        shot = observations.add(frame("stale"), "capture", "control")
        with pytest.raises(ValueError, match="stale"):
            observations.get(shot.id, "capture", "control")


def test_observation_age_starts_at_relay_receipt_not_reexport():
    observations = Observations(ttl=30)
    with patch("kvm.observations.time.monotonic", return_value=131.0):
        shot = observations.add(frame(), "capture", "control")
        with pytest.raises(ValueError, match="expired"):
            observations.get(shot.id, "capture", "control")


def test_source_age_keeps_advancing_while_an_observation_is_held():
    observations = Observations()
    source = frame("fresh")
    source.metadata["source_age_ms"] = 2900
    with patch("kvm.observations.time.monotonic", return_value=100.0):
        shot = observations.add(source, "capture", "control")
        observations.get(shot.id, "capture", "control")
    with patch("kvm.observations.time.monotonic", return_value=100.2):
        with pytest.raises(ValueError, match="stale"):
            observations.get(shot.id, "capture", "control")
