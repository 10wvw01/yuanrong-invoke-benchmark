"""Render the same audited edge table to Mermaid and independent SVG/HTML."""
from collections import Counter, defaultdict
import csv
import html
import json
from pathlib import Path
import statistics
from xml.etree import ElementTree as ET

from analyze import STAGES, output_csv as write_csv, read_jsonl, stats

TITLE = "openYuanrong V2.3 无状态函数嵌套调用及函数实例复用时延实验报告"
GROUP = {"benchmark":"G0","path":"G1","basic":"G2","function-system":"G3",
         "data-system":"G4","completion":"G5","control":"G0-control",
         "completion-control":"G0-control-G5","function-control":"G0-control-G3"}
GLOSSARY = "https://docs.openyuanrong.org/zh-cn/latest/reference/glossary.html"
STATELESS = "https://docs.openyuanrong.org/zh-cn/latest/multi_language_function_programming_interface/development_guide/stateless_function/index.html"
S = "function-system"
B = "basic"
D = "data-system"
C = "completion"
METRIC_GROUPS = {
    "five-breakdown.csv":(B,(*STAGES,"Total")),
    "cold-start-breakdown.csv":(S,("S01","S02","S02_LOCAL","S03","S03_DISPATCH","S04_REQ","S04",
                                  "S05_REQ","S05","S06","S06_RESP","S04_RESP","S07_BOOTSTRAP","S07",
                                  "S07_REG","S08","S08_READY","S08_NOTIFY","S_CREATE","S_READY_INVOKE")),
    "m03-breakdown.csv":(S,("D03","D04","D05","D05_Actor","D06","D07","D08","D04-D06")),
    "m04-breakdown.csv":(B,("B01","B02","B03","B04","B05")),
    "m05-breakdown.csv":(C,("R01","R02","R03","R04","R05","R06","R07","R08","R09",
                           "R09_INCLUSIVE","R10","R03-R05","A_WAIT","R_SRC_TAIL","R_FETCH_PREP","R_FETCH_TAIL",
                           "R_DECODE_PREP","R_DECODE_TAIL")),
    "pooling-reference.csv":(B,("DISPATCH","COMPUTE","DATA","PRODUCTION","B_COMPLETE","M05","Total")),
    "pre-breakdown.csv":(B,("PRE01","PRE02","PRE03")),
    "put-breakdown.csv":(D,("PUT01","PUT02","PUT03","DS_GET")),
}
DERIVED = {"B05","R10","COMPUTE","DATA"}
INFO = {
    "PRE01":("driver","a_entry"),"PRE02":("gen_start","gen_end"),"PRE03":("put_a_start","put_a_end"),
    "M01":("t0","p1"),"M02":("p1","p2"),"M03":("p2","p3"),"M04":("p3","p4"),"M05":("p4","t1"),
    "S01":("p1","create_async"),"S02":("create_async","create_local"),"S02_LOCAL":("create_local","scheduler"),
    "S03":("scheduler","deploy_local"),"S03_DISPATCH":("deploy_local","deploy_send"),
    "S04_REQ":("deploy_send","deploy_recv"),"S04":("deploy_recv","agent_send"),
    "S05_REQ":("agent_send","manager_recv"),"S05":("manager_recv","manager_prepare"),
    "S06":("manager_prepare","manager_started"),"S06_RESP":("manager_started","agent_response"),
    "S04_RESP":("agent_response","deploy_response"),"S07_BOOTSTRAP":("deploy_response","runtime_init"),
    "S07":("runtime_init","runtime_init_end"),"S07_REG":("runtime_init_end","init_send"),
    "S08":("init_send","init_result"),"S08_READY":("init_result","create_ready"),
    "S_READY_INVOKE":("create_ready","p2"),
    "D03":("p2","submit"),"D04":("submit","px_recv"),"D05":("px_recv","px_send"),
    "D06":("px_send","d2"),"D07":("d2","general"),"D08":("general","p3"),
    "B01":("get_start","get_end"),"B02":("loop_start","loop_end"),
    "B03":("append_start","append_end"),"B04":("put_start","put_end"),
    "B05":("p3","p4"),"R01":("p4","completion_alloc"),"R02":("completion_alloc","completion_put_end"),
    "R_SRC_TAIL":("completion_put_end","r2"),"R03":("r2","px_result_recv"),
    "R04":("px_result_recv","px_result_send"),"R05":("px_result_send","r3"),
    "R06":("r3","ready"),"R07":("ready","a_wait_before_end"),
    "R_FETCH_PREP":("a_wait_before_end","completion_dsget"),
    "R08":("completion_dsget","completion_dsget_end"),
    "R_FETCH_TAIL":("completion_dsget_end","a_get_end"),"R09_INCLUSIVE":("a_get_end","t1"),
    "R09":("decode_start","decode_end"),"R_DECODE_PREP":("a_get_end","decode_start"),
    "R_DECODE_TAIL":("decode_end","t1"),
}
LABELS = {"DR":"Driver","A":"Worker A","PX":"Function Proxy","LS":"Local Scheduler",
          "AG":"Function Agent","RM":"Runtime Manager","BW":"Worker B","DS":"Data System"}
BEFORE = [
    ("计时外","DR","A","Driver 发起 A，至函数体入口",B,"PRE01"),
    ("计时外","A","A","生成 10 KB 随机 ASCII",B,"PRE02"),
    ("计时外","A","DS","PUT 10 KB，返回 ref1（API 往返）",B,"PRE03"),
    ("M01","A","A","构建异步 Invoke 请求",B,"M01"),
]
COLD_START = [
    ("M02","A","A","查找实例并提交 Create",S,"S01"),
    ("M02","A","PX","Create 提交至 Proxy 本地分配实例 ID",S,"S02"),
    ("M02","PX","LS","实例 ID 分配至本地调度入口",S,"S02_LOCAL"),
    ("M02","LS","LS","资源选择、状态推进至部署决策",S,"S03"),
    ("M02","LS","LS","部署决策交给 Agent 管理 Actor",S,"S03_DISPATCH"),
    ("M02","LS","AG","部署请求（日志观测边界）",S,"S04_REQ"),
    ("M02","AG","AG","准备代码与运行环境",S,"S04"),
    ("M02","AG","RM","StartInstance 请求（同一进程）",S,"S05_REQ"),
    ("M02","RM","RM","Runtime 创建准备",S,"S05"),
    ("M02","RM","BW","创建 Worker B，至启动成功日志",S,"S06"),
    ("M02","RM","AG","Runtime 启动结果返回（同一进程）",S,"S06_RESP"),
    ("M02","AG","LS","部署结果返回（日志观测边界）",S,"S04_RESP"),
    ("M02","BW","BW","部署响应至原生初始化入口（含进程引导）",S,"S07_BOOTSTRAP"),
    ("M02","BW","BW","初始化 Runtime 及客户端",S,"S07"),
    ("M02","BW","PX","Runtime 初始化之后至 Proxy 发 Init（含连接注册）",S,"S07_REG"),
    ("M02","PX","BW","Init Call 与结果回执（闭环）",S,"S08"),
    ("M02","PX","A","Init 回执至 A 确认实例就绪",S,"S08_READY"),
    ("M02","A","A","确认就绪后选择实例并准备 Invoke",S,"S_READY_INVOKE"),
]
AFTER = [
    ("M03","A","A","发送准备至 gRPC 消息序列化入口",S,"D03"),
    ("M03","A","PX","gRPC 消息序列化入口至 Proxy Invoke 处理",S,"D04"),
    ("M03","PX","PX","接收后路由、Actor 交接和转发",S,"D05"),
    ("M03","PX","BW","Proxy 转发至 B 收到业务 Call",S,"D06"),
    ("M03","BW","PX","Call 接收确认（异步回执）",S,"ACK"),
    ("M03","BW","BW","接收后调度至执行 Handler",S,"D07"),
    ("M03","BW","BW","Runtime 执行准备",S,"D08"),
    ("M04","BW","DS","GET 10 KB（API 往返）",B,"B01"),
    ("M04","BW","BW","循环累加 1～20000",B,"B02"),
    ("M04","BW","BW","追加 10 KB 字符 B",B,"B03"),
    ("M04","BW","DS","PUT 20 KB（API 往返）",B,"B04"),
    ("M04","BW","BW","输入校验及其他业务开销（同样本余量）",B,"B05"),
    ("M05","BW","BW","返回准备、序列化与引用处理",C,"R01"),
    ("M05","BW","DS","completion PUT（分配、填充及发布）",C,"R02"),
    ("M05","BW","BW","completion 发布后构建完成通知",C,"R_SRC_TAIL"),
    ("M05","BW","PX","提交完成通知至 Proxy CallResult 处理",C,"R03"),
    ("M05","PX","PX","完成通知处理及路由",C,"R04"),
    ("M05","PX","A","Proxy 转发至 A 通知处理",C,"R05"),
    ("M05","A","A","通知处理、引用管理与标记就绪",C,"R06"),
    ("M05","A","A","结果就绪至等待解除",C,"R07"),
    ("M05","A","A","等待解除后准备获取 completion",C,"R_FETCH_PREP"),
    ("M05","A","DS","completion GET（Data System 客户端往返）",C,"R08"),
    ("M05","A","A","客户端取回之后的原生结果收尾",C,"R_FETCH_TAIL"),
    ("M05","A","A","原生 GET 返回至反序列化入口",C,"R_DECODE_PREP"),
    ("M05","A","A","反序列化及恢复 ObjectRef",C,"R09"),
    ("M05","A","A","反序列化返回至同步 GET 返回",C,"R_DECODE_TAIL"),
]
UNMEASURED = {"ACK":"未测，缺少 B 发回执的唯一边界"}
OLD_REMEDIATION = {
    "gil":("GIL获取","仅预检","D08"),
    "d4":("C++ Runtime执行准备","仅专项","D08 路径证据"),
    "latch":("WLatch／加锁及写入","仅预检","PUT02"),
    "latch_end":("WLatch","仅预检","PUT02"),
    "unlatch":("UnWLatch","仅预检","PUT03"),
    "u4":("UnWLatch／PUT SDK收尾","仅预检","PUT03"),
    "dsput":("Create／completion Create","仅专项","PUT02／R02 的对象 ID 核验"),
    "u2":("Create／completion Create","仅预检","PUT02／R02"),
    "copy":("数据视图填充","仅预检","PUT02"),
    "u3":("数据视图填充","仅专项","PUT02／PUT03 共用边界"),
    "seal":("对象发布／completion Seal","仅预检","PUT03／R02"),
    "seal_end":("对象发布／completion Seal","仅预检","PUT03／R02"),
    "get":("GET就绪判断前处理","仅专项","B01／R08 的对象 ID 核验"),
    "wait_before_end":("GET就绪判断前处理","仅专项","R07 等待解除"),
    "remove":("RemoveRequest","仅预检","R06"),
    "remove_end":("RemoveRequest","仅预检","R06"),
    "r1":("Python返回前开销","撤销","R01"),
    "p1":("五阶段请求提交","保留","M01／M02"),
    "p2":("五阶段实际调用指令","保留","M02／M03"),
}


def output_csv(path, rows):
    write_csv(path, [dict(row, experiment_version="V2.3") for row in rows])


def table_rows(data, profile, metrics, state=None):
    for st in (("cold","hot") if state is None else (state,)):
        for rid in (1,2,3,"all"):
            samples = [s for s in data if s["profile"]==profile and s["state"]==st and
                       (rid=="all" or rid==s["round_id"])]
            for metric in metrics:
                stat = stats(s["durations"].get(metric) for s in samples)
                status = "NOT_MEASURED" if not stat["sample_count"] else ("DERIVED" if metric in DERIVED else "MEASURED")
                yield dict(round_id=rid,cold_or_hot=st,probe_group=GROUP[profile],metric=metric,
                           status=status,**stat)


def edges(data,state):
    start = COLD_START if state=="cold" else [("M02","A","A","选择当前可复用的 B 实例",B,"M02")]
    result = []
    for i,(phase,src,dst,op,group,metric) in enumerate(BEFORE+start+AFTER,1):
        samples = [s for s in data if s["profile"]==group and s["state"]==state]
        stat = stats(s["durations"].get(metric) for s in samples)
        start_event,end_event = INFO.get(metric,("d2","px_ack"))
        evidence = (UNMEASURED[metric] if metric in UNMEASURED else
                    f"{samples[0]['source'].rsplit('/',2)[0]}/round-*/events.jsonl；audited-samples.jsonl 的 {metric}" if samples
                    else "正式样本缺失")
        if not stat["sample_count"] and metric not in UNMEASURED:
            evidence = f"未测，无唯一且符合时序的边界。{evidence}"
        result.append(dict(edge_id=f"{state[0].upper()}{i:02d}",cold_or_hot=state,stage=phase,
                           sender=LABELS[src],receiver=LABELS[dst],operation=op,start_event=start_event,
                           end_event=end_event,mean_ms=stat["mean_ms"],p50_ms=stat["p50_ms"],p95_ms=stat["p95_ms"],
                           p99_ms=stat["p99_ms"],sample_count=stat["sample_count"],probe_group=GROUP[group],
                           measurement_status=("NOT_MEASURED" if not stat["sample_count"] else
                           "DERIVED" if metric in DERIVED else "MEASURED"), evidence=evidence))
    return result


def label(row):
    value = row["mean_ms"]
    suffix = f'{value:.6f} ms（n={row["sample_count"]}）' if value is not None else row["evidence"].split("。")[0]
    return f'{row["edge_id"]}  {row["operation"]}  {suffix}'


def stage_label(data,state,stage):
    if stage=="M01":
        return "T0：Worker A 即将调用 target.invoke()　·　M01"
    if stage.startswith("M"):
        stat = stats(r["durations"].get(stage) for r in data if r["profile"]==B and r["state"]==state)
        return f'{stage}　阶段 Mean {fmt(stat["mean_ms"])} ms（G2，n={stat["sample_count"]}）'
    return "计时外"


END = "T1：yr.get(completion) 返回，结束计时"
WAIT = "A 从 invoke 返回后进入同步 GET。阻塞区间与 B 的调用、执行和结果发布重叠。"


def diagram(data,state,rows,folder):
    participants = {k:v for k,v in LABELS.items() if any(v in (r["sender"],r["receiver"]) for r in rows)}
    codes = {v:k for k,v in participants.items()}
    title = "openYuanrong V2.3 " + ("冷态调用链" if state=="cold" else "热态调用链")
    mmd = ["---", f"title: {title}", "---",'%%{init: {"theme":"base","themeVariables":{"primaryColor":"#e5f1ef","actorBkg":"#e5f1ef","actorBorder":"#1b625b","signalColor":"#1b625b","noteBkgColor":"#e6edf6"}}}%%',
           "sequenceDiagram",*(f"    participant {k} as {v}" for k,v in participants.items())]
    visible = []
    stage = None
    for row in rows:
        if row["stage"]!=stage:
            stage = row["stage"]
            notice = stage_label(data,state,stage)
            mmd.append(f"    Note over A,BW: {notice.replace(':','：')}")
            visible.append(("note",notice))
        if row["operation"].startswith("发送准备"):
            mmd.append(f"    Note over A: {WAIT}")
            visible.append(("note",WAIT))
        mmd.append(f'    {codes[row["sender"]]}->>{codes[row["receiver"]]}: {label(row)}')
        visible.append(("edge",row))
    mmd.append(f"    Note over A: {END}")
    visible.append(("note",END))
    (folder/f"{state}-sequence.mmd").write_text("\n".join(mmd)+"\n")
    width = 1680 if state=="cold" else 1320
    height = 144+len(visible)*42
    svg = ET.Element("svg",xmlns="http://www.w3.org/2000/svg",viewBox=f"0 0 {width} {height}",
                     width=str(width),height=str(height),role="img")
    ET.SubElement(svg,"title").text = title

    def element(tag, **attrs):
        return ET.SubElement(svg,tag,{k.replace("_","-"):str(v) for k,v in attrs.items()})

    def text(x,y,message,**attrs):
        element("text",x=x,y=y,font_family="sans-serif",**attrs).text=message

    element("rect",width=width,height=height,fill="#fff")
    text(17,24,title,font_size=18,fill="#153d41")
    x = {key:round(110+i*(width-220)/(len(participants)-1)) for i,key in enumerate(participants)}
    for key,value in participants.items():
        xpos=x[key]
        element("line",x1=xpos,y1=85,x2=xpos,y2=height-23,stroke="#cadee0",stroke_dasharray="5 6")
        element("rect",x=xpos-94,y=44,width=188,height=40,rx=8,fill="#e5f1ef",stroke="#1b625b")
        text(xpos,70,value,text_anchor="middle",font_size=17,fill="#153d41")
    for i,(kind,value) in enumerate(visible):
        top=103+i*42
        if kind=="note":
            element("rect",x=17,y=top,width=width-34,height=31,rx=5,fill="#e6edf6")
            text(31,top+21,value,font_size=15,fill="#233d65")
            continue
        x1,x2=x[codes[value["sender"]]],x[codes[value["receiver"]]]
        y=top+30
        color="#1b625b"
        if x1==x2:
            side=1 if x1<width-278 else -1
            x2=x1+side*42
            element("path",d=f"M {x1} {y-8} H {x2} V {y+4} H {x1}",fill="none",stroke=color,stroke_width=2)
            tip=x1
            direction=-side
            y+=4
        else:
            element("line",x1=x1,y1=y,x2=x2,y2=y,stroke=color,stroke_width=2)
            tip=x2
            direction=1 if x2>x1 else -1
        element("polygon",points=f"{tip},{y} {tip-direction*9},{y-4} {tip-direction*9},{y+4}",fill=color)
        msg=label(value)
        mid=max(340,min(width-340,(x1+x2)/2))
        element("rect",x=mid-338,y=top+3,width=676,height=18,fill="#fff",fill_opacity=".92")
        text(mid,top+17,msg,font_size=14,text_anchor="middle",fill="#183237")
    markup=ET.tostring(svg,encoding="unicode")
    (folder/f"{state}-sequence.svg").write_text(markup+"\n")
    (folder/f"{state}-sequence.html").write_text(
        f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{title}</title>'
        f'<body><h1>{title}</h1>{markup}</body></html>\n')
    return markup


def fmt(value):
    return "—" if value is None else f"{value:.6f}"


def markdown_table(headers,rows):
    return "\n".join(["| "+" | ".join(headers)+" |","|"+"|".join("---" for _ in headers)+"|",
                       *["| "+" | ".join(str(x).replace("|","／") for x in row)+" |" for row in rows]])


def html_table(headers,rows):
    def cells(items,tag):
        return "".join(f"<{tag}>{html.escape(str(value))}</{tag}>" for value in items)
    return "<table><thead><tr>"+cells(headers,"th")+"</tr></thead><tbody>"+"".join(
           "<tr>"+cells(row,"td")+"</tr>" for row in rows)+"</tbody></table>"


def inventory(root,summary,data,preflight):
    symbols=json.loads((root/"environment/native-symbols.json").read_text())
    baseline=Path(__file__).resolve().parents[3]/"artifacts/v2.1/20261201-v21-r1"
    historical=Counter()
    historical_python=Counter()
    for f in baseline.glob("round-*/raw-events.jsonl"):
        for line in f.open():
            e=json.loads(line)
            (historical if e["probe_name"] in symbols else historical_python)[e["probe_name"]]+=1
    old_count=sum(1 for line in (baseline/"round-1/perf-attributes.log").read_text().splitlines() if line.startswith("yr21_"))
    probe_table=[]
    profile_mounts = defaultdict(set)
    paths = {"path":(preflight or root)/"path-verification",**{profile:root/"diagnostic"/profile for profile in (B,S,D,C)}}
    for profile, folder in paths.items():
        for attrs in folder.glob("round-*/perf-attributes.log"):
            for line in attrs.read_text().splitlines():
                if ":point_" in line and line.startswith("yr23_"):
                    probe = line.split(":point_",1)[1].split()[0].rstrip(":")
                    profile_mounts[probe].add(GROUP[profile])
    python_points = {
        "t0":("function_a","调用 target.invoke() 前","计时闭环 T0","保留","M01"),
        "t1":("function_a","yr.get(completion) 返回后","计时闭环 T1","保留","M05"),
        "p3":("function_b","诊断模式函数体入口","B 入口","保留","M03／M04"),
        "p4":("function_b","业务完成、返回前","B 业务完成","保留","M04／M05"),
        "r1":("FunctionHandler.__invoke_stateless_function","返回至 SDK 后","Python 返回前开销","撤销","R01"),
    }
    for name, values in symbols.items():
        groups = profile_mounts[name]
        default_action = "仅预检" if groups=={"G1"} else "仅专项" if groups else "撤销"
        purpose,action,metric=OLD_REMEDIATION.get(name,("参考本符号及取参定义",default_action,"按实际探针组"))
        probe_table.append(dict(probe=name,symbol=values["symbol"],offset=values["offset"],position=values["position"],
                                original_purpose=purpose,action=action,metric=metric,groups="/".join(sorted(groups)),
                                historical_hot_events=historical[name]))
    for name,(symbol,position,purpose,action,metric) in python_points.items():
        probe_table.append(dict(probe=name,symbol=symbol,offset="",position=position,
                                original_purpose=purpose,action=action,metric=metric,groups="",
                                historical_hot_events=historical_python[name]))
    output_csv(summary/"probe-inventory.csv",probe_table)
    rows=[dict(group="V2.1 全量",state="hot",native_physical=old_count,native_events_per_call=sum(historical.values())/300,
               python_exported_events_per_call=sum(historical_python.values())/300,
               python_distinct_clock_reads_per_call=None,samples=300)]
    for profile in GROUP:
        for state in ("cold","hot"):
            sample=[r for r in data if r["profile"]==profile and r["state"]==state]
            if not sample:
                continue
            name={"path":"path-verification","benchmark":"benchmark","control":"probe-overhead/control"}.get(profile,f"diagnostic/{profile}")
            folder=(preflight if profile == "path" and preflight else root)/name
            setups=[json.loads(f.read_text())["physical_probes"] for f in folder.glob("round-*/capture.json")]
            rows.append(dict(group=GROUP[profile],state=state,native_physical="/".join(map(str,sorted(set(setups)))) or 0,
                        native_events_per_call=statistics.mean(r["native_count"] for r in sample),
                        python_exported_events_per_call=statistics.mean(r["python_count"] for r in sample),
                        python_distinct_clock_reads_per_call=statistics.mean(r["python_clock_count"] for r in sample),
                        samples=len(sample)))
    output_csv(summary/"probe-counts.csv",rows)
    return rows


def components(summary,data):
    pre=[r for r in data if r["profile"]=="path"]
    def count(state,k):
        return sum(r["state"]==state and r["verdict"].get(k) for r in pre)
    processes={
      "Driver":("调用发起","python3.11","见 manifest","调用","调用","Driver","Worker A","run.py","call","PRE01","MEASURED"),
      "Worker A":("Python SDK 与原生 Runtime","python3.11","每作业 identity.json","调用","复用","Driver","Function Proxy","task_submitter.cpp","SubmitFunction / SendInvokeReq","P1/P2 和 SDK 请求日志","MEASURED"),
      "Function Proxy":("InvocationHandler / InstanceProxy Actor","function_proxy","2991254",f'{count("cold","proxy")}/10',f'{count("hot","proxy")}/10',"Worker A/B","Worker B/A","invocation_handler.cpp / request_dispatcher.cpp","Invoke / TriggerCall / CallResult","同 Request ID，Actor 交接和转发日志","MEASURED"),
      "Local Scheduler":("节点本地资源选择与实例控制","function_proxy","2991254",f'{count("cold","local_creation")}/10',"实例复用，未重新创建","Function Proxy","Function Agent","framework_impl.cpp / instance_ctrl_actor.cpp","SelectFeasible / DeployInstance","Create ID + B Instance ID + Agent 启动响应","MEASURED"),
      "Domain Scheduler":("域级调度 / 回收","function_master","2990401","本地成功分支，未转发创建","无新建请求","Local Scheduler","Domain Scheduler","instance_ctrl_actor.cpp / domain_sched_srv_actor.cpp","RetryForwardSchedule / TryCancelSchedule","本地分配成功与转发条件；回收另有 Cancel 日志","NOT_APPLICABLE"),
      "Function Scheduler":("调度统称或额外部署层","未解析","—","无独立进程，额外逻辑待确认","额外逻辑待确认","—","—","global_sched_driver.cpp","DomainSchedulerLauncher","搜索本次拓扑和部署进程；未覆盖泛称下的所有路径","UNVERIFIED"),
      "Function Master":("全局管理和回收","function_master","2990401","回收日志在计时后","回收日志在计时后","—","—","instance_manager_actor.h","KillInstanceWithLocalAddr","回收事件已关联；计时内后台事件未计入","NOT_APPLICABLE"),
      "Function Agent":("部署和 Runtime 生命周期","function_agent","2991349",f'{count("cold","local_creation")}/10',"同一 B，无部署","Local Scheduler","Runtime Manager","agent_service_actor.cpp","DeployInstance / StartRuntime","B Instance/Runtime ID 一致","MEASURED"),
      "Runtime Manager":("进程启动管理器","function_agent","2991349",f'{count("cold","local_creation")}/10',"同一 B，无启动","Function Agent","Worker B","runtime_manager.cpp / runtime_executor.cpp","StartInstance / StartRuntime","Agent 内 PID，线程 TID 与 Runtime ID","MEASURED"),
      "Worker B":("原生执行器及 Python Handler","python3.11","每作业 identity.json",f'{count("cold","inline")}/10 直接执行',f'{count("hot","inline")}/10 直接执行',"Function Proxy","Data System","invoke_adaptor.cpp / execution_manager.cpp","CallHandler / DoHandle","inline 分支且接收和业务 TID 相同","MEASURED"),
      "Data System":("DataSystem Client / Data Worker","python3.11 / datasystem_worker","Worker PID / 2990894",f'{count("cold","data_get")}/10 GET',f'{count("hot","data_get")}/10 GET',"Worker A/B","Data System","datasystem_object_store.cpp","CreateBuffer / Get","对象 ID 关联客户端探针；Data Worker 逐 RPC 未覆盖","MEASURED"),
    }
    cols="component logical_module process_name pid cold_participation hot_participation caller callee source_file source_symbol runtime_evidence verification_status".split()
    rows=[dict(zip(cols,(name,*v))) for name,v in processes.items()]
    output_csv(summary/"component-paths.csv",rows)
    return rows


def build(root,summary,data,preflight):
    all_metrics={}
    output_csv(summary/"summary.csv",[r for profile in GROUP if profile!="path" for r in table_rows(data,profile,("Total",))])
    for name,(profile,metrics) in METRIC_GROUPS.items():
        rows=list(table_rows(data,profile,metrics,"cold" if name=="cold-start-breakdown.csv" else None))
        output_csv(summary/name,rows)
        all_metrics[name]=rows
    overhead=[]
    for group in (B,S,D,C):
        for state in ("cold","hot"):
            for round_id in (1,2,3,"all"):
                selection=[x for x in data if x["state"]==state and (round_id=="all" or round_id==x["round_id"])]
                control_profile = {S:"function-control",C:"completion-control"}.get(group,"control")
                if not any(x["profile"]==control_profile for x in selection):
                    control_profile = "control"
                control=stats(x["durations"]["Total"] for x in selection if x["profile"]==control_profile)
                diag=stats(x["durations"]["Total"] for x in selection if x["profile"]==group)
                base,val=control["mean_ms"],diag["mean_ms"]
                overhead.append(dict(probe_group=GROUP[group],cold_or_hot=state,round_id=round_id,
                                     control_group=GROUP[control_profile],control_n=control["sample_count"],diag_n=diag["sample_count"],
                                     control_mean_ms=base,diag_mean_ms=val,
                                     overhead_percent=((val-base)/base*100 if val is not None and base else None)))
    output_csv(summary/"probe-overhead.csv",overhead)
    probecounts=inventory(root,summary,data,preflight)
    paths=components(summary,data)
    pre=[r for r in data if r["profile"]=="path"]
    manifest = json.loads((root/"manifest.json").read_text())
    verification={
        "experiment_version":manifest["experiment_version"],
        "manifest_status":manifest["status"],
        "benchmark_counts":{state:sum(r["profile"]=="benchmark" and r["state"]==state for r in data) for state in ("cold","hot")},
        "diagnostic_counts":{},
        "path_counts":{},
        "failed_attempts":[str(p.relative_to(root)) for p in root.glob("raw/failed-attempts/*")],
        "unstable_warmup":[dict(profile=r["profile"],round_id=r["round_id"],job_id=r["job_id"])
                           for r in data if r["state"]=="hot" and r["sample_id"]==1 and not r["warmup_stable"]],
        "clock_conversion_max_observed_bound_ns":max((r["log_calibration_error_max_ns"] or 0 for r in data if "log_calibration_error_max_ns" in r),default=0),
    }
    for group in (B,S,D,C):
        verification["diagnostic_counts"][GROUP[group]]={}
        for state in ("cold","hot"):
            rows=[r for r in data if r["profile"]==group and r["state"]==state]
            verification["diagnostic_counts"][GROUP[group]][state]=dict(
                attempted=len(rows),closed=sum(r["verdict"]["five_closed"] for r in rows),
                verdict_true_counts=dict(Counter(key for r in rows for key,v in r["verdict"].items() if v is True)))
    for state in ("cold","hot"):
        rows=[x for x in pre if x["state"]==state]
        verification["path_counts"][state]=dict(samples=len(rows),**Counter(key for r in rows for key,v in r["verdict"].items() if v is True))
    (summary/"verification.json").write_text(json.dumps(verification,ensure_ascii=False,indent=2)+"\n")
    comparison = loop_comparison(root, summary, data)
    baseline = Path(__file__).resolve().parents[3] / manifest["baseline_run"]
    with (baseline/"summary/measurement-remediation.csv").open(newline="") as stream:
        remediation = []
        for row in csv.DictReader(stream):
            row["v23_action"] = row.pop("v22_action")
            row["v23_metric"] = row.pop("v22_metric")
            remediation.append(row)
    output_csv(summary/"measurement-remediation.csv", remediation)
    all_edges=[]
    svgs={}
    for state in ("cold","hot"):
        selected=edges(data,state)
        svgs[state]=diagram(data,state,selected,summary)
        all_edges.extend(selected)
    output_csv(summary/"sequence-edges.csv",all_edges)
    recheck = overhead_recheck(root, summary, manifest)
    write_reports(root,summary,data,all_metrics,overhead,paths,probecounts,verification,comparison,svgs,recheck)


def loop_comparison(root, summary, data):
    manifest = json.loads((root/"manifest.json").read_text())
    repo = Path(__file__).resolve().parents[3]
    baseline = repo / manifest["baseline_run"] / "summary"
    inputs = ("summary.csv", "five-breakdown.csv", "m04-breakdown.csv")
    old = {}
    for name in inputs:
        with (baseline/name).open(newline="") as stream:
            for row in csv.DictReader(stream):
                if row["round_id"] == "all" and row["probe_group"] in ("G0", "G2"):
                    old[row["probe_group"], row["cold_or_hot"], row["metric"]] = row

    headers = ["指标", "V2.2（1000次）", "V2.3（20000次）", "增量", "增幅"]
    labels = {"cold": "冷态", "hot": "热态"}
    columns = {"mean_ms": "Mean", "p50_ms": "P50", "p95_ms": "P95", "p99_ms": "P99"}
    groups = (("benchmark", "Total", "G0 端到端", columns),
              *((B, metric, f"G2 {metric}", ("mean_ms",)) for metric in (*STAGES, "B02")))
    records = []
    for profile, metric, name, keys in groups:
        for state in labels:
            historical = old[GROUP[profile], state, metric]
            current = stats(row["durations"].get(metric) for row in data
                            if row["profile"] == profile and row["state"] == state)
            for key in keys:
                before = float(historical[key])
                after = current[key]
                change = None if after is None else after - before
                pct = "—" if change is None or before == 0 else f"{change/before:+.2%}"
                records.append((f"{labels[state]} {name} {columns[key]} (ms)",
                                fmt(before), fmt(after), fmt(change), pct))

    by_label = {row[0]: row for row in records}
    conclusion_parts = []
    for subject in ("G2 B02", "G0 端到端"):
        cold, hot = (by_label[f"{labels[state]} {subject} Mean (ms)"] for state in labels)
        label = "B02 循环区间" if subject.endswith("B02") else "无探针端到端"
        conclusion_parts.append(f"{label}均值相对 V2.2 的变化为冷态 {cold[-1]}、热态 {hot[-1]}")
    conclusion = "。".join(conclusion_parts) + "。"
    write_csv(summary/"loop-comparison.csv", [dict(zip(headers, row)) for row in records])
    (summary/"comparison.csv").write_bytes((summary/"loop-comparison.csv").read_bytes())
    (summary/"loop-comparison.md").write_text(
        "# openYuanrong V2.3 与 V2.2 循环对照\n\n"
        "G0 使用无探针端到端统计（每版 30 冷、3000 热）。"
        "G2 指标使用基础诊断（每版 30 冷、300 热）。增幅以 V2.2 为分母。\n\n"
        + markdown_table(headers, records) + "\n\n" + conclusion
        + "\n\n端到端指标同时包含调度、对象操作、结果等待及运行波动。"
        "B02 为 Worker B 的循环区间，可直接观察累加负载的变化。\n")
    return headers, records, conclusion


def overhead_recheck(root, summary, formal):
    folder = root/"raw/overhead-recheck"
    if not (folder/"manifest.json").is_file():
        return []
    manifest = json.loads((folder/"manifest.json").read_text())
    if manifest["status"] != "capture-complete" or manifest["code_commit"] != formal["code_commit"]:
        raise ValueError("专项开销补采不完整或采集代码不同")
    if manifest["environment"]["native_binaries"] != formal["environment"]["native_binaries"]:
        raise ValueError("专项开销补采使用了不同的原生二进制")

    comparisons = ((D, "control"), (C, "completion-control"))
    rows = []
    for diagnosis, control in comparisons:
        measurements = {}
        for profile, location in ((diagnosis, "diagnostic"), (control, "probe-overhead")):
            for round_id in (1, 2, 3):
                records = read_jsonl(folder/location/profile/f"round-{round_id}"/"verified-samples.jsonl")
                for state, count in (("cold", 10), ("hot", 100)):
                    elapsed = [r["duration_ns"] for r in records if r["state"] == state]
                    if len(elapsed) != count:
                        raise ValueError(f"专项开销补采样本数不符 {profile} {round_id} {state}")
                    measurements[profile, round_id, state] = elapsed
                if not all(r["validated"] for r in records):
                    raise ValueError(f"专项开销补采业务校验失败 {profile} {round_id}")

        for state in ("cold", "hot"):
            for round_id in (1, 2, 3, "all"):
                rounds = (1, 2, 3) if round_id == "all" else (round_id,)
                base, diag = (stats(value for rid in rounds for value in measurements[profile, rid, state])
                              for profile in (control, diagnosis))
                base_ms, diag_ms = base["mean_ms"], diag["mean_ms"]
                rows.append(dict(probe_group=GROUP[diagnosis], cold_or_hot=state, round_id=round_id,
                                 control_group=GROUP[control], control_n=base["sample_count"],
                                 diag_n=diag["sample_count"], control_mean_ms=base_ms, diag_mean_ms=diag_ms,
                                 overhead_percent=(diag_ms/base_ms-1)*100))
    output_csv(summary/"probe-overhead-recheck.csv", rows)
    return rows


def write_reports(root,summary,data,metrics,overhead,paths,probes,audit,comparison,svgs,recheck):
    sections=[]
    sections.append(("1. 实验目标及配置",[
        "沿用 V2.2 的 0.10.0 单节点进程部署与 KVM 主机。A/B 各 400m CPU、256 MB，实例并发度 1，重试 0。串行嵌套调用，A PUT 随机 ASCII 10 KB，B GET、循环累加 1～20000、追加 10 KB 并 PUT 20 KB。B 返回 [ref2]。校验在 T1 后读取原对象和结果对象。",
        "T0 位于 Worker A 调用 target.invoke() 前。T1：yr.get(completion) 返回，结束计时。Driver 调用 A、A 生成数据及首次 PUT 分列 PRE01～03，均在计时外。",
    ],None))
    sections.append(("2. 官方组件术语及真实调用路径",[
        "Driver 是应用入口进程。Worker 是函数实例进程，Runtime 是进程内的执行环境。Function System 管理和调度实例，Data System 管理 Object，ObjectRef 提供 Future 引用并参与跨进程引用计数。SDK FunctionProxy 构建调用，Function Proxy 进程接收和转发消息。LiteBus Actor 属于组件内部执行模型。A/B 业务均为无状态函数。",
        "冷态先走 Create，再发业务 Invoke。Create 和 Invoke 使用不同请求 ID，经 B Instance ID 和 Runtime ID 关联。热态复用已就绪的 A/B 进程。Function Proxy 收到请求后交接给 B 的 InstanceProxy Actor，再由 RequestDispatcher 转发，记录的 TID 发生变化；入队与出队边界仍待测。B 的一般执行器命中直接执行分支，接收线程和 B 函数体 TID 一致。",
        "Local Scheduler 位于 function_proxy，Runtime Manager 位于 function_agent。Domain Scheduler 的创建转发由本地资源或亲和性失败触发。该批次命中本地成功，回收阶段另有 Domain Scheduler 的取消消息。Function Scheduler 若指所有调度模块，则本地调度已证实参与；额外同名逻辑的证据不足。",
        f"官方文档 [词汇表]({GLOSSARY}) · [无状态函数]({STATELESS})",
    ],(["组件","冷态","热态","证据状态"],[(p["component"],p["cold_participation"],p["hot_participation"],p["verification_status"]) for p in paths])))
    sections.append(("3. 精简前后探针变化",[
        "基本诊断只挂两处原生阶段边界。G3、G4、G5 分开采样。G1 保留旧探针以验证所走分支。业务 PUT 仅输出三段，填充结束只作为创建写入与发布收尾的共用边界。",
        "12 项处理：GIL 与 C++ 准备并入 Runtime 执行准备；WLatch、Create、数据视图填充、加锁及数据写入并入对象创建和写入；UnWLatch 与 PUT SDK 收尾并入发布；GET 就绪前处理并入 GET；Python 返回前开销并入 B 结果处理；RemoveRequest 并入 A 结果前处理；completion Create 并入完整 completion PUT。completion Seal 仅在历史全量路径预检时存在。",
        "物理数量指实际挂载的原生事件点。原生触发均值按 T0～T1、A/B 两个 PID 计。Python 列为导出的时间戳事件，包含计时外 Driver/A 标记。G0 无原生探针，Python 仅 T0/T1。",
    ],(["探针组","状态","原生物理点","原生触发/调用","Python 导出/调用"],
       [(r["group"],r["state"],r["native_physical"],f'{r["native_events_per_call"]:.2f}',f'{r["python_exported_events_per_call"]:.2f}') for r in probes])))
    bench=list(table_rows(data,"benchmark",["Total"]))
    sections.append(("4. 冷态及热态正式性能基线",[
        "每轮前 9 个冷态作业独立回收 A/B，第 10 个保留至预热和热态采样结束。每次调用校验三种 Object ID 独立，SDK 原生日志逐条复核 PID 与 Runtime ID。实例身份和清理状态在每作业 identity.json 中。",
        "百分位采用线性插值（Type 7），StdDev 为样本标准差。冷态按 Mean、P50、Min、Max 和原始分布解释，30 条样本的 P99 仅作描述。",
        "预热以最后两组各 5 次的中位数比较，并要求最近 10 次均在其总体中位数的 0.5～2 倍内。50 次未达标的轮次保留，见 verification.json。",
    ],(["轮次","状态","n","Min","Mean","P50","P95","P99","Max","StdDev"],
       [(r["round_id"],r["cold_or_hot"],r["sample_count"],*[fmt(r[k]) for k in
         "min_ms mean_ms p50_ms p95_ms p99_ms max_ms stddev_ms".split()]) for r in bench])))
    sections.append(("5. 冷态完整时序图",[
        "冷态 Create、原生 Runtime 初始化和 A 侧就绪通知的可关联边界位于 M02。图中混合 RAW 探针与按请求关联、基于两侧时钟锚点换算的服务日志观测区间。"
    ],"cold"))
    sections.append(("6. 热态完整时序图",["复用路径从 A 选取既有实例开始分发。热态实例身份与第 10 个冷态样本一致。"],"hot"))
    five=metrics["five-breakdown.csv"]
    merged={(r["cold_or_hot"],r["metric"]):r for r in five if r["round_id"]=="all"}
    sections.append(("7. 五阶段耗时对比",["五阶段由同一 G2 样本的相邻时间戳相减，纳秒整数闭合。表中的端到端为 G2 的诊断值。"],(
        ["阶段","冷 n","热 n","冷 Mean","热 Mean","冷 P50","热 P50","冷 P95","热 P95"],
        [(metric,merged["cold",metric]["sample_count"],merged["hot",metric]["sample_count"],
          *[fmt(merged[s,metric][f"{k}_ms"]) for k in ("mean","p50","p95") for s in ("cold","hot")])
         for metric in (*STAGES,"Total")])))
    # Warm-up misses are audit annotations, never silently excluded.
    detail=[(name,r) for name in ("cold-start-breakdown.csv","m03-breakdown.csv","m04-breakdown.csv","put-breakdown.csv","m05-breakdown.csv")
            for r in metrics[name] if r["round_id"]=="all"]
    pool_cold = {r["metric"]:r["mean_ms"] for r in metrics["cold-start-breakdown.csv"] if r["round_id"]=="all"}
    dispatch = {(r["cold_or_hot"],r["metric"]):r["mean_ms"] for r in metrics["m03-breakdown.csv"] if r["round_id"]=="all"}
    sections.append(("8. M02、M03、M04、M05 关键耗时",[
        f'冷态的主要观测区间是部署响应至原生初始化入口，Mean {fmt(pool_cold["S07_BOOTSTRAP"])} ms；Runtime 原生初始化 Mean {fmt(pool_cold["S07"])} ms。冷、热的 B Runtime 执行准备 Mean 分别为 {fmt(dispatch["cold","D08"])}、{fmt(dispatch["hot","D08"])} ms。',
        "S06 从 Runtime Executor 启动入口记录到启动成功，覆盖创建准备到进程可识别的外层区间。S07 是原生 LibruntimeManager 初始化；Python 导入、连接与注册落在相邻的混合区间。S08 是一次 Init Call 到返回的闭环。",
        "D04／D06 和 R03／R05 跨用户态观测边界，包含协议处理或排队。G3 从 gRPC StreamingMessage 捕获消息类型与 Message ID，使用业务 Invoke 的 Request ID 加重试序号关联实际提交；其他消息仍予以保留。D05 的 Proxy 内部跨度含路由和 Actor 交接，独立的消息排队时长未测。ACK 缺少 B 侧唯一发送边界。",
        "B01 与 B04 是 API 端到端时间。DS_GET 是 B 侧 Data System 客户端子区间。业务 PUT 三段连续，内部 WLatch、填充、Seal 等共用边界未独立统计。",
        "R02 对同一 completion ID 验证了创建并测到写入与发布完成。R08 为 Data System 客户端 GET。R09 是 A 在 completion GET 内调用 Python Serialization.deserialize 的实测，R09_INCLUSIVE 覆盖原生 GET 返回到 T1。R10 用同样本 M05 扣除互不重叠的子区间。A 的阻塞等待包含 M03、M04 与 M05 的部分时间，仅单列观察。",
    ],(["指标","状态","n","Mean ms","P50 ms","测量状态"],
       [(r["metric"],r["cold_or_hot"],r["sample_count"],fmt(r["mean_ms"]),fmt(r["p50_ms"]),r["status"]) for _,r in detail])))
    merged_over=[r for r in overhead if r["round_id"]=="all"]
    sections.append(("9. 探针开销对照",[
        "控制组均为三轮 10 冷＋100 热。G2 与 G4 使用同轮 G0-control，G3 与 G5 分别使用同轮专项控制组。轮次以正序、逆序、正序运行，热态比较不同的新作业保留实例。冷态控制与诊断分别创建独立作业。百分比以同轮或合并控制均值为分母，超过 5% 的时延仍作诊断值。",
        f'合并均值的开销范围为 {min(r["overhead_percent"] for r in merged_over if r["overhead_percent"] is not None):.2f}% 至 {max(r["overhead_percent"] for r in merged_over if r["overhead_percent"] is not None):.2f}%。单轮数据见 probe-overhead.csv。控制与诊断来自不同作业，正负差均可能包含运行波动。',
        "G1 只用于路径证实，由独立预检样本提供。该组无专门开销对照，且预检时延不进入性能表。",
        "无探针和诊断均沿用现有 SDK 与服务日志级别。探针新增 Python 时间戳写入 mmap，perf 使用环形缓冲并由进程外消费者输出。统计未扣减整体探针开销。",
    ],(["组","状态","控制 n","诊断 n","控制 Mean ms","诊断 Mean ms","相对开销"],
       [(r["probe_group"],r["cold_or_hot"],r["control_n"],r["diag_n"],fmt(r["control_mean_ms"]),
         fmt(r["diag_mean_ms"]),"—" if r["overhead_percent"] is None else f'{r["overhead_percent"]:.2f}%') for r in merged_over])))
    if recheck:
        formal = {(r["probe_group"], r["cold_or_hot"]): r["overhead_percent"] for r in merged_over}
        sections.append(("9.1 G4 与 G5 开销补采", [
            "正式批次中 G4 冷态与 G5 冷热态的合并开销超过 5%，较高差值集中在第二轮。"
            "补采为同配置的独立三轮，分别配套 Control，正式数据与报告各阶段的统计口径继续使用原三轮。",
            "开销由不同作业的分组均值计算，表中差异反映组间时延波动，"
            "也可能含采集扰动。逐轮补采数据见 probe-overhead-recheck.csv。",
        ], (["探针组", "状态", "正式合并开销", "补采合并开销"],
            [(r["probe_group"], r["cold_or_hot"],
              f'{formal[r["probe_group"], r["cold_or_hot"]]:+.2f}%', f'{r["overhead_percent"]:+.2f}%')
             for r in recheck if r["round_id"] == "all"])))
    headers, rows, conclusion = comparison
    sections.append(("10. V2.2 与 V2.3 对照", [
        "端到端使用 G0 无探针基准，M01～M05 与 B02 使用 G2 基础诊断。两版各自统计全部正式轮次。增幅以 V2.2 为分母。",
        conclusion,
    ], (headers, rows)))
    names={"DISPATCH":"调度及任务分发","COMPUTE":"循环累加＋追加","DATA":"业务对象 GET＋PUT",
           "PRODUCTION":"T0 至 B PUT 完成","B_COMPLETE":"T0 至 B 业务完成","M05":"结果发布与同步获取","Total":"完整调用闭环"}
    sections.append(("11. 面向自研池化调度的参考指标",[
        "以下为 G2 同样本指标。单向数据生产消费时刻达到 B PUT 完成，随后仍执行 completion 发布和同步获取。",
    ],(["指标","状态","n","Mean ms","P50 ms"],
       [(names[r["metric"]],r["cold_or_hot"],r["sample_count"],fmt(r["mean_ms"]),fmt(r["p50_ms"]))
         for r in metrics["pooling-reference.csv"] if r["round_id"]=="all"])))
    sections.append(("12. 实验局限、未测指标及结论",[
        f'服务日志以 UTC 墙钟记录。每个调用用前后 RAW–REALTIME 五次夹取的最窄读数做内插，记录时间戳量化、夹取宽度和本次换算界限。最大估计界限 {audit["clock_conversion_max_observed_bound_ns"]/1000:.3f} μs。小于换算界限、顺序矛盾或无法唯一关联的混合边界不计。发布版服务 ELF 缺少符号，线程队列和真实套接字收发没有亚组件原生时间戳。',
        "Data Worker 服务端未建立逐对象控制 RPC 的成对收发关联，图中仅绘制完整客户端 API 或已验证的 Data System 客户端操作。ACK 的 B 侧发送边界缺失。Data Worker 引用计数日志按真实 Trace ID/Object ID 独立附录。",
        f'预检数据独立保存。失败批次记录 {len(audit["failed_attempts"])} 个，见 verification.json。',
        "在独立 Driver 中用实机数据对象执行同一个 B 业务函数，逐行核验 20000 次迭代。循环结果只在 Python 局部变量内用于校验。预热异常在 verification.json 列出。总体时序连线来自不同专项，不相加。",
        "请求与对象原始记录可由 sequence-edges.csv 回溯。现场原始 perf 二进制和 DataSystem 客户端日志留在采样主机，提交包含筛选后的原始时间戳、服务日志证据、统计与图。",
    ],None))
    md=[f"# {TITLE}"]
    out=[f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{TITLE}</title><style>
body{{font:16px/1.55 system-ui,sans-serif;color:#172c31;max-width:1260px;margin:36px auto;padding:0 18px}}
h1,h2{{color:#163e42}} section{{margin-bottom:2.5rem}} table{{width:100%;border-collapse:collapse;font-size:14px;margin:1em 0}}
th,td{{padding:.48em .6em;border-bottom:1px solid #d8e6e5;text-align:left}} th{{background:#e5f1ef}}
.seq{{overflow:auto;border:1px solid #d8e6e5}} svg{{display:block}} a{{color:#14534f}}
</style><body><h1>{TITLE}</h1>"""]
    for heading,paras,attachment in sections:
        md.append(f"\n## {heading}\n")
        out.append(f"<section><h2>{html.escape(heading)}</h2>")
        for para in paras:
            md.append(para+"\n")
            if para.startswith("官方文档"):
                out.append(f'<p>官方文档 <a href="{GLOSSARY}">词汇表</a> · <a href="{STATELESS}">无状态函数</a></p>')
            else:
                out.append(f"<p>{html.escape(para)}</p>")
        if isinstance(attachment,str):
            md.append(f'![{heading}]({attachment}-sequence.svg)\n')
            out.append(f'<div class="seq">{svgs[attachment]}</div>')
        elif attachment:
            md.append(markdown_table(*attachment)+"\n")
            out.append(html_table(*attachment))
        out.append("</section>")
    out.append("</body></html>")
    (summary/"report.md").write_text("\n".join(md).rstrip()+"\n")
    (summary/"report.html").write_text("\n".join(out)+"\n")
