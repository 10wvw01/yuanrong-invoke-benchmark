"""Run the native Go Hello gate through a Python Worker A."""

import argparse
import json
import os
from pathlib import Path

import yr

RESOURCES = dict(cpu=400, memory=256, concurrency=1, retry_times=0)
URN = "sn:cn:yrk:default:function:0-v24-benchmark-go:$latest"


@yr.invoke
def worker_a(urn=None, trace_id=None, mode=None, plugin=None):
    identity = dict(pid=os.getpid(), instance_id=os.environ.get("INSTANCE_ID"),
                    runtime_id=os.environ.get("YR_RUNTIME_ID"))
    if urn is None:
        return identity
    print("worker A:", identity, flush=True)
    env = {}
    if mode != "unmodified-sdk":
        from yr.apis import LanguageType
        from yr.decorator.function_proxy import make_cross_language_function_proxy

        target = make_cross_language_function_proxy("Hello", urn, LanguageType.Golang)
        if mode != "actor-no-libraries":
            env["LD_LIBRARY_PATH"] = os.environ["YR_V24_GO_LIB"]
        if mode == "posix":
            env["INIT_HANDLER"] = f"{plugin}.Init"
            env["CALL_HANDLER"] = f"{plugin}.Hello"
    else:
        target = yr.go_function("Hello", urn)
    completion = target.options(
        yr.InvokeOptions(**RESOURCES, trace_id=trace_id, env_vars=env)
    ).invoke()
    print("Go completion:", completion.id, flush=True)
    return dict(a=identity, b=yr.get(completion, timeout=15))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True)
    parser.add_argument("--data-system", required=True)
    parser.add_argument("--mode", choices=("unmodified-sdk", "actor-no-libraries", "actor", "posix"),
                        default="posix")
    parser.add_argument("--plugin", default="posix-cc")
    parser.add_argument("--trace", default="v24-hello")
    parser.add_argument("--urn", default=URN)
    args = parser.parse_args()
    go_lib = str(Path(yr.__file__).parent / "runtime/service/go/bin")

    yr.init(yr.Config(local_mode=False, server_address=args.server, ds_address=args.data_system))
    try:
        a = worker_a.options(yr.InvokeOptions(**RESOURCES, env_vars={"YR_V24_GO_LIB": go_lib}))
        print(json.dumps(yr.get(a.invoke(), timeout=15)), flush=True)
        result = yr.get(a.invoke(args.urn, args.trace, args.mode, args.plugin), timeout=30)
        print(json.dumps(result), flush=True)
    finally:
        yr.finalize()


if __name__ == "__main__":
    main()
