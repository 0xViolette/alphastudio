"""Column files: named float64 columns plus JSON metadata (docs/protocol/results.md)."""

from __future__ import annotations

import json

import numpy as np

MAGIC = b"RHEOCOL1"


class ColumnError(ValueError):
    pass


def read(payload: bytes) -> tuple[dict[str, np.ndarray], dict]:
    """The columns (read-only views into `payload`) and the metadata."""
    if payload[:8] != MAGIC:
        raise ColumnError("not a column file (docs/protocol/results.md)")
    size = int.from_bytes(payload[8:12], "little")
    header = json.loads(payload[12 : 12 + size])
    offset = 12 + size
    columns = {}
    for column in header["columns"]:
        columns[column["name"]] = np.frombuffer(payload, dtype="<f8", count=column["length"], offset=offset)
        offset += 8 * column["length"]
    if offset != len(payload):
        raise ColumnError(f"column file has {len(payload) - offset} unexpected trailing bytes")
    return columns, header["meta"]


def write(columns: dict[str, np.ndarray], meta: dict) -> bytes:
    arrays = {name: np.ascontiguousarray(values, dtype="<f8") for name, values in columns.items()}
    header = json.dumps(
        {"columns": [{"name": name, "length": len(values)} for name, values in arrays.items()], "meta": meta},
        separators=(",", ":"),
    ).encode()
    header += b" " * (-(12 + len(header)) % 8)  # keep the columns 8-byte aligned
    return b"".join([MAGIC, len(header).to_bytes(4, "little"), header, *(values.tobytes() for values in arrays.values())])
