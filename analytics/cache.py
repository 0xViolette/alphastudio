"""Optional on-disk cache for expensive market-data preparation.

Cached: parsed option CSVs, emitter byte output, and engine outputs (keyed by
the strategy executable's signature, its arguments and its input, so any
rebuild or change runs a fresh backtest; only the newest few are kept). The
cache is content-keyed (path, size, mtime, arguments, source digests) and
lives outside the repository.

Set ``ALPHASTUDIO_CACHE_DIR`` to relocate it, or pass ``use_cache=False`` to
bypass reads and writes.
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

CACHE_VERSION = 3
DEFAULT_ROOT = Path.home() / ".cache" / "alphastudio"

STATS = {"hits": 0, "misses": 0, "writes": 0, "bytes_read": 0}


def reset_stats() -> None:
    for key in STATS:
        STATS[key] = 0


def root() -> Path:
    override = os.environ.get("ALPHASTUDIO_CACHE_DIR")
    return Path(override).expanduser() if override else DEFAULT_ROOT


def file_signature(path: Path) -> tuple[str, int, int]:
    path = Path(path)
    stat = path.stat()
    return str(path.resolve()), stat.st_size, stat.st_mtime_ns


def digest_directory(path: Path, pattern: str = "*.py") -> str:
    hasher = hashlib.sha256()
    for item in sorted(Path(path).glob(pattern)):
        hasher.update(item.name.encode())
        hasher.update(item.read_bytes())
    return hasher.hexdigest()


def key(*parts) -> str:
    hasher = hashlib.sha256()
    hasher.update(f"alphastudio-cache-v{CACHE_VERSION}".encode())
    for part in parts:
        hasher.update(b"\x00")
        hasher.update(str(part).encode())
    return hasher.hexdigest()


def _path(kind: str, name: str, suffix: str) -> Path:
    return root() / kind / f"{name}{suffix}"


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=".tmp-", suffix=path.suffix
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def read_bytes(name: str, *, suffix: str = ".bin") -> bytes | None:
    path = _path("bytes", name, suffix)
    try:
        payload = path.read_bytes()
    except OSError:
        STATS["misses"] += 1
        return None
    if not payload:
        STATS["misses"] += 1
        return None
    STATS["hits"] += 1
    STATS["bytes_read"] += len(payload)
    return payload


def write_bytes(name: str, payload: bytes, *, suffix: str = ".bin") -> None:
    if not payload:
        return
    try:
        _atomic_write(_path("bytes", name, suffix), payload)
        STATS["writes"] += 1
    except OSError:
        # A read-only or full cache directory must never break analysis.
        pass


def read_arrays(name: str) -> dict[str, np.ndarray] | None:
    path = _path("arrays", name, ".npz")
    try:
        with np.load(path, allow_pickle=False) as archive:
            data = {field: archive[field] for field in archive.files}
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        STATS["misses"] += 1
        return None
    if not data:
        STATS["misses"] += 1
        return None
    STATS["hits"] += 1
    return data


def write_arrays(name: str, **arrays: np.ndarray) -> None:
    buffer = io.BytesIO()
    np.savez(buffer, **arrays)
    try:
        _atomic_write(_path("arrays", name, ".npz"), buffer.getvalue())
        STATS["writes"] += 1
    except OSError:
        pass


def emitter_key(emitter: Path, data_paths=(), *, emitter_args=()) -> str:
    """Content key covering the emitter implementation, arguments, and input data."""
    emitter = Path(emitter)
    parts = [
        "emitter",
        emitter.name,
        digest_directory(emitter.parent),
        f"python-{sys.version_info.major}.{sys.version_info.minor}",
    ]
    if emitter_args:
        parts.extend(("arguments", *emitter_args))
    for path in data_paths:
        parts.extend(file_signature(path))
    return key(*parts)




def prune(suffix: str, *, keep: int) -> None:
    """Delete all but the `keep` newest cached byte files with this suffix."""
    files = sorted(_path("bytes", "", "").glob(f"*{suffix}"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in files[keep:]:
        try:
            path.unlink()
        except OSError:
            pass
