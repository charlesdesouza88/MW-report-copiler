"""Sign-in attempt limit shared by every Gunicorn worker on the machine.

Flask-Limiter keeps its counts in each worker's memory unless RATELIMIT_STORAGE_URI
points at Redis, so with 4 workers "10 per minute" really allowed about 40. The
workers share the container's disk, so this keeps one small file of recent attempts
per client address, under a file lock, and every worker reads the same count.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import tempfile
import time
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_DIR = Path(os.environ.get('LOGIN_THROTTLE_DIR') or Path(tempfile.gettempdir()) / 'mw-login-throttle')


class LoginThrottle:
    def __init__(self, limit=10, window_seconds=60, directory=None):
        self.limit = limit
        self.window = window_seconds
        self.directory = Path(directory or DEFAULT_DIR)

    def _path(self, key):
        # Hash the address so no IP is written to disk in plain text.
        digest = hashlib.sha256((key or '-').encode('utf-8')).hexdigest()[:32]
        return self.directory / f'{digest}.json'

    def hit(self, key, now=None):
        """Count one attempt for key. True when it is within the limit, False when over it.

        Any disk problem lets the attempt through (Flask-Limiter still applies per worker),
        so a full or read-only disk never locks teachers out.
        """
        now = time.time() if now is None else now
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self._path(key)
            with open(path, 'a+', encoding='utf-8') as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)
                fh.seek(0)
                try:
                    stamps = [float(t) for t in json.loads(fh.read() or '[]')]
                except (ValueError, TypeError):
                    stamps = []
                stamps = [t for t in stamps if now - t < self.window]
                allowed = len(stamps) < self.limit
                stamps.append(now)
                fh.seek(0)
                fh.truncate()
                fh.write(json.dumps(stamps[-(self.limit + 1):]))
                return allowed
        except OSError as exc:
            logger.warning('Login throttle unavailable: %s', exc)
            return True

    def reset(self):
        for path in self.directory.glob('*.json'):
            try:
                path.unlink()
            except OSError:
                pass
