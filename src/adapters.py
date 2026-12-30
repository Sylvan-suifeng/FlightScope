"""Stable extension points. Serial, ROS 2, MAVLink, shared memory are reserved only."""

from typing import Protocol, Mapping
from data import Source


class SnapshotAdapter(Protocol):
    def load(self, path: str) -> Source: ...


class StreamAdapter(Protocol):
    # events queue: ('new', Source), ('data', [(timestamp_us, key, value)]),
    # ('down', message), ('warn', message). Replace want atomically.
    events: object
    want: Mapping[str, int]
    stats: str

    def start(self) -> None: ...
    def close(self) -> None: ...


registry = {}


def register(name, factory):
    registry[name] = factory


def create(name, **options) -> StreamAdapter:
    if name not in registry:
        raise ValueError(name)
    return registry[name](**options)


from link import Link

register("TCP + UDP", Link)
register("TCP", lambda **options: Link(tcp=True, **options))
