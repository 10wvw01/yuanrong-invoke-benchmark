"""Rebuild all V2.1 statistics and figures from captured samples."""
import argparse
import csv
import json
import math
from pathlib import Path
import statistics

GROUPS = {
    "m03": ["Prepare send", "Transport and Proxy", "Executor dispatch", "C++ prepare", "Python prepare"],
    "m04": ["GET", "Append", "PUT", "Other"],
    "get": ["Before readiness", "Native read", "Python return"],
    "put": ["Before Create", "Create", "Latch and write", "Seal and unlock", "SDK tail"],
    "m05": ["Before Python return", "B result handling", "Completion delivery", "A before ready",
            "Wait release", "Fetch and decode"],
    "five": ["M01", "M02", "M03", "M04", "M05"],
}


def read(path):
    if path.suffix == ".csv":
        with path.open(newline="") as stream:
            return list(csv.DictReader(stream))
    return [json.loads(line) for line in path.read_text().splitlines()]


def write(path, rows):
    names = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=names, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def describe(samples):
    seq = sorted(samples)
    if not seq:
        return dict(n=0, status="NOT_MEASURED")
    value = lambda x: x / 1e6
    return dict(n=len(seq), status="MEASURED", min_ms=value(seq[0]),
                mean_ms=value(statistics.mean(seq)),
                **{f"p{p}_ms":value(seq[math.ceil(len(seq)*p/100)-1]) for p in (50,95,99)},
                max_ms=value(seq[-1]), stddev_ms=value(statistics.stdev(seq)) if len(seq)>1 else "")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    args=parser.parse_args()
    root=args.run
    out=root/"summary"
    out.mkdir(exist_ok=True)
    subsets={name:{mode:read(root/name/f"{mode}.csv") for mode in ("benchmark","diagnostic","warmup")}
             for name in ("round-1","round-2","round-3")}
    seg={name:read(root/name/"segments.jsonl") for name in subsets}
    subsets["all"]={mode:[row for data in subsets.values() for row in data[mode]]
                     for mode in ("benchmark","diagnostic","warmup")}
    seg["all"]=[row for rows in seg.values() for row in rows]
    summary=[]
    overhead=[]
    for name, data in subsets.items():
        modes={mode:describe([int(row["duration_ns"]) for row in rows]) for mode,rows in data.items()}
        summary.extend(dict(round=name, mode=mode, **stats) for mode, stats in modes.items())
        a,b=modes["benchmark"],modes["diagnostic"]
        delta=100*(b["mean_ms"]-a["mean_ms"])/a["mean_ms"]
        overhead.append(dict(round=name,benchmark_mean_ms=a["mean_ms"],diagnostic_mean_ms=b["mean_ms"],
                             relative_percent=delta,warning=delta>5))
    write(out/"summary.csv",summary)
    lean = root/"lean-m05/round-1"
    if lean.is_dir():
        a,b=(describe([int(row["duration_ns"]) for row in read(lean/f"{mode}.csv")])
             for mode in ("benchmark","diagnostic"))
        delta=100*(b["mean_ms"]-a["mean_ms"])/a["mean_ms"]
        overhead.append(dict(round="lean-m05",benchmark_mean_ms=a["mean_ms"],
                             diagnostic_mean_ms=b["mean_ms"],relative_percent=delta,warning=delta>5))
        data=[row["segments"]["m05"] for row in read(lean/"segments.jsonl")
              if "m05" in row["segments"]]
        write(out/"lean-m05.csv",[dict(stage=stage,**describe([row[i] for row in data]))
                                  for i,stage in enumerate(GROUPS["m05"])] +
                                 [dict(stage="Total",**describe([sum(row) for row in data]))])
    write(out/"probe-overhead.csv",overhead)
    tables={}
    for group,labels in GROUPS.items():
        table=[]
        for name, data in seg.items():
            valid=[row["segments"][group] for row in data if group in row["segments"]]
            totals=[sum(row) for row in valid]
            total=statistics.mean(totals) if totals else 0
            for i,label in enumerate(labels):
                point=describe([row[i] for row in valid])
                table.append(dict(round=name, stage=label, **point,
                                  share_percent=100*point["mean_ms"]*1e6/total if total else ""))
            table.append(dict(round=name,stage="Total",**describe(totals),share_percent=100 if total else ""))
        tables[group]=table
        write(out/f"{group}-breakdown.csv",table)
    keys=sorted({key for row in seg["all"] for key in row["aux"]} |
                {"nested_b_ref", "pure_ipc", "proxy_raw_processing", "native_buffer_memorycopy"})
    auxiliary=[]
    for name, rows in seg.items():
        auxiliary.extend(dict(round=name,stage=key,**describe([r["aux"][key] for r in rows
                         if r["aux"].get(key) is not None])) for key in keys)
    write(out/"auxiliary.csv",auxiliary)
    v2=(root.parents[1]/"v2/20261201-v2-kvm/summary/breakdown-summary.csv")
    old={r["stage"].upper():float(r["mean_ms"]) for r in read(v2) if r["mode"]=="hot"}
    comparison=[dict(stage=r["stage"],v2_mean_ms=old[r["stage"]],v21_mean_ms=r["mean_ms"])
                for r in tables["five"] if r["round"]=="all" and r["stage"]!="Total"]
    write(out/"comparison.csv",comparison)
    checked={}
    for name, rows in seg.items():
        for row in rows:
            ts=row["timestamps_ns"]
            lengths={"m03":ts["p3"]-ts["p2"],"m04":ts["p4"]-ts["p3"],
                     "m05":ts["t1"]-ts["p4"],"get":ts["b2"]-ts["b1"],
                     "put":ts["b6"]-ts["b5"],"five":ts["t1"]-ts["t0"]}
            assert all(sum(values)==lengths[group] and min(values)>=0
                       for group,values in row["segments"].items())
        checked[name]={"count":len(rows), "all_groups":sum(len(r["segments"])==6 for r in rows),
                       **{key:sum(r["verdict"].get(key) is True for r in rows)
                          for key,value in rows[0]["verdict"].items() if isinstance(value,bool)},
                       "executor_concurrency_1":sum(r["verdict"]["executor"]=="1" for r in rows),
                       "custom_executor_disabled":sum(r["verdict"]["use_custom"]=="0" for r in rows)}
    (out/"verification.json").write_text(json.dumps(checked,indent=2)+"\n")
    charts=out/"charts"
    charts.mkdir(exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    def bars(name, rows, title, share=False):
        selected=[r for r in rows if r["round"]=="all" and r["stage"]!="Total" and r["n"]]
        fig, ax=plt.subplots(figsize=(9,4.5))
        values=[r["mean_ms"] for r in selected]
        rect=ax.barh([r["stage"] for r in selected],values,color="#117c83")
        ax.invert_yaxis()
        ax.bar_label(rect,labels=[f"{v:.3f} ms"+(f"  ({r['share_percent']:.1f}%)" if share else "")
                                 for v,r in zip(values,selected)],padding=4)
        ax.set(xlim=(0,max(values)*1.42),xlabel="Mean (ms)",title=title)
        fig.tight_layout()
        fig.savefig(charts/f"{name}.png",dpi=160)
        plt.close(fig)
    for name in ("m03","m04","m05"):
        bars(name,tables[name],name.upper()+" hot path",True)
    bars("put-internals",[r for r in auxiliary if r["stage"] in
                          ("create","wlatch","copy","seal","unwlatch")],"DataSystem PUT operations")
    fig,ax=plt.subplots(figsize=(8,4))
    x=list(range(5))
    ax.bar([i-.19 for i in x],[r["v2_mean_ms"] for r in comparison],.38,label="V2")
    ax.bar([i+.19 for i in x],[r["v21_mean_ms"] for r in comparison],.38,label="V2.1")
    ax.set(xticks=x,xticklabels=[r["stage"] for r in comparison],ylabel="Mean (ms)",
           title=f"Diagnostic stages | V2.1 probe overhead {next(r['relative_percent'] for r in overhead if r['round']=='all'):+.1f}%")
    ax.legend()
    fig.tight_layout()
    fig.savefig(charts/"v2-comparison.png",dpi=160)
    plt.close(fig)


if __name__=="__main__":
    main()
