import ast

from .test_architecture_boundaries import ROOT, SRC, _violations


_INFRASTRUCTURE_ATTRIBUTES = {
    "audit",
    "backup_service",
    "database",
    "evaluation_service",
    "evaluations",
    "export_service",
    "import_service",
    "package_service",
    "paths",
    "source_service",
    "standards",
    "template_service",
    "word_report_writer",
    "_audit",
    "_backup",
    "_database",
    "_evaluation",
    "_evaluations",
    "_export",
    "_import",
    "_package",
    "_source_service",
    "_template",
    "_word_report_writer",
}
_APPLICATION_HANDLES = {"app", "application", "context", "ctx", "facade", "services"}


def _reads_infrastructure(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute):
        owner, attribute = node.value, node.attr
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    ):
        owner, attribute = node.args[0], node.args[1].value
    else:
        return False
    if isinstance(owner, ast.Attribute):
        name = owner.attr
    elif isinstance(owner, ast.Name):
        name = owner.id
    else:
        return False
    return name in _APPLICATION_HANDLES and attribute in _INFRASTRUCTURE_ATTRIBUTES


def test_desktop_uses_application_operations_without_infrastructure_attributes():
    paths = sorted((SRC / "ui").rglob("*.py"))
    violations = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if _reads_infrastructure(node):
                violations.append(f"{path.relative_to(ROOT)}:{node.lineno} {ast.unparse(node)}")
    assert not violations, "\n".join(violations)


def test_desktop_does_not_import_composition_root_even_for_typing():
    assert not _violations(SRC / "ui", ("uebench.bootstrap",), include_type_only=True)


def test_attribute_gate_detects_context_and_facade_access():
    for expression in (
        "self.context.database.current_revision()",
        "context.paths.root",
        "getattr(owner.context, 'word_report_writer')",
        "application._evaluations.list_recent()",
        "self.services.application._database",
    ):
        assert any(_reads_infrastructure(node) for node in ast.walk(ast.parse(expression)))
