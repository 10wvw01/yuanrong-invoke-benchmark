"""Fixed-width, process-local timestamps exported through a mapped buffer."""
import inspect
import mmap
import os
import struct
import textwrap
import time

def raw_ns():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

RECORD = struct.Struct("<11Q")
STATUS = struct.Struct("<QQ")
SERIAL = struct.Struct("<8Q")
STRIDE = RECORD.size + SERIAL.size
serial_pair = struct.Struct("<QQ")
track = None

buffer = None
pending = None


def prepare_buffer(return_hook=False):
    global buffer
    with open(os.environ["YR21_BUFFER"], "r+b") as handle:
        buffer = mmap.mmap(handle.fileno(), 0)
    from yr.serialization import Serialization

    def wrap(method, slots):
        def measured(self, *args, **kwargs):
            context = track
            if context is None or context[1] not in slots:
                return method(self, *args, **kwargs)
            start = raw_ns()
            value = method(self, *args, **kwargs)
            finish = raw_ns()
            sample, lane = context
            serial_pair.pack_into(buffer, STATUS.size + sample * STRIDE + RECORD.size +
                                  lane * serial_pair.size, start, finish)
            return value
        return measured

    cls = type(Serialization())
    cls.serialize = wrap(cls.serialize, {1, 2})
    cls.deserialize = wrap(cls.deserialize, {0, 3})
    if not return_hook:
        return
    from yr.executor.function_handler import FunctionHandler

    name = "_FunctionHandler__invoke_stateless_function"
    original = getattr(FunctionHandler, name)
    source = textwrap.dedent(inspect.getsource(original))
    marker = "    result = code(*args, **kwargs)\n"
    require(source.count(marker) == 1, "SDK Python handler source mismatch")
    source = source.replace(marker, marker +
                            "    if yr21_pending():\n"
                            "        yr21_record(yr21_clock())\n")
    namespace = dict(original.__globals__, yr21_pending=lambda: pending is not None,
                     yr21_clock=raw_ns, yr21_record=record_return)
    exec(compile("class FunctionHandler:\n" + textwrap.indent(source, "    "),
                 original.__code__.co_filename, "exec"), namespace)
    setattr(FunctionHandler, name, getattr(namespace["FunctionHandler"], name))


def record_return(r1):
    global pending, track
    sample, tid, *marks = pending
    offset = STATUS.size + sample * STRIDE
    RECORD.pack_into(buffer, offset, sample, tid, *marks, r1)
    pending = None
    track = (sample, 2)
