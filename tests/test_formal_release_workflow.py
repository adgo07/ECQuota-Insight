import re
from pathlib import Path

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
