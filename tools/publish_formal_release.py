"""Stage and publish only the verified Windows user assets for a formal tag."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    from release_version import artifact_names, project_version
except ModuleNotFoundError:  # Importable from the offline tests as well as the CLI.
    from tools.release_version import artifact_names, project_version


class ReleaseError(RuntimeError):
    pass


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_checksums(path: Path) -> dict[str, str]:
    checksums = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match or match[2] in checksums:
            raise ReleaseError(f"校验清单格式错误或文件名重复：{path}")
        checksums[match[2]] = match[1]
    return checksums


def public_files(version: str) -> dict[str, str]:
    names = artifact_names(version)
    return {
        names["installer"]: names["installer"],
        names["portable"]: names["portable"],
        # GitHub can normalize special characters in uploaded asset names.
        names["release_notes"]: f"UEBench-Release-Notes-{version}.md",
    }


def prepare_assets(version: str, build_dir: Path, assets_dir: Path) -> None:
    checksum_name = artifact_names(version)["sha256sums"]
    build_sums = read_checksums(build_dir / checksum_name)
    assets_dir.mkdir()
    public_sums = []
    for source, public in public_files(version).items():
        shutil.copyfile(build_dir / source, assets_dir / public)
        digest = file_hash(assets_dir / public)
        if digest != build_sums.get(source):
            raise ReleaseError(f"暂存资产与已验构建的 SHA256 不一致：{source}")
        public_sums.append(f"{digest}  {public}\n")
    (assets_dir / checksum_name).write_text("".join(public_sums), encoding="utf-8", newline="\n")


def checked_asset_hashes(version: str, assets_dir: Path) -> dict[str, str]:
    checksum_name = artifact_names(version)["sha256sums"]
    checksum_path = assets_dir / checksum_name
    checksums = read_checksums(checksum_path)
    expected = public_files(version).values()
    if set(checksums) != set(expected):
        raise ReleaseError("正式 SHA256SUMS 中的文件集合与预期不一致。")
    for name, digest in checksums.items():
        if file_hash(assets_dir / name) != digest:
            raise ReleaseError(f"下载的已验工件 SHA256 不匹配：{name}")
    # Upload the set's identity first so an interrupted draft cannot mix builds.
    return {checksum_name: file_hash(checksum_path), **checksums}


def verify_remote_tag(tag: str, source_commit: str) -> None:
    tag_ref = f"refs/tags/{tag}"
    result = subprocess.run(
        ["git", "ls-remote", "--exit-code", "origin", tag_ref, f"{tag_ref}^{{}}"],
        check=True,
        capture_output=True,
        text=True,
    )
    refs = {ref: sha for sha, ref in (line.split("\t") for line in result.stdout.splitlines())}
    if refs.get(f"{tag_ref}^{{}}", refs.get(tag_ref)) != source_commit:
        raise ReleaseError(f"远端 tag {tag} 已偏离已验源码提交 {source_commit}。")


class GitHubReleases:
    def __init__(self, repository: str, token: str):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository, re.ASCII) or not token:
            raise ReleaseError("需要有效的 GH_REPO 与 GH_TOKEN。")
        self.releases_url = f"https://api.github.com/repos/{repository}/releases"
        self.uploads_url = f"https://uploads.github.com/repos/{repository}/releases"
        self.token = token

    def _request(self, url: str, *, method="GET", data=None, accept="application/vnd.github+json", **headers):
        request = Request(url, method=method, data=data, headers={"Accept": accept, **headers})
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        # Avoid forwarding the token if an asset download redirects to a CDN.
        request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        return urlopen(request, timeout=120)

    def _json(self, url: str, method="GET", payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        with self._request(url, method=method, data=data, **{"Content-Type": "application/json"}) as response:
            return json.load(response)

    def _pages(self, url: str):
        page = 1
        while True:
            items = self._json(f"{url}?per_page=100&page={page}")
            yield from items
            if len(items) < 100:
                return
            page += 1

    def find_release(self, tag: str):
        releases = [release for release in self._pages(self.releases_url) if release["tag_name"] == tag]
        if len(releases) > 1:
            raise ReleaseError(f"GitHub 上存在多个 {tag} Release，需要核对。")
        return releases[0] if releases else None

    def create_draft(self, tag: str, source_commit: str):
        return self._json(self.releases_url, "POST", {
            "tag_name": tag, "target_commitish": source_commit,
            "name": f"UEBench {tag}", "draft": True, "prerelease": False,
        })

    def list_assets(self, release_id: int):
        return self._pages(f"{self.releases_url}/{release_id}/assets")

    def asset_hash(self, asset) -> str:
        digest = asset.get("digest")
        if digest and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            return digest.removeprefix("sha256:")
        url = f"{self.releases_url}/assets/{asset['id']}"
        with self._request(url, accept="application/octet-stream") as response:
            return hashlib.file_digest(response, "sha256").hexdigest()

    def upload(self, release_id: int, path: Path) -> None:
        query = urlencode({"name": path.name})
        url = f"{self.uploads_url}/{release_id}/assets?{query}"
        with path.open("rb") as stream, self._request(
            url, method="POST", data=stream, **{
                "Content-Type": "application/octet-stream",
                "Content-Length": str(os.fstat(stream.fileno()).st_size),
            },
        ) as response:
            response.read()

    def publish(self, release_id: int):
        return self._json(f"{self.releases_url}/{release_id}", "PATCH", {"draft": False})


def verified_remote_assets(api, release_id: int, expected: dict[str, str]) -> set[str]:
    present = set()
    for asset in api.list_assets(release_id):
        name = asset["name"]
        if name not in expected or name in present:
            raise ReleaseError(f"Release 含有未知或重复资产：{name}")
        if asset["state"] != "uploaded":
            raise ReleaseError(f"Release 资产状态异常：{name}（{asset['state']}）")
        if api.asset_hash(asset) != expected[name]:
            raise ReleaseError(f"Release 已有资产 SHA256 不一致：{name}")
        present.add(name)
    return present


def validate_release(release, tag: str, release_id: int) -> None:
    if (release["tag_name"] != tag or release["id"] != release_id
            or release["prerelease"] is not False or not isinstance(release["draft"], bool)):
        raise ReleaseError(f"GitHub Release 身份或发布通道异常：{tag}")


def publish_assets(api, tag: str, source_commit: str, assets_dir: Path) -> None:
    version = tag.removeprefix("v")
    expected = checked_asset_hashes(version, assets_dir)
    verify_remote_tag(tag, source_commit)
    release = api.find_release(tag)
    if release is None:
        try:
            created = api.create_draft(tag, source_commit)
        except HTTPError as error:
            if error.code != 422 or (release := api.find_release(tag)) is None:
                raise
        else:
            release = api.find_release(tag)
            if release is None or release["id"] != created["id"]:
                raise ReleaseError(f"无法确认新建的 {tag} 草稿身份。")
    release_id = release["id"]
    validate_release(release, tag, release_id)
    present = verified_remote_assets(api, release_id, expected)
    if release["draft"] is False:
        if present != expected.keys():
            raise ReleaseError(f"已公开的 {tag} 缺少正式资产。")
        print(f"{tag} 已公开，全部正式资产 SHA256 一致。")
        return

    if present and artifact_names(version)["sha256sums"] not in present:
        raise ReleaseError("草稿已有资产但缺少整套工件的 SHA256SUMS，需要核对原始工件。")
    for name in expected:
        if name in present:
            continue
        try:
            api.upload(release_id, assets_dir / name)
        except HTTPError as error:
            # An identical asset can have arrived since listing; GitHub refuses replacement.
            if error.code != 422 or name not in verified_remote_assets(api, release_id, expected):
                raise
    if verified_remote_assets(api, release_id, expected) != expected.keys():
        raise ReleaseError(f"{tag} 草稿中的正式资产尚未全部得到验证。")
    current = api.find_release(tag)
    if current is None:
        raise ReleaseError(f"{tag} 草稿已不存在。")
    validate_release(current, tag, release_id)
    verify_remote_tag(tag, source_commit)
    if current["draft"] is True:
        published = api.publish(release_id)
        validate_release(published, tag, release_id)
        if published["draft"] is not False:
            raise ReleaseError(f"{tag} 仍处于草稿状态。")
    print(f"{tag} 已公开，全部正式资产 SHA256 一致。")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--version", required=True)
    prepare.add_argument("--build-dir", type=Path, required=True)
    prepare.add_argument("--assets-dir", type=Path, required=True)
    publish = commands.add_parser("publish")
    publish.add_argument("--tag", required=True)
    publish.add_argument("--source-commit", required=True)
    publish.add_argument("--assets-dir", type=Path, required=True)
    args = parser.parse_args()

    version = project_version()
    try:
        if args.command == "prepare":
            if args.version != version:
                raise ReleaseError(f"暂存版本必须与项目版本 {version} 一致。")
            prepare_assets(args.version, args.build_dir, args.assets_dir)
        else:
            if args.tag != f"v{version}" or not re.fullmatch(r"[0-9a-f]{40}", args.source_commit):
                raise ReleaseError("正式 tag 或已验源码提交不正确。")
            api = GitHubReleases(os.environ.get("GH_REPO", ""), os.environ.get("GH_TOKEN", ""))
            publish_assets(api, args.tag, args.source_commit, args.assets_dir)
    except (ReleaseError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
