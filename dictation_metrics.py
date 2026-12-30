"""Opt-in counts. This adapter has no access to dictation results or history."""

from collections import Counter
from datetime import date, datetime, timezone
from http.client import HTTPException, HTTPSConnection
import json
import math
from pathlib import Path
import sys
import threading
from weakref import WeakValueDictionary

from repositories import (
    CONFIG_SCHEMA_VERSION,
    DIRECT_METRICS_CONSENT,
    _atomic_write_json,
    _read_json_mapping,
)
from shared.dictation_counts import COMPLETIONS, COUNTERS, MAX_BATCH, model_group


class DictationMetrics:
    """One memory-only buffer per profile. No history, retry log or client ID."""

    def __init__(self, config: Path) -> None:
        self._config = config
        self._marker = config.with_name("usage_metrics.json")
        self._lock = threading.Lock()
        self._sending = threading.Lock()
        self._counts: dict[str, Counter[str]] = {}
        self._timer: threading.Timer | None = None
        self.generation = 0

    def completed(
        self, provider: str, model: str, milliseconds: float | None = None
    ) -> None:
        bucket = "untimed"
        if (
            isinstance(milliseconds, (float, int))
            and math.isfinite(milliseconds)
            and milliseconds >= 0
        ):
            bucket = (
                "lt1"
                if milliseconds < 1000
                else "lt3"
                if milliseconds < 3000
                else "lt10"
                if milliseconds < 10000
                else "ge10"
            )
        self.outcome(provider, model, bucket)

    def outcome(self, provider: str, model: str, bucket: str) -> None:
        if bucket not in COUNTERS or sys.platform not in ("win32", "darwin"):
            return
        group = model_group(provider, model)
        with self._lock:
            counts = self._counts.setdefault(group, Counter())
            if counts.total() < MAX_BATCH:
                counts[bucket] += 1
            if self._timer is None:
                self._timer = threading.Timer(60, self.flush)
                self._timer.daemon = True
                self._timer.name = "ClarifyUsageMetrics"
                try:
                    self._timer.start()
                except RuntimeError:
                    self._timer = None

    def discard(self) -> None:
        with self._lock:
            self.generation += 1
            self._counts.clear()
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def flush(self) -> None:
        platform = {"win32": "windows", "darwin": "macos"}.get(sys.platform)
        if not platform:
            return
        with self._sending:
            with self._lock:
                if self._timer is not None:
                    self._timer.cancel()
                    self._timer = None
                batches, self._counts = self._counts, {}
                generation = self.generation
            for group, counts in batches.items():
                if generation != self.generation:
                    break
                try:
                    self._send(
                        platform, group, datetime.now(timezone.utc).date(), counts
                    )
                except (HTTPException, OSError, ValueError):
                    continue

    def _send(
        self, platform: str, group: str, day: date, counts: dict[str, int]
    ) -> None:
        config = _read_json_mapping(self._config) or {}
        if (
            config.get("schema_version") != CONFIG_SCHEMA_VERSION
            or config.get(DIRECT_METRICS_CONSENT) is not True
        ):
            return
        today = day.isoformat()
        last = (_read_json_mapping(self._marker) or {}).get("day")
        activity = "repeat"
        if last != today and any(k in counts for k in COMPLETIONS):
            activity = (
                "day" if isinstance(last, str) and last[:7] == today[:7] else "month"
            )
        body = json.dumps(
            {
                "platform": platform,
                "model": group,
                "activity": activity,
                "counts": counts,
            },
            separators=(",", ":"),
        )
        # A fresh connection never inherits the account session or follows redirects.
        connection = HTTPSConnection("clarify-api.victormaynard.com", timeout=3)
        try:
            connection.request(
                "POST",
                "/v1/metrics/dictation",
                body,
                {"Content-Type": "application/json", "User-Agent": "Clarify"},
            )
            if connection.getresponse().status == 204 and activity != "repeat":
                _atomic_write_json(self._marker, {"day": today})
        except (HTTPException, OSError):
            pass
        finally:
            connection.close()


_profiles: WeakValueDictionary[Path, DictationMetrics] = WeakValueDictionary()
_profiles_lock = threading.Lock()


def metrics_for(config: Path) -> DictationMetrics:
    with _profiles_lock:
        current = _profiles.get(config)
        if current is None:
            current = _profiles[config] = DictationMetrics(config)
        return current
