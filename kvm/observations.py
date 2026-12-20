"""Bounded, in-memory geometry records. No image bytes or screen text are retained here."""
from collections import OrderedDict
from dataclasses import dataclass
import math
import secrets
import threading
import time
from typing import Optional


@dataclass(frozen=True)
class Observation:
    id: str
    generation: str
    epoch: str
    at: float
    image_w: int
    image_h: int
    screen_w: int
    screen_h: int
    roi: tuple
    freshness: str = "unknown"
    source_age_ms: Optional[float] = None

    def point(self, x, y):
        for value, limit in ((x, self.image_w), (y, self.image_h)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value < limit:
                raise ValueError("coordinates are outside the observation image")
        left, top, width, height = self.roi
        return ((left + (x + .5) * width / self.image_w) / self.screen_w,
                (top + (y + .5) * height / self.image_h) / self.screen_h)


class Observations:
    def __init__(self, ttl=30.0, capacity=256):
        self.ttl = ttl
        self.capacity = capacity
        self._items = OrderedDict()
        self._lock = threading.Lock()

    def add(self, frame, generation, epoch):
        roi = frame.roi or (0, 0, frame.screen_w, frame.screen_h)
        observation = Observation(secrets.token_urlsafe(18), generation, epoch, frame.at,
                                  frame.image_w, frame.image_h, frame.screen_w, frame.screen_h, tuple(roi),
                                  frame.metadata.get("freshness", "unknown"),
                                  frame.metadata.get("source_age_ms"))
        with self._lock:
            self._items[observation.id] = observation
            while len(self._items) > self.capacity:
                self._items.popitem(last=False)
        return observation

    def get(self, observation_id, generation, epoch):
        if not isinstance(observation_id, str):
            raise ValueError("an observation_id from a screenshot is required")
        with self._lock:
            observation = self._items.get(observation_id)
        if observation is None or time.monotonic() - observation.at > self.ttl:
            raise ValueError("observation expired or unavailable; take a new screenshot")
        if (observation.freshness == "stale" or
                (observation.source_age_ms is not None and
                 observation.source_age_ms + max(0, time.monotonic() - observation.at) * 1000 >= 3000)):
            raise ValueError("observation source is stale; restore capture before acting")
        if observation.generation != generation or observation.epoch != epoch:
            raise ValueError("observation invalidated by capture or control change; take a new screenshot")
        return observation
