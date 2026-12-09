"""Plain JSON for the values a live run logs (protocol/events.md): a dataclass
is an object of its fields, a tuple or sequence a list, an enum its value, a
mapping a list of [key, value] pairs. `load` reads a value back by its type.
One codec for the event log, the input log, the header's config and the
shadow records."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import fields, is_dataclass
from enum import Enum
from functools import cache
from types import NoneType, UnionType
from typing import Any, TypeAliasType, Union, get_args, get_origin, get_type_hints


def dump(value: Any) -> Any:
    match value:
        case Enum():
            return value.value
        case _ if is_dataclass(value):
            return {f.name: dump(getattr(value, f.name)) for f in fields(value)}
        case Mapping():
            return [[dump(k), dump(v)] for k, v in value.items()]
        case tuple() | list():
            return [dump(v) for v in value]
    return value


def load(tp: Any, data: Any) -> Any:
    """[data] as a value of type [tp]."""
    if isinstance(tp, TypeAliasType):
        tp = tp.__value__
    origin, args = get_origin(tp), get_args(tp)
    if origin in (Union, UnionType):
        if data is None and NoneType in args:
            return None
        options = [a for a in args if a is not NoneType]
        if len(options) == 1:
            return load(options[0], data)
        if type(data) in options:  # a union of plain values
            return data
        raise TypeError(f"can't tell which of {tp} {data!r} is")
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(load(args[0], d) for d in data)
        return tuple(load(a, d) for a, d in zip(args, data, strict=True))
    if origin in (Mapping, dict):
        return {load(args[0], k): load(args[1], v) for k, v in data}
    if origin is Sequence:
        return tuple(load(args[0], d) for d in data)
    if isinstance(tp, type) and issubclass(tp, Enum):
        return tp(data)
    if is_dataclass(tp):
        return tp(**{name: load(hint, data[name]) for name, hint in _fields(tp) if name in data})
    if tp is float:
        return float(data)
    return data


@cache
def _fields(tp: type) -> tuple[tuple[str, Any], ...]:
    """A dataclass's init fields with their resolved types."""
    hints = get_type_hints(tp)
    return tuple((f.name, hints[f.name]) for f in fields(tp) if f.init)
