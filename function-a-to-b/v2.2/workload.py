"""V2.2 的两个无状态函数。"""

import ctypes
import struct
import threading
import os
import time
from base64 import b64encode
from pathlib import Path
from dataclasses import dataclass

import yr
from yr.object_ref import ObjectRef


SIZE = 10240
APPEND = b"B" * SIZE
RESOURCES = dict(cpu=400, memory=256, concurrency=1, retry_times=0)
LOG_ENV = "DATASYSTEM_CLIENT_LOG_DIR"


@dataclass
class Message:
    data: bytes


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def raw_ns():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)


def options(role, trace, log_dir, diagnostic="", completion_detail=False):
    env = {LOG_ENV: log_dir, "YR_V2_DS_LOG_DIR": log_dir, "YR_V2_ROLE": role,
           "LD_PRELOAD": os.environ["YR_V2_DS_SHIM"],
           "YR_V2_DS_SHIM": os.environ["YR_V2_DS_SHIM"],
           "PYTHONPATH": os.environ["YR_V2_STARTUP"],
           "YR_V2_STARTUP": os.environ["YR_V2_STARTUP"],
           "PYTHONDONTWRITEBYTECODE": "1",
           "YR_V2_NATIVE_RUNTIME": os.environ.get("YR_V22_WORKER_RUNTIME", os.environ["YR_V2_NATIVE_RUNTIME"])}
    if diagnostic:
        env["YR_V2_DIAGNOSTIC"] = diagnostic
        env["PYTHONPATH"] += ":" + str(Path(__file__).resolve().parent)
    if completion_detail:
        env["YR22_COMPLETION_DETAIL"] = "1"
    return yr.InvokeOptions(**RESOURCES, env_vars=env, trace_id=trace)


def identity():
    getenv = ctypes.CDLL(None).getenv
    getenv.argtypes = (ctypes.c_char_p,)
    getenv.restype = ctypes.c_char_p
    return dict(pid=os.getpid(), instance_id=os.environ["INSTANCE_ID"],
                runtime_id=os.environ["YR_RUNTIME_ID"],
                pid_namespace=os.readlink("/proc/self/ns/pid"),
                time_namespace=os.readlink("/proc/self/ns/time"),
                boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                log_dir=getenv(LOG_ENV.encode()).decode(), role=os.environ["YR_V2_ROLE"])


def business(wrapped, clock=None):
    (ref1,) = wrapped
    require(isinstance(ref1, ObjectRef), "B 未收到 ObjectRef")
    get_start = clock() if clock else None
    data = yr.get(ref1, timeout=60).data
    get_end = clock() if clock else None
    require(type(data) is bytes and len(data) == SIZE and data.isascii(), "B 输入错误")
    loop_start = clock() if clock else None
    total = 0
    for i in range(1, 1001):
        total += i
    loop_end = clock() if clock else None
    append_start = clock() if clock else None
    output = data + APPEND
    append_end = clock() if clock else None
    put_start = clock() if clock else None
    ref2 = yr.put(Message(output))
    put_end = clock() if clock else None
    result = [ref2]
    if clock:
        return result, (get_start, get_end, loop_start, loop_end,
                        append_start, append_end, put_start, put_end)
    return result


@yr.invoke
def function_b(wrapped):
    path = os.environ.get("YR_V2_DIAGNOSTIC")
    if not path:
        return business(wrapped)
    p3 = raw_ns()
    from buffer_marks import RECORD, open_buffer
    buffer = open_buffer(path)
    sample, = struct.unpack_from("<Q", buffer)
    result, stamps = business(wrapped, raw_ns)
    tid = threading.get_native_id()
    p4 = raw_ns()
    RECORD.pack_into(buffer, 8 + sample * RECORD.size, sample, tid, p3, *stamps, p4)
    return result


@yr.invoke
def function_a(control=None):
    a_entry = raw_ns() if control is not None and control[-1] else None
    completion_marks = None
    if os.environ.get("YR22_COMPLETION_DETAIL"):
        import completion_marks
    if control is None:
        if completion_marks:
            completion_marks.install()
        return identity()
    round_id, sample_id, mode, trace, log_dir, diagnostic = control
    gen_start = raw_ns() if diagnostic else None
    original = b64encode(os.urandom(SIZE * 3 // 4))
    gen_end = put_a_start = raw_ns() if diagnostic else None
    ref1 = yr.put(Message(original))
    put_a_end = raw_ns() if diagnostic else None
    target = function_b.options(options("B", trace, log_dir, diagnostic))
    before_boot_ns = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    a_tid = threading.get_native_id() if diagnostic else None
    t0 = raw_ns()
    completion = target.invoke([ref1])
    invoke_return = raw_ns() if diagnostic else None
    if completion_marks:
        completion_marks.begin()
    get_enter = raw_ns() if diagnostic else None
    result = yr.get(completion, timeout=60)
    t1 = raw_ns()
    decode_start, decode_end = completion_marks.finish() if completion_marks else (None, None)
    require(type(result) is list and len(result) == 1, "B 返回协议应为 [ref2]")
    (ref2,) = result
    require(isinstance(ref2, ObjectRef) and len({ref1.id, ref2.id, completion.id}) == 3, "B 输出引用错误")
    source = yr.get(ref1, timeout=60).data
    output = yr.get(ref2, timeout=60).data
    validated = (type(source) is bytes and type(output) is bytes and source == original
                 and len(output) == SIZE * 2 and output[:SIZE] == original
                 and output[SIZE:] == APPEND)
    return [ref2], dict(round_id=round_id, sample_id=sample_id, mode=mode,
                        trace_b=trace, completion_id=completion.id, input_id=ref1.id, output_id=ref2.id,
                        input_bytes=len(source), output_bytes=len(output),
                        t0_ns=t0, t1_ns=t1, duration_ns=t1 - t0, validated=validated,
                        before_boot_ns=before_boot_ns, a_tid=a_tid, a_entry_ns=a_entry,
                        gen_start_ns=gen_start, gen_end_ns=gen_end, put_a_start_ns=put_a_start,
                        put_a_end_ns=put_a_end, invoke_return_ns=invoke_return,
                        get_enter_ns=get_enter, decode_start_ns=decode_start, decode_end_ns=decode_end)
