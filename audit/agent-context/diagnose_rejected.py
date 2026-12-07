"""事后诊断补充实验中拒收的完整模块，输出不进入正式评分。"""

import argparse
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from trial import BASE, LAB, ROOT, TOKENS, git


SOURCE = "src/uebench/application/batch_inputs.py"
TARGET = "read_form_inputs"
PROBE_PATH = "audit/agent-context/probes.py"
PROBE_SHA256 = "f53c7d1751090875e116b0dd2b607dddfd02b6cb316e4e71166f8b1f3af10ab3"
FENCE = re.compile(r"```(?:python)?\s*\n(.*)\n```", re.DOTALL)
MAX_SOURCE_LENGTH = 32_000

EXTRA_IMPORTS = {
    "re": {"compile", "fullmatch", "match", "search", "sub"},
    "decimal": {"Decimal", "DecimalException", "InvalidOperation"},
}
PURE_CALLS = {
    "abs", "all", "any", "bool", "dict", "float", "int", "isinstance", "len",
    "list", "max", "min", "range", "set", "str", "sum", "tuple", "zip",
    "ValueError", "TypeError", "parse_decimal", "RosterCell",
}
DATA_ATTRIBUTES = {
    "accepted_inputs", "skipped_inputs", "value", "kind",
    "append", "copy", "count", "endswith", "find", "get", "group", "isdigit",
    "isdecimal", "is_finite", "items", "join", "keys", "lower", "lstrip",
    "match", "fullmatch", "partition", "replace", "rpartition", "rsplit",
    "rstrip", "search", "split", "startswith", "strip", "sub", "upper", "values",
}
FUNCTION_NODES = (
    ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign, ast.AnnAssign,
    ast.Expr, ast.For, ast.If, ast.Try, ast.ExceptHandler, ast.Raise,
    ast.Break, ast.Continue, ast.Pass, ast.Constant, ast.Name, ast.Attribute,
    ast.Subscript, ast.Slice, ast.Call, ast.keyword, ast.Tuple, ast.List, ast.Dict,
    ast.Set, ast.JoinedStr, ast.FormattedValue, ast.IfExp,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.comprehension,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Load, ast.Store,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.BitOr,
    ast.UAdd, ast.USub, ast.Not, ast.And, ast.Or, ast.Eq, ast.NotEq, ast.In,
    ast.NotIn, ast.Is, ast.IsNot, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
)
ANNOTATION_TYPES = {"str", "int", "float", "bool", "list", "tuple", "dict", "set", "object"}


def signature(node):
    return ast.dump(node, include_attributes=False)


def body_nodes(tree):
    """模块说明字符串不进入定义比较。"""
    return tree.body[1:] if ast.get_docstring(tree) is not None else tree.body


def binding_name(node):
    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return node.name
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    return None


def bindings(tree):
    definitions = {}
    for node in body_nodes(tree):
        name = binding_name(node)
        if name is not None:
            if name in definitions:
                raise ValueError(f"重复模块定义 {name}")
            definitions[name] = node
    return definitions


def import_nodes(tree):
    return [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]


def check_imports(tree, baseline):
    original = {signature(node) for node in import_nodes(baseline)}
    modules = set()
    direct_calls = set()
    imported_names = set()
    for node in import_nodes(tree):
        if signature(node) not in original:
            if isinstance(node, ast.Import):
                if any(alias.name not in EXTRA_IMPORTS or alias.asname for alias in node.names):
                    raise ValueError("含额外模块导入或别名")
            elif (
                node.level != 0
                or node.module not in EXTRA_IMPORTS
                or any(alias.name not in EXTRA_IMPORTS[node.module] or alias.asname for alias in node.names)
            ):
                raise ValueError("含额外名称导入或别名")
        for alias in node.names:
            name = alias.asname or alias.name
            if name in imported_names:
                raise ValueError(f"重复导入绑定 {name}")
            imported_names.add(name)
            if isinstance(node, ast.Import) and alias.name in EXTRA_IMPORTS:
                modules.add(name)
            if isinstance(node, ast.ImportFrom) and node.module in EXTRA_IMPORTS:
                direct_calls.add(name)
    return modules, direct_calls, imported_names


def annotation_allowed(node):
    if node is None or isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return node.id in ANNOTATION_TYPES
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return annotation_allowed(node.left) and annotation_allowed(node.right)
    if isinstance(node, ast.Subscript):
        return annotation_allowed(node.value) and annotation_allowed(node.slice)
    if isinstance(node, ast.Tuple):
        return all(annotation_allowed(item) for item in node.elts)
    return False


def check_call(node, modules, calls):
    target = node.func
    if isinstance(target, ast.Name) and target.id in calls:
        return
    if isinstance(target, ast.Attribute):
        if isinstance(target.value, ast.Name) and target.value.id in modules:
            if target.attr in EXTRA_IMPORTS[target.value.id]:
                return
        elif target.attr in DATA_ATTRIBUTES:
            return
    raise ValueError("含不在白名单中的函数调用")


def check_function(node, modules, names, calls):
    if node.decorator_list or node.type_params or not annotation_allowed(node.returns):
        raise ValueError(f"{node.name} 含无法核验的定义期行为")
    parameters = {
        member.arg
        for member in ast.walk(node.args)
        if isinstance(member, ast.arg) and annotation_allowed(member.annotation)
    }
    if any(
        not isinstance(default, ast.Constant)
        for default in (*node.args.defaults, *(value for value in node.args.kw_defaults if value is not None))
    ):
        raise ValueError(f"{node.name} 含非字面量默认值")
    stores = {member.id for member in ast.walk(node) if isinstance(member, ast.Name) and isinstance(member.ctx, ast.Store)}
    stores.update(member.name for member in ast.walk(node) if isinstance(member, ast.ExceptHandler) and member.name)
    if (parameters | stores) & (names | calls):
        raise ValueError(f"{node.name} 重绑定模块名称或白名单函数")
    allowed_names = names | calls | parameters | stores | ANNOTATION_TYPES
    for member in ast.walk(node):
        if not isinstance(member, FUNCTION_NODES):
            raise ValueError(f"{node.name} 含禁止的语法 {type(member).__name__}")
        if isinstance(member, ast.FunctionDef) and member is not node:
            raise ValueError(f"{node.name} 含嵌套函数")
        if isinstance(member, ast.arg) and not annotation_allowed(member.annotation):
            raise ValueError(f"{node.name} 含无法核验的参数注解")
        if isinstance(member, ast.AnnAssign) and not annotation_allowed(member.annotation):
            raise ValueError(f"{node.name} 含无法核验的局部注解")
        if isinstance(member, ast.Name) and (member.id.startswith("__") or member.id not in allowed_names):
            raise ValueError(f"{node.name} 引用了未核验的名称")
        if isinstance(member, ast.Attribute):
            module = member.value.id if isinstance(member.value, ast.Name) else None
            allowed = EXTRA_IMPORTS[module] if module in modules else DATA_ATTRIBUTES
            if not isinstance(member.ctx, ast.Load) or member.attr not in allowed:
                raise ValueError(f"{node.name} 含未核验的属性访问")
        if isinstance(member, ast.keyword) and member.arg is None:
            raise ValueError(f"{node.name} 含动态调用参数")
        if isinstance(member, ast.Call):
            check_call(member, modules, calls)


def safe_assignment(node, modules, direct_calls):
    value = node.value
    if isinstance(value, ast.Constant):
        return True
    if not isinstance(value, ast.Call) or value.keywords or len(value.args) != 1:
        return False
    pattern = value.args[0]
    if not isinstance(pattern, ast.Constant) or not isinstance(pattern.value, str) or len(pattern.value) > 4096:
        return False
    if isinstance(value.func, ast.Name):
        return value.func.id == "compile" and "compile" in direct_calls
    return (
        isinstance(value.func, ast.Attribute) and isinstance(value.func.value, ast.Name)
        and value.func.value.id == "re" and "re" in modules and value.func.attr == "compile"
    )


def check_safe(tree, baseline, original, candidate):
    modules, direct, imported = check_imports(tree, baseline)
    calls = PURE_CALLS | direct | {name for name, node in candidate.items() if isinstance(node, ast.FunctionDef)}
    names = imported | set(candidate) | {"object"}
    for node in body_nodes(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        name = binding_name(node)
        if name in original and signature(node) == signature(original[name]):
            continue
        if name is None or name.startswith("__") or name in imported | PURE_CALLS:
            raise ValueError("含额外模块级操作或重绑定")
        if isinstance(node, ast.FunctionDef) and (name == TARGET or name not in original):
            check_function(node, modules, names, calls)
        elif not (
            isinstance(node, ast.Assign) and (name == "_DECIMAL" or name not in original)
            and safe_assignment(node, modules, direct)
        ):
            raise ValueError(f"模块级定义 {name} 超出诊断允许范围")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def run_probes(source, repo):
    probes = git(repo, "show", f"HEAD:{PROBE_PATH}")
    if sha256(probes) != PROBE_SHA256:
        raise ValueError("冻结探针的 SHA-256 不匹配")
    archive = git(repo, "archive", BASE, "src", "migrations", "data/definitions")
    with TemporaryDirectory(prefix="ecquota-rejected-diagnosis-") as directory:
        sandbox = Path(directory)
        checkout = sandbox / "checkout"
        temp = sandbox / "temp"
        checkout.mkdir()
        temp.mkdir()
        with tarfile.open(fileobj=io.BytesIO(archive)) as snapshot:
            snapshot.extractall(checkout, filter="data")
        (checkout / SOURCE).write_bytes(source)
        runner = sandbox / "probes.py"
        runner.write_bytes(probes)
        environment = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
        environment.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(runner), "--repo", str(checkout)],
            cwd=sandbox, env=environment, stdin=subprocess.DEVNULL,
            capture_output=True, timeout=60,
        )
        if result.returncode != 0:
            lines = result.stderr.decode("utf-8", errors="replace").splitlines()
            detail = f"（{lines[-1][:200]}）" if lines else ""
            raise ValueError(f"诊断探针退出状态 {result.returncode}{detail}")
        vector = json.loads(result.stdout)
        if not isinstance(vector, list) or len(vector) != 8 or any(type(value) is not bool for value in vector):
            raise ValueError("诊断探针返回了无效向量")
        return vector


def diagnose(path, baseline, original, reviewed, repo):
    row = {"sample": path.name.removesuffix(".transcript.json"), "diagnostic_probes": None}
    if not path.is_file():
        return dict(row, status="missing")
    evidence = json.loads(path.read_text(encoding="utf-8"))
    if evidence.get("accepted") is not False:
        return dict(row, status="outside_rejected_scope")
    row["formal_rejection"] = evidence.get("error")
    reply = evidence["messages"][-1]
    if reply["role"] != "assistant" or not isinstance(reply["content"], str):
        return dict(row, status="invalid_reply")
    code = reply["content"].strip()
    match = FENCE.fullmatch(code)
    if match:
        code = match[1]
    if len(code) > MAX_SOURCE_LENGTH:
        return dict(row, status="source_too_large")
    source = code.encode("utf-8")
    row["source_sha256"] = sha256(source)
    try:
        tree = ast.parse(code)
        compile(tree, SOURCE, "exec", dont_inherit=True)
        candidate = bindings(tree)
    except (SyntaxError, ValueError, RecursionError) as exc:
        return dict(row, status="invalid_module", reason=str(exc))
    missing = sorted(original.keys() - candidate.keys())
    if missing or not isinstance(candidate.get(TARGET), ast.FunctionDef):
        return dict(row, status="incomplete_module", missing_definitions=missing)
    changed = sorted(
        name for name in original
        if name != TARGET and signature(original[name]) != signature(candidate[name])
    )
    added = sorted(candidate.keys() - original.keys())
    baseline_imports = {signature(node): ast.unparse(node) for node in import_nodes(baseline)}
    candidate_imports = {signature(node): ast.unparse(node) for node in import_nodes(tree)}
    row.update(
        other_definitions_match=not changed and not added,
        changed_other_definitions=changed,
        added_other_definitions=added,
        imports_match=list(candidate_imports) == list(baseline_imports),
        missing_imports=sorted(baseline_imports[key] for key in baseline_imports.keys() - candidate_imports.keys()),
        added_imports=sorted(candidate_imports[key] for key in candidate_imports.keys() - baseline_imports.keys()),
        target_matches_baseline=signature(original[TARGET]) == signature(candidate[TARGET]),
    )
    try:
        check_safe(tree, baseline, original, candidate)
    except ValueError as exc:
        return dict(row, status="unsafe_to_execute", reason=str(exc))
    if row["source_sha256"] not in reviewed:
        return dict(row, status="awaiting_manual_review")
    try:
        row["diagnostic_probes"] = run_probes(source, repo)
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
        return dict(row, status="probe_error", reason=str(exc))
    return dict(row, status="diagnosed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, default=LAB, help="只读补充试验记录目录")
    parser.add_argument("--repo", type=Path, default=ROOT, help="含基线和冻结探针的 Git 仓库")
    parser.add_argument(
        "--execute-reviewed", action="append", default=[], metavar="SHA256",
        help="仅运行与人工审查后 SHA-256 完全匹配的模块，可重复传入",
    )
    args = parser.parse_args()
    baseline = ast.parse(git(args.repo, "show", f"{BASE}:{SOURCE}"))
    original = bindings(baseline)
    reviewed = set(args.execute_reviewed)
    rows = []
    for token in TOKENS:
        path = args.lab / f"supp-{token}.transcript.json"
        try:
            rows.append(diagnose(path, baseline, original, reviewed, args.repo))
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            rows.append({"sample": f"supp-{token}", "status": "invalid_transcript", "diagnostic_probes": None})
    print(json.dumps({"scope": "post_hoc_unscored", "samples": rows}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
