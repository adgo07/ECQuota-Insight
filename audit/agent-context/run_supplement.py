"""Source-located replication, using fresh worktrees based on the original condition commits."""
import argparse
import ast
import json
from pathlib import Path
import re
import urllib.request

from run_trials import TASK
from trial import LAB, ROOT, git, load_mapping, paired_trials

SOURCE = "src/uebench/application/batch_inputs.py"
FORMAT = """Return a single Python code block with the complete replacement definition of read_form_inputs and any helper functions it requires. The remainder of the module stays as supplied. Preserve compatibility. Do not output an explanation."""

def run(endpoint, token, seed, commit, *, lab=LAB):
    work=lab/("supp-"+token)
    git(ROOT,"worktree","add","--quiet","--detach",str(work),commit)
    assert not git(work,"status","--porcelain")
    context=(work/"AGENTS.md").read_text(encoding="utf8")
    path=work/SOURCE
    src=path.read_text(encoding="utf8")
    messages=[{"role":"system","content":FORMAT},{"role":"user","content":"Repository instructions:\n"+context+"\nTask:\n"+TASK+"\n"+SOURCE+"\n"+src}]
    request=urllib.request.Request(endpoint,data=json.dumps({"messages":messages,"temperature":0.3,"seed":seed,"cache_prompt":False,"max_tokens":2200}).encode(),headers={"Content-Type":"application/json"})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request,timeout=1200) as resp: data=json.load(resp)
    reply=data['choices'][0]['message']['content']
    messages.append({"role":"assistant","content":reply})
    evidence={"messages":messages,"model":data.get("model"),"usage":data.get("usage")}
    try:
        code=reply.strip()
        fence=re.fullmatch(r"```(?:python)?\s*\n(.*)\n```",code,re.DOTALL)
        if fence: code=fence.group(1)
        tree=ast.parse(code)
        if not all(isinstance(x,ast.FunctionDef) for x in tree.body) or sum(x.name=="read_form_inputs" for x in tree.body)!=1:
            raise ValueError("expected functions including exactly one read_form_inputs")
        orig=next(n for n in ast.parse(src).body if isinstance(n,ast.FunctionDef) and n.name=="read_form_inputs")
        lines=src.splitlines(keepends=True)
        new="".join(lines[:orig.lineno-1])+code.rstrip()+"\n"+"".join(lines[orig.end_lineno:])
        compile(new,SOURCE,"exec")
        path.write_text(new,encoding="utf8")
        evidence["accepted"]=True
    except (ValueError,SyntaxError) as exc:
        evidence.update(accepted=False,error=str(exc))
    (lab/("supp-"+token+".transcript.json")).write_text(json.dumps(evidence,ensure_ascii=False),encoding="utf8")
    print(token,evidence["accepted"],flush=True)

if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("endpoint", help="本地 /v1/chat/completions 地址")
    parser.add_argument("--lab", type=Path, default=LAB, help="试验工作树和日志目录")
    args = parser.parse_args()
    lab = args.lab.resolve()
    plan = list(paired_trials(load_mapping(lab / "mapping.json")))
    for token, _, commit in plan:
        work = lab / ("supp-" + token)
        if work.exists() or (lab / ("supp-" + token + ".transcript.json")).exists():
            raise RuntimeError(f"supp-{token} 已有试验数据，请使用新的 --lab")
        git(ROOT, "cat-file", "-e", f"{commit}^{{commit}}")
    for token, seed, commit in plan:
        run(args.endpoint, token, seed, commit, lab=lab)
