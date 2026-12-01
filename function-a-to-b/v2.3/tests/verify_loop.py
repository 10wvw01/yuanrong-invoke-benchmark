"""Trace one execution of the actual B implementation against the live Data System."""
import inspect
import sys

import workload as w


def verify():
    source, first = inspect.getsourcelines(w.business)
    update_line = first + next(i for i,line in enumerate(source) if "total += i" in line)
    done_line = first + next(i for i,line in enumerate(source) if "loop_end =" in line)
    iterations = 0
    checked = False

    def trace(frame, event, _):
        nonlocal iterations, checked
        if frame.f_code is not w.business.__code__:
            return None
        if event == "line" and frame.f_lineno == update_line:
            iterations += 1
            w.require(iterations == frame.f_locals["i"], "循环遍历顺序错误")
        if event == "line" and frame.f_lineno == done_line:
            w.require(iterations == 20000 and frame.f_locals["total"] == 200010000, "循环结果错误")
            checked = True
        return trace

    original = b"A" * w.SIZE
    client = w.yr.init(w.yr.Config(local_mode=False))
    try:
        ref1 = w.yr.put(w.Message(original))
        sys.settrace(trace)
        try:
            result = w.business([ref1])
        finally:
            sys.settrace(None)
        (ref2,) = result
        w.require(checked and ref1.id != ref2.id, "循环验证缺少完成事件")
        w.require(w.yr.get(ref1,timeout=60).data == original, "原对象被修改")
        w.require(w.yr.get(ref2,timeout=60).data == original+w.APPEND, "输出错误")
        return dict(iterations=iterations, total=200010000, check="PASS", runtime="live Data System", driver_job_id=client.job_id)
    finally:
        w.yr.finalize()
