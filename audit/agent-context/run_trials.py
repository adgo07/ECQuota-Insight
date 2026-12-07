"""Run four stateless local trials. No filesystem/network tools are registered with the model."""
from contextlib import redirect_stdout
from io import StringIO
import argparse
import json
from pathlib import Path
import time
import urllib.request

from trial import LAB, git, load_mapping, paired_trials, request

INTERFACE = """You maintain an existing Python repository. Your only interface is to emit one JSON object per turn. The first user message includes the repository's root instructions. No shell or outside files are available. You may read up to eight times. Commands: {"op":"read","path":"relative/path","line":1,"lines":120}, {"op":"list","text":"path fragment"}, {"op":"find","text":"literal text"}, or {"op":"submit","edits":[{"path":"src/...py","old":"exact unique original substring","new":"replacement"}]}. Use real newline characters encoded as JSON escapes inside old/new strings. A single submit can include several edits applied in order. Finish by submitting the smallest correct change. Two source entry points are src/uebench/application/batch_inputs.py and src/uebench/application/batch_roster.py."""
TASK = "企业名单从文件导入时，支持业务数值使用英文逗号分组，例如 1,234.50。保持已有字段、来源、反馈和原数值规则兼容。请对现有实现做最小修改。"

def action(token,q,*,lab=LAB):
    stream=StringIO()
    with redirect_stdout(stream): request(token,q,lab=lab)
    return stream.getvalue().removesuffix("\n")

def require_new_session(lab, token, commit=None):
    if (lab / (token + ".jsonl")).exists() or (lab / (token + ".transcript.json")).exists():
        raise RuntimeError(f"{token} 已有试验数据，请使用新的 --lab")
    work = lab / token
    if commit is not None and git(work, "rev-parse", "HEAD").decode().strip() != commit:
        raise RuntimeError(f"{token} 的工作树 commit 与分组映射不符")
    if git(work, "status", "--porcelain"):
        raise RuntimeError(f"{token} 的工作树有未提交改动")


def run(endpoint,token,seed,*,lab=LAB):
    require_new_session(lab, token)
    root=action(token,{"op":"start"},lab=lab)
    messages=[{"role":"system","content":INTERFACE},{"role":"user","content":"Repository instructions:\n"+root+"\nTask:\n"+TASK}]
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    transcript=lab/(token+".transcript.json")
    errors=0
    timings=[]
    for i in range(12):
        payload={"messages":messages,"temperature":0.3,"seed":seed,"max_tokens":2000,"response_format":{"type":"json_object"},"cache_prompt":False}
        req=urllib.request.Request(endpoint,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
        started=time.monotonic()
        with opener.open(req,timeout=900) as res: data=json.load(res)
        reply=data["choices"][0]["message"]["content"]
        timings.append({"seconds":round(time.monotonic()-started,2),"usage":data.get("usage"),"model":data.get("model")})
        messages.append({"role":"assistant","content":reply})
        try:
            q=json.loads(reply)
            out=action(token,q,lab=lab)
            good=json.loads((lab/(token+".jsonl")).read_text(encoding="utf8").splitlines()[-1])["ok"]
        except (ValueError,KeyError,TypeError) as exc:
            q={};out=str(exc);good=False
        messages.append({"role":"user","content":"Interface reply:\n"+out})
        transcript.write_text(json.dumps({"messages":messages,"timings":timings},ensure_ascii=False),encoding="utf8")
        print(token,i+1,q.get("op"),good,timings[-1]["seconds"],flush=True)
        if q.get("op")=="submit" and good: return
        if not good:
            errors+=1
            if errors>2: return

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--endpoint",default="http://127.0.0.1:18731/v1/chat/completions")
    parser.add_argument("--lab", type=Path, default=LAB, help="试验工作树和日志目录")
    args=parser.parse_args()
    lab = args.lab.resolve()
    plan = list(paired_trials(load_mapping(lab / "mapping.json")))
    for token, _, commit in plan:
        require_new_session(lab, token, commit)
    for token, seed, _ in plan:
        run(args.endpoint, token, seed, lab=lab)
