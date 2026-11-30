"""V2 的两个无状态函数。"""

import ctypes
import json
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


def options(role, trace, log_dir, diagnostic=""):
    env = {LOG_ENV: log_dir, "YR_V2_DS_LOG_DIR": log_dir, "YR_V2_ROLE": role,
           "LD_PRELOAD": os.environ["YR_V2_DS_SHIM"],
           "YR_V2_DS_SHIM": os.environ["YR_V2_DS_SHIM"],
           "PYTHONPATH": os.environ["YR_V2_STARTUP"],
           "YR_V2_STARTUP": os.environ["YR_V2_STARTUP"],
           "PYTHONDONTWRITEBYTECODE": "1",
           "YR_V2_NATIVE_RUNTIME": os.environ["YR_V2_NATIVE_RUNTIME"]}
    if diagnostic:
        env["YR_V2_DIAGNOSTIC"] = diagnostic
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


@yr.invoke
def function_b(wrapped):
    p3 = raw_ns() if os.environ.get("YR_V2_DIAGNOSTIC") else None
    (ref1,) = wrapped
    require(isinstance(ref1, ObjectRef), "B 未收到 ObjectRef")
    if p3 is None:
        data = yr.get(ref1, timeout=60).data
        require(type(data) is bytes and len(data) == SIZE and data.isascii(), "B 输入错误")
        ref2 = yr.put(Message(data + APPEND))
    else:
        b1 = raw_ns()
        data = yr.get(ref1, timeout=60).data
        b2 = raw_ns()
        require(type(data) is bytes and len(data) == SIZE and data.isascii(), "B 输入错误")
        b3 = raw_ns()
        output = data + APPEND
        b4 = raw_ns()
        b5 = raw_ns()
        ref2 = yr.put(Message(output))
        b6 = raw_ns()
        event = dict(identity(), input_id=ref1.id, output_id=ref2.id,
                     input_bytes=len(data), output_bytes=len(output), p3_ns=p3,
                     b1_ns=b1, b2_ns=b2, b3_ns=b3, b4_ns=b4, b5_ns=b5, b6_ns=b6)
        event["p4_ns"] = raw_ns()
        with open(os.environ["YR_V2_DIAGNOSTIC"], "a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")
    return [ref2]


@yr.invoke
def function_a(control=None):
    if control is None:
        return identity()
    round_id, sample_id, mode, trace, log_dir, diagnostic = control
    original = b64encode(os.urandom(SIZE * 3 // 4))
    ref1 = yr.put(Message(original))
    target = function_b.options(options("B", trace, log_dir, diagnostic))
    before_boot_ns = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    t0 = raw_ns()
    completion = target.invoke([ref1])
    result = yr.get(completion, timeout=60)
    t1 = raw_ns()
    require(type(result) is list and len(result) == 1, "B 返回协议应为 [ref2]")
    (ref2,) = result
    require(isinstance(ref2, ObjectRef) and ref1.id != ref2.id, "B 输出引用错误")
    source = yr.get(ref1, timeout=60).data
    output = yr.get(ref2, timeout=60).data
    validated = (type(source) is bytes and type(output) is bytes and source == original
                 and len(output) == SIZE * 2 and output[:SIZE] == original
                 and output[SIZE:] == APPEND)
    return [ref2], dict(round_id=round_id, sample_id=sample_id, mode=mode,
                        trace_b=trace, input_id=ref1.id, output_id=ref2.id,
                        input_bytes=len(source), output_bytes=len(output),
                        t0_ns=t0, t1_ns=t1, duration_ns=t1 - t0, validated=validated,
                        before_boot_ns=before_boot_ns)
