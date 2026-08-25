"""Run-scoped collision-resistant names for generated artifacts."""

from __future__ import annotations

import re
import threading
import uuid
from datetime import datetime


_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9_-]+")


class ArtifactNamer:
    def __init__(self, namespace: str | None = None) -> None:
        normalized = _UNSAFE_FILENAME.sub("_", str(namespace or "")).strip("_")
        self.namespace = normalized or uuid.uuid4().hex
        self._counter = 0
        self._lock = threading.Lock()

    def token(self) -> str:
        with self._lock:
            self._counter += 1
            counter = self._counter
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        return f"{self.namespace}_{counter:04d}_{timestamp}"

    def timestamp_token(self) -> str:
        """Keep the historical date_time shape while adding run uniqueness."""
        with self._lock:
            self._counter += 1
            counter = self._counter
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S%f")
        return f"{timestamp}-{self.namespace}-{counter:04d}"
