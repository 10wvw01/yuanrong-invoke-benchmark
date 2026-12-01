"""Execute Python A → Function Proxy → C++ Worker → Go SO Hello."""

import argparse
import json
import os
import time
from base64 import b64encode
from pathlib import Path

import yr
from yr.object_ref import ObjectRef

from prepare_cluster import URN

RESOURCES = dict(cpu=400, memory=256, concurrency=1, retry_times=0)


@yr.invoke
def worker_a(urn, trace):
    identity = [os.getpid(), os.environ["INSTANCE_ID"], os.environ["YR_RUNTIME_ID"]]
    if urn is None:
        return identity
    worker_b = yr.cpp_function("Hello", urn).options(
        yr.InvokeOptions(**RESOURCES, trace_id=trace)
    )
    completion = worker_b.invoke()
    return dict(a=identity, b=yr.get(completion, timeout=15), completion=completion.id)


@yr.invoke
def python_protocol_b(ids):
    (object_id,) = ids
    source = yr.get(ObjectRef(object_id), timeout=60)
    if not isinstance(source, str) or len(source) != 10240 or not source.isascii():
        raise RuntimeError("Python B requires 10240 ASCII input bytes")
    total = 0
    for i in range(1, 20001):
        total += i
    return [yr.put(source + "B" * 10240)]


@yr.invoke
def business_a(urn, trace, python_control=False):
    identity = dict(pid=os.getpid(), instance_id=os.environ["INSTANCE_ID"],
                    runtime_id=os.environ["YR_RUNTIME_ID"])
    if urn is None:
        return identity
    original = b64encode(os.urandom(7680)).decode("ascii")
    ref1 = yr.put(original)
    target = python_protocol_b if python_control else yr.cpp_function("FunctionB", urn)
    worker_b = target.options(yr.InvokeOptions(**RESOURCES, trace_id=trace))
    before_boot_ns = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    t0 = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    completion = worker_b.invoke([ref1.id])
    result = yr.get(completion, timeout=20)
    t1 = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    if python_control:
        (ref2,) = result
        if not isinstance(ref2, ObjectRef):
            raise RuntimeError("Python B did not return a nested ObjectRef")
    else:
        if not (isinstance(result, list) and len(result) == 1
                and isinstance(result[0], list) and len(result[0]) == 1
                and isinstance(result[0][0], str)):
            raise RuntimeError(f"Unexpected C++ reference return shape: {result!r}")
        ref2 = ObjectRef(result[0][0])
    if len({ref1.id, ref2.id, completion.id}) != 3:
        raise RuntimeError("Expected three distinct object identities")
    source = yr.get(ref1, timeout=15)
    output = yr.get(ref2, timeout=15)
    if source != original or output != original + "B" * 10240:
        raise RuntimeError("Data System input or output verification failed")
    return dict(input_id=ref1.id, output_id=ref2.id, completion=completion.id,
                input_bytes=len(source), output_bytes=len(output), validated=True,
                t0_ns=t0, t1_ns=t1, before_boot_ns=before_boot_ns, a=identity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master_info", type=Path)
    parser.add_argument("--business", action="store_true")
    args = parser.parse_args()
    cluster = dict(field.split(":", 1) for field in args.master_info.read_text().strip().split(",") if field)
    ip = cluster["local_ip"]
    yr.init(yr.Config(local_mode=False, server_address=f"{ip}:{cluster['bus']}",
                      ds_address=f"{ip}:{cluster['ds-worker']}"))
    try:
        if args.business:
            worker = business_a.options(yr.InvokeOptions(**RESOURCES))
            for i in range(2):
                print(json.dumps(yr.get(worker.invoke(URN, f"v24-cpp-business-{i}"), timeout=55)),
                      flush=True)
            return
        worker = worker_a.options(yr.InvokeOptions(**RESOURCES))
        ready = yr.get(worker.invoke(None, None), timeout=15)
        results = [yr.get(worker.invoke(URN, f"v24-cpp-hello-{i}"), timeout=25) for i in range(2)]
        for result in results:
            print(json.dumps(result), flush=True)
            b = result["b"]
            if result["a"] != ready or b[0] != "hello from Go" or int(b[1]) == ready[0] or not all(b[2:]):
                raise RuntimeError("Unexpected Worker identity or Go result")
        if results[0]["b"] != results[1]["b"] or results[0]["completion"] == results[1]["completion"]:
            raise RuntimeError("Expected B reuse with a distinct completion")
    finally:
        yr.finalize()


if __name__ == "__main__":
    main()
