"""Saved backtests: one folder per backtest under reports/backtests/.

`backtest.json` holds the config, label, note, summary cards and the status
of two jobs: `job` (the backtest) and `montecarlo` (absent until requested).
`report.json`, `series.bin` (a column file, docs/protocol/results.md) and
`montecarlo.json` hold what the UI renders.
"""

from __future__ import annotations

import json
import shutil
import threading
from datetime import datetime
from pathlib import Path

from workspace import ROOT

DIRECTORY = ROOT / "reports" / "backtests"
ACTIVE = ("queued", "running")

_lock = threading.Lock()


class NotFound(Exception):
    pass


def _folder(backtest_id: str) -> Path:
    folder = DIRECTORY / backtest_id
    if folder.parent != DIRECTORY or not (folder / "backtest.json").is_file():
        raise NotFound(backtest_id)
    return folder


def _write(path: Path, payload: bytes) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(payload)
    temporary.replace(path)


def encode(data) -> bytes:
    return json.dumps(data, allow_nan=False, separators=(",", ":")).encode()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def queued_job() -> dict:
    return {"status": "queued", "error": None, "started": None, "finished": None}


def is_active(job: dict | None) -> bool:
    return job is not None and job["status"] in ACTIVE


def create(config: dict) -> dict:
    with _lock:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = f"{stamp}-{config['strategy']}"
        backtest_id, n = base, 1
        while (DIRECTORY / backtest_id).exists():
            n += 1
            backtest_id = f"{base}-{n}"
        folder = DIRECTORY / backtest_id
        folder.mkdir(parents=True)
        record = {
            "id": backtest_id,
            "created": now(),
            "config": config,
            "label": "",
            "note": "",
            "job": queued_job(),
            "summary": [],
            "montecarlo": None,
        }
        _write(folder / "backtest.json", encode(record))
        return record


def get(backtest_id: str) -> dict:
    return json.loads((_folder(backtest_id) / "backtest.json").read_text())


def _edit(backtest_id: str, change) -> dict:
    """Apply `change` to the saved record under the lock, so concurrent updates
    cannot overwrite each other."""
    with _lock:
        record = get(backtest_id)
        change(record)
        _write(_folder(backtest_id) / "backtest.json", encode(record))
        return record


def update(backtest_id: str, **fields) -> dict:
    """Merge fields into backtest.json."""
    return _edit(backtest_id, lambda record: record.update(fields))


def update_job(backtest_id: str, key: str, **fields) -> dict:
    """Merge fields into the job stored under key ("job" or "montecarlo")."""

    def merge(record):
        record[key] = {**record[key], **fields}

    return _edit(backtest_id, merge)


def records() -> list[dict]:
    if not DIRECTORY.is_dir():
        return []
    found = [json.loads(path.read_text()) for path in DIRECTORY.glob("*/backtest.json")]
    return sorted(found, key=lambda record: record["created"], reverse=True)


def delete(backtest_id: str) -> None:
    with _lock:
        shutil.rmtree(_folder(backtest_id))


def save(backtest_id: str, filename: str, payload: bytes) -> None:
    _write(_folder(backtest_id) / filename, payload)


def read(backtest_id: str, filename: str) -> bytes:
    file = _folder(backtest_id) / filename
    if not file.is_file():
        raise NotFound(f"{backtest_id}/{filename}")
    return file.read_bytes()


def interrupt_unfinished() -> None:
    """Mark jobs left queued or running by a stopped server as failed."""
    for record in records():
        for key in ("job", "montecarlo"):
            if is_active(record[key]):
                update_job(record["id"], key, status="failed", error="interrupted")
