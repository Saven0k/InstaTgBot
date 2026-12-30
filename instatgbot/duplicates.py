"""Streaming fingerprints for locally stored media."""

import hashlib
import os
from pathlib import Path


def fingerprint(path: str | Path) -> tuple[str, int, int] | None:
    """Return SHA-256, size and mtime, or None for an unavailable file."""
    try:
        with Path(path).open("rb") as media:
            before = os.fstat(media.fileno())
            digest = hashlib.sha256()
            for chunk in iter(lambda: media.read(1024 * 1024), b""):
                digest.update(chunk)
            after = os.fstat(media.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError("Видео изменилось во время проверки. Отправьте его заново")
            return digest.hexdigest(), after.st_size, after.st_mtime_ns
    except OSError:
        return None
