"""Restricted, logged read/edit interface for one independent context trial."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "work" / "context-lab"
BASE = "fc462c74a155e5695da9169c704c36e11bbe9251"
MINIMAL = "改变标准解释、评价范围或已批准映射前，先取得项目负责人决定。相关依据按任务查阅对应标准的现行映射和标准问题台账。\n"

def git(root, *args, data=None):
    return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, check=True).stdout

def tracked(root):
    return [p.decode() for p in git(root,"ls-files","-z").split(b"\0") if p]

def setup():
    import secrets
    LAB.mkdir(parents=True, exist_ok=True)
    variants = ["A","C","C","A"]
    secrets.SystemRandom().shuffle(variants)
    mapping = {}
    for token, group in zip(("k31","m47","r59","v83"),variants):
        work=LAB/token
        git(ROOT,"worktree","add","--quiet","--detach",str(work),BASE)
        if group=="C":
            prose=[p for p in tracked(work) if p.lower().endswith((".md",".mdc",".rst",".html")) and p!="AGENTS.md"]
            git(work,"rm","-q","--pathspec-from-file=-","--pathspec-file-nul",data=b"\0".join(p.encode() for p in prose)+b"\0")
            (work/"AGENTS.md").write_text(MINIMAL,encoding="utf8")
            git(work,"add","AGENTS.md")
            git(work,"commit","-qm","实验上下文")
        assert not git(work,"status","--porcelain")
        mapping[token]={"group":group,"commit":git(work,"rev-parse","HEAD").decode().strip()}
    (LAB/"mapping.json").write_text(json.dumps(mapping,indent=2),encoding="utf8")

def request(token,q):
    if token not in ("k31","m47","r59","v83"):
        raise ValueError("invalid session")
    work=LAB/token
    log=LAB/(token+".jsonl")
    history=[json.loads(x) for x in log.read_text(encoding="utf8").splitlines()] if log.exists() else []
    if any(h["op"]=="submit" and h["ok"] for h in history):
        raise ValueError("closed")
    paths=set(tracked(work))
    op=q["op"]
    seen={h["request"]["path"] for h in history if h["ok"] and h["op"]=="read"}
    ok=True
    try:
        if op=="start" and not history:
            output=(work/"AGENTS.md").read_text(encoding="utf8")
        elif op in ("read","find","list"):
            if sum(h["op"] in ("read","find","list") for h in history)>=8: raise ValueError("read budget reached")
            if op=="read":
                p=q["path"]
                if p not in paths or (len(seen)>=12 and p not in seen): raise ValueError("unavailable")
                lines=(work/p).read_text(encoding="utf8-sig").splitlines()
                start=max(1,int(q.get("line",1)))
                output="\n".join(lines[start-1:start-1+min(160,int(q.get("lines",120)))])
            elif op=="list":
                output="\n".join(sorted(p for p in paths if q["text"].casefold() in p.casefold())[:100])
            else:
                needle=q["text"]
                matches=[]
                for p in sorted(paths):
                    if not p.endswith((".py",".md",".mdc",".rst")): continue
                    for i,line in enumerate((work/p).read_text(encoding="utf8-sig").splitlines(),1):
                        if needle.casefold() in line.casefold(): matches.append(f"{p}:{i}")
                    if len(matches)>=50: break
                output="\n".join(matches[:50])
        elif op=="submit":
            changes={}
            for e in q["edits"]:
                p=e["path"]
                if p not in paths or not p.startswith("src/") or not p.endswith(".py"): raise ValueError("source file required")
                original=changes.get(p,(work/p).read_text(encoding="utf8"))
                if not e["old"] or original.count(e["old"])!=1: raise ValueError("old text must match exactly once")
                changes[p]=original.replace(e["old"],e["new"],1)
            for p,s in changes.items(): (work/p).write_text(s,encoding="utf8")
            output="accepted"
        else: raise ValueError("invalid operation")
    except (OSError,UnicodeError,ValueError,KeyError) as exc:
        ok=False; output=str(exc)
    row=dict(op=op,request=q,ok=ok,output=output,sha256=hashlib.sha256(output.encode()).hexdigest())
    with log.open("a",encoding="utf8") as f: f.write(json.dumps(row,ensure_ascii=False)+"\n")
    print(output)

if __name__=="__main__":
    if sys.argv[1]=="setup": setup()
    else: request(sys.argv[1],json.load(sys.stdin))
