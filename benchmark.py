"""Measure a serial cross-process hello call on an existing Yuanrong cluster."""

import csv
import os
import socket
from pathlib import Path
from time import CLOCK_MONOTONIC_RAW, clock_gettime_ns

import yr


EXPECTED = "Hello 27B demo openyuanrong, today is 2026-11-30\n"


@yr.invoke
def hello():
    return "Hello 27B demo openyuanrong, today is 2026-11-30\n"


def clock_domain():
    return (
        socket.gethostname(),
        Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        os.readlink("/proc/self/ns/time"),
        os.readlink("/proc/self/ns/pid"),
    )


@yr.invoke
def diagnose_hello():
    body = hello.get_original_func()
    t1 = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
    value = body()
    t2 = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
    return value, t1, t2, os.getpid(), clock_domain()


def main():
    caller_pid = os.getpid()
    host, boot_id, time_ns, pid_ns = caller_domain = clock_domain()
    rows = []
    config = yr.Config(local_mode=False)
    yr.init(config)
    try:
        for phase, count in (("first", 1), ("warmup", 100), ("hot", 1000)):
            for index in range(1, count + 1):
                t0 = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
                ref = diagnose_hello.invoke()
                result = yr.get(ref, timeout=60)
                t3 = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
                value, t1, t2, worker_pid, worker_domain = result
                if value != EXPECTED:
                    raise RuntimeError(f"{phase} {index}: unexpected hello output {value!r}")
                if caller_pid == worker_pid or worker_domain != caller_domain:
                    raise RuntimeError(f"{phase} {index}: invalid process or clock domain")
                if not t0 <= t1 <= t2 <= t3:
                    raise RuntimeError(f"{phase} {index}: invalid timestamp ordering")
                rows.append((phase, index, caller_pid, worker_pid, host, boot_id,
                             time_ns, pid_ns, t0, t1, t2, t3, value))
    finally:
        try:
            yr.finalize()
        finally:
            with Path(__file__).with_name("raw.csv").open("x", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(("phase", "index", "caller_pid", "worker_pid", "host",
                                 "boot_id", "time_namespace", "pid_namespace",
                                 "t0_ns", "t1_ns", "t2_ns", "t3_ns", "return_value"))
                writer.writerows(rows)


if __name__ == "__main__":
    main()
