"""Plain JSON for the values a live run logs (docs/protocol/events.md): a dataclass
is an object of its fields, a tuple or sequence a list, an enum its value, a
mapping a list of [key, value] pairs. `load` reads a value back by its type.
One codec for the event log, the input log, the header's config and the
shadow records."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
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
    return _decoder(tp)(data)


@cache
def _decoder(tp: Any) -> Callable[[Any], Any]:
    """What reads data as a value of type [tp]: worked out once per type, since a log reads the same few
    types over and over."""
    if isinstance(tp, TypeAliasType):
        return _decoder(tp.__value__)
    origin, args = get_origin(tp), get_args(tp)
    if origin in (Union, UnionType):
        options = tuple(a for a in args if a is not NoneType)
        if len(options) == 1:
            option = _decoder(options[0])
            return lambda data: None if data is None else option(data)

        def plain(data):  # a union of plain values
            if (data is None and NoneType in args) or type(data) in options:
                return data
            raise TypeError(f"can't tell which of {tp} {data!r} is")
        return plain
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return _sequence(args[0])
        if all(a is float for a in args):  # a candle, a close: the bulk of a history reply
            def floats(data):
                if len(data) != len(args):
                    raise ValueError(f"{tp} has {len(args)} items, not {len(data)}: {data!r}")
                return tuple(map(float, data))
            return floats
        items = tuple(_decoder(a) for a in args)
        return lambda data: tuple(item(d) for item, d in zip(items, data, strict=True))
    if origin in (Mapping, dict):
        key, value = _decoder(args[0]), _decoder(args[1])
        return lambda data: {key(k): value(v) for k, v in data}
    if origin is Sequence:
        return _sequence(args[0])
    if isinstance(tp, type) and issubclass(tp, Enum):
        return tp
    if is_dataclass(tp):
        decoders = tuple((name, _decoder(hint)) for name, hint in _fields(tp))
        return lambda data: tp(**{name: decode(data[name]) for name, decode in decoders if name in data})
    if tp is float:
        return float
    return _same


def _sequence(item: Any) -> Callable[[Any], tuple]:
    decode = _decoder(item)
    return lambda data: tuple(map(decode, data))


def _same(data: Any) -> Any:
    return data


@cache
def _fields(tp: type) -> tuple[tuple[str, Any], ...]:
    """A dataclass's init fields with their resolved types."""
    hints = get_type_hints(tp)
    return tuple((f.name, hints[f.name]) for f in fields(tp) if f.init)
