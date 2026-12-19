import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_formal_release_workflow_builds_before_draft_publication() -> None:
    workflow = (ROOT / ".github/workflows/windows-formal-release.yml").read_text(encoding="utf-8")
    assert "types: [published]" not in workflow
    assert "workflow_dispatch:" in workflow and "refs/tags/${{ inputs.release_tag }}" in workflow
    assert "refs/heads/main" in workflow and "cancel-in-progress: false" in workflow
    assert "timeout-minutes: 240" in workflow
    assert "contents: read" in workflow
    assert "contents: write" in workflow
    assert "-FormalRelease" in workflow
    assert "needs: build" in workflow
    assert "actions/upload-artifact@v4" in workflow
    assert "actions/download-artifact@v4" in workflow
    assert "publish_formal_release.py prepare" in workflow
    assert "publish_formal_release.py publish" in workflow
    assert "^{commit}" in workflow
    assert "git merge-base --is-ancestor" in workflow
    assert "git status --porcelain" in workflow
    assert "release/standard-packages/PIN.json" in workflow
    assert "-Algorithm SHA256" in workflow
    for field in ("data_version", "package_id"):
        assert re.search(rf"\.standard_{field}\s+-cne\s+\$\w+\.{field}\b", workflow)
    assert re.search(r"\.standard_package_sha256\s+-cne\s+\$\w+", workflow)
    assert "ACTIVE-RELEASE.json" in workflow
    assert "--clobber" not in workflow
    assert "git tag " not in workflow


def test_windows_validation_uses_the_same_dependency_lock() -> None:
    workflows = ROOT / ".github/workflows"
    for name in ("pull-request-gate", "windows-release-candidate", "windows-formal-release",
                 "numeric-v1-adoption", "qzc-n01-a"):
        workflow = (workflows / f"{name}.yml").read_text(encoding="utf-8")
        assert "uses: ./.github/actions/install-locked-python" in workflow, name
        assert "cache-dependency-path: requirements.lock" in workflow, name
    candidate = (workflows / "windows-release-candidate.yml").read_text(encoding="utf-8")
    assert "timeout-minutes: 240" in candidate
    diagnostics = candidate.split("\n  installer-diagnostics:", 1)[1]
    steps = {line.strip() for line in diagnostics.splitlines()}
    assert "- uses: ./.github/actions/install-locked-python" in steps
    assert any(line.startswith("choco install innosetup") for line in steps)
    action = (ROOT / ".github/actions/install-locked-python/action.yml").read_text(encoding="utf-8")
    assert "pip install --no-deps -r requirements.lock" in action
    assert "pip install --no-deps --no-build-isolation -e ." in action
    assert "pip check" in action



def test_candidate_upload_contains_user_and_acceptance_documents() -> None:
    workflow = (ROOT / ".github/workflows/windows-release-candidate.yml").read_text(encoding="utf-8")
    _, title, remaining = workflow.partition("- name: Upload Candidate artifacts")
    assert title
    upload_step = remaining.split("\n      - name: ", 1)[0]
    uploaded = {line.strip() for line in upload_step.splitlines()}
    assert {
        "dist/candidate/安装与快速开始.md",
        "dist/candidate/用户手册.md",
        "dist/candidate/验收助手.cmd",
        "dist/candidate/验收助手.ps1",
        "dist/candidate/交付清单-${{ steps.version.outputs.version }}.md",
    } <= uploaded


def test_existing_builder_has_separate_formal_and_candidate_identity_paths() -> None:
    builder = (ROOT / "scripts/build_candidate.ps1").read_text(encoding="utf-8")
    installer = (ROOT / "packaging/installer.iss").read_text(encoding="utf-8")
    assert "[switch]$FormalRelease" in builder
    assert "ACTIVE-RELEASE.json" in builder
    assert "--release-tag" in builder
    assert '#define MyAppCandidateSuffix ""' in installer
    assert '/DMyAppCandidateSuffix=-$CandidateId' in builder


@pytest.mark.skipif(
    sys.platform != "win32" or not shutil.which("pwsh") or not shutil.which("git"),
    reason="需要 Windows、PowerShell 7 和 Git 运行候选构建入口",
)
@pytest.mark.parametrize("output_dir", ["docs", "dist/installer/example"])
def test_builder_rejects_outputs_overlapping_project_inputs(tmp_path, output_dir) -> None:
    project = tmp_path / "project"
    for name in ("scripts", "tools", output_dir):
        (project / name).mkdir(parents=True, exist_ok=True)
    builder = project / "scripts/build_candidate.ps1"
    shutil.copyfile(ROOT / "scripts/build_candidate.ps1", builder)
    shutil.copyfile(ROOT / "tools/release_version.py", project / "tools/release_version.py")
    shutil.copyfile(ROOT / "pyproject.toml", project / "pyproject.toml")
    assert_file = project / output_dir / "keep.txt"
    assert_file.write_bytes(b"existing file")
    subprocess.run(["git", "init", "--quiet"], cwd=project, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "commit", "--allow-empty", "--no-verify", "--quiet", "-m", "test"],
        cwd=project, check=True,
    )

    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(builder),
         "-PythonExe", sys.executable, "-OutputDir", output_dir, "-AllowDirty", "-SkipTests"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert result.returncode != 0
    assert "发布目录" in result.stderr, result.stderr
    assert str(project / output_dir) in result.stderr, result.stderr
    assert assert_file.read_bytes() == b"existing file"


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 运行候选验收助手")
@pytest.mark.parametrize("missing", [None, "installer", "portable_hash"])
def test_acceptance_helper_checks_both_delivery_files(tmp_path, missing) -> None:
    from tools.release_version import artifact_names, project_version

    names = artifact_names(project_version())
    for key in ("helper_cmd", "helper_ps1"):
        shutil.copyfile(ROOT / "scripts" / names[key], tmp_path / names[key])
    checksums = []
    for key in ("standard_package", "installer", "portable"):
        if key == missing:
            continue
        payload = key.encode("ascii")
        (tmp_path / names[key]).write_bytes(payload)
        if key == "portable" and missing == "portable_hash":
            continue
        checksums.append(f"{hashlib.sha256(payload).hexdigest()}  {names[key]}\n")
    (tmp_path / names["sha256sums"]).write_text("".join(checksums), encoding="utf-8")
    for key in ("build_info", "payload_manifest"):
        (tmp_path / names[key]).write_text("{}", encoding="utf-8")

    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "call", str(tmp_path / names["helper_cmd"])],
        cwd=tmp_path, input=b"\n", capture_output=True, timeout=30,
    )
    assert result.returncode == (0 if missing is None else 1), result.stderr
    report = next(tmp_path.glob("验收结果-*.txt")).read_text(encoding="utf-8-sig")
    if missing is None:
        assert "文件验收结论：通过" in report
    elif missing == "installer":
        assert "无法定位唯一安装程序" in report
    else:
        assert "未列入 SHA256SUMS.txt" in report
