"""仅通过本次调用的 Runtime 环境加载该模块。"""

import os

if "YR_LATENCY_BUFFER" in os.environ:
    import inspect
    import mmap
    import struct
    import textwrap
    import time

    from yr.executor.function_handler import FunctionHandler

    record = struct.Struct("<QQQ")
    with open(os.environ["YR_LATENCY_BUFFER"], "r+b") as handle:
        buffer = mmap.mmap(handle.fileno(), 0)
    pid = os.getpid()
    position = 0

    def save_pair(before, after):
        global position
        record.pack_into(buffer, position, pid, before, after)
        position += record.size

    name = "_FunctionHandler__invoke_stateless_function"
    original = getattr(FunctionHandler, name)
    source = textwrap.dedent(inspect.getsource(original))
    original_call = "    result = code(*args, **kwargs)\n"
    if source.count(original_call) != 1:
        raise RuntimeError("Python Runtime 入口与已审阅版本不符")
    source = source.replace(original_call,
                            "    before = raw_clock(raw_clock_id)\n"
                            + original_call
                            + "    after = raw_clock(raw_clock_id)\n"
                            "    save_pair(before, after)\n")
    namespace = dict(original.__globals__, raw_clock=time.clock_gettime_ns,
                     raw_clock_id=time.CLOCK_MONOTONIC_RAW, save_pair=save_pair)
    replacement = "class FunctionHandler:\n" + textwrap.indent(source, "    ")
    exec(compile(replacement, original.__code__.co_filename, "exec"), namespace)
    setattr(FunctionHandler, name, getattr(namespace["FunctionHandler"], name))
