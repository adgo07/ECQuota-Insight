"""Restricted, logged read/edit interface for one independent context trial."""
import argparse
import hashlib
import json
import re
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "work" / "context-lab"
BASE = "fc462c74a155e5695da9169c704c36e11bbe9251"
MINIMAL = "改变标准解释、评价范围或已批准映射前，先取得项目负责人决定。相关依据按任务查阅对应标准的现行映射和标准问题台账。\n"
TOKENS = ("k31", "m47", "r59", "v83")
SEEDS = (417, 829)

def git(root, *args, data=None):
    return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, check=True).stdout

def tracked(root):
    return [p.decode() for p in git(root,"ls-files","-z").split(b"\0") if p]

def load_mapping(path):
    mapping = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(mapping, dict) or set(mapping) != set(TOKENS):
        raise ValueError("分组映射必须包含四个既定试验编号")
    groups = []
    for token in TOKENS:
        entry = mapping[token]
        if not isinstance(entry, dict) or entry.get("group") not in ("A", "C"):
            raise ValueError(f"{token} 的分组必须是 A 或 C")
        commit = entry.get("commit")
        if not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise ValueError(f"{token} 缺少精确的 Git commit SHA")
        if (entry["group"] == "A") != (commit == BASE):
            raise ValueError(f"{token} 的分组与基线 commit 不一致")
        groups.append(entry["group"])
    if groups.count("A") != len(SEEDS) or groups.count("C") != len(SEEDS):
        raise ValueError("A 和 C 必须各有两次试验")
    return mapping


def paired_trials(mapping):
    """同一组按试验编号配种，随后按种子和 A/C 顺序运行。"""
    full = [token for token in TOKENS if mapping[token]["group"] == "A"]
    minimal = [token for token in TOKENS if mapping[token]["group"] == "C"]
    for seed, first, second in zip(SEEDS, full, minimal, strict=True):
        for token in (first, second):
            yield token, seed, mapping[token]["commit"]


def setup(*, lab=LAB, replay=None):
    if lab.exists() and any(lab.iterdir()):
        raise ValueError("试验目录需为空，请为复现指定新的 --lab")
    if replay is None:
        variants = ["A", "C", "C", "A"]
        secrets.SystemRandom().shuffle(variants)
    else:
        original_mapping = load_mapping(replay)
        variants = [original_mapping[token]["group"] for token in TOKENS]
    lab.mkdir(parents=True, exist_ok=True)
    mapping = {}
    for token, group in zip(TOKENS, variants, strict=True):
        work=lab/token
        git(ROOT,"worktree","add","--quiet","--detach",str(work),BASE)
        if group=="C":
            prose=[p for p in tracked(work) if p.lower().endswith((".md",".mdc",".rst",".html")) and p!="AGENTS.md"]
            git(work,"rm","-q","--pathspec-from-file=-","--pathspec-file-nul",data=b"\0".join(p.encode() for p in prose)+b"\0")
            (work/"AGENTS.md").write_text(MINIMAL,encoding="utf8",newline="\n")
            git(work,"add","AGENTS.md")
            git(work,"commit","-qm","实验上下文")
        assert not git(work,"status","--porcelain")
        mapping[token]={"group":group,"commit":git(work,"rev-parse","HEAD").decode().strip()}
    (lab/"mapping.json").write_text(json.dumps(mapping,indent=2),encoding="utf8")

def request(token,q,*,lab=LAB):
    if token not in TOKENS:
        raise ValueError("invalid session")
    work=lab/token
    log=lab/(token+".jsonl")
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
                lines=(work/p).read_text(encoding="utf-8-sig").splitlines()
                start=max(1,int(q.get("line",1)))
                output="\n".join(lines[start-1:start-1+min(160,int(q.get("lines",120)))])
            elif op=="list":
                output="\n".join(sorted(p for p in paths if q["text"].casefold() in p.casefold())[:100])
            else:
                needle=q["text"]
                matches=[]
                for p in sorted(paths):
                    if not p.endswith((".py",".md",".mdc",".rst")): continue
                    for i,line in enumerate((work/p).read_text(encoding="utf-8-sig").splitlines(),1):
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
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("setup", *TOKENS))
    parser.add_argument("--lab", type=Path, default=LAB, help="试验工作树和日志目录")
    parser.add_argument("--replay", type=Path, help="setup 时按存档映射复现分组")
    args = parser.parse_args()
    if args.operation == "setup":
        setup(lab=args.lab.resolve(), replay=args.replay)
    elif args.replay is not None:
        parser.error("--replay 只适用于 setup")
    else:
        request(args.operation, json.load(sys.stdin), lab=args.lab.resolve())
