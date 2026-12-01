"""Measure the existing SDK deserializer only during A's completion GET."""
from time import CLOCK_MONOTONIC_RAW, clock_gettime_ns
from yr.serialization import Serialization

active = False
stamps = []
installed = False


def install():
    global installed
    if installed:
        return
    klass = type(Serialization())
    original = klass.deserialize

    def deserialize(self, buffers):
        if not active:
            return original(self, buffers)
        start = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
        value = original(self, buffers)
        end = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
        stamps.append((start, end))
        return value

    klass.deserialize = deserialize
    installed = True


def begin():
    global active
    stamps.clear()
    active = True


def finish():
    global active
    active = False
    return stamps[0] if len(stamps) == 1 else (None, None)
