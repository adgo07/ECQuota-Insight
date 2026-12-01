import io
import json
from urllib.error import HTTPError

import pytest

from tools import publish_formal_release as publisher


VERSION = "1.2.3"
TAG = f"v{VERSION}"
COMMIT = "1" * 40
RELEASE_ID = 99
CHECKSUM = "SHA256SUMS.txt"


class OfflineGitHub:
    def __init__(self, *, draft=None):
        self.release = None if draft is None else self.release_data(draft)
        self.assets = {}
        self.operations = []
        self.interrupt_asset = None
        self.race_asset = None
        self.lose_publish_response = False

    @staticmethod
    def release_data(draft):
        return {"id": RELEASE_ID, "tag_name": TAG, "draft": draft, "prerelease": False}

    def find_release(self, tag):
        assert tag == TAG
        return self.release

    def create_draft(self, tag, source_commit):
        self.operations.append(("draft", tag, source_commit))
        self.release = self.release_data(True)
        return self.release

    def list_assets(self, release_id):
        assert release_id == RELEASE_ID
        return list(self.assets.values())

    def asset_hash(self, asset):
        return asset["digest"]

    def add_asset(self, name, digest, state="uploaded"):
        self.assets[name] = {"name": name, "state": state, "digest": digest}

    def upload(self, release_id, path):
        assert release_id == RELEASE_ID
        assert self.release["draft"]
        assert path.name not in self.assets
        if path.name == self.interrupt_asset:
            raise ConnectionError("upload interrupted")
        self.operations.append(("upload", path.name))
        self.add_asset(path.name, publisher.file_hash(path))
        if path.name == self.race_asset:
            raise HTTPError("https://example.invalid", 422, "duplicate", {}, None)

    def publish(self, release_id):
        assert release_id == RELEASE_ID
        assert self.release["draft"]
        assert set(self.assets) == {CHECKSUM, *publisher.public_files(VERSION).values()}
        self.operations.append(("publish", release_id))
        self.release = self.release_data(False)
        if self.lose_publish_response:
            raise ConnectionError("publish response lost")
        return self.release


@pytest.fixture
def staged(tmp_path, monkeypatch):
    monkeypatch.setattr(publisher, "verify_remote_tag", lambda tag, sha: None)
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    lines = []
    for name in publisher.public_files(VERSION):
        path = build_dir / name
        path.write_text(name, encoding="utf-8")
        lines.append(f"{publisher.file_hash(path)}  {name}\n")
    (build_dir / CHECKSUM).write_text("".join(lines), encoding="utf-8")
    assets_dir = tmp_path / "assets"
    publisher.prepare_assets(VERSION, build_dir, assets_dir)
    return assets_dir


def test_prepare_produces_exact_public_checksums(staged):
    expected = {CHECKSUM, *publisher.public_files(VERSION).values()}
    assert {file.name for file in staged.iterdir()} == expected
    assert set(publisher.checked_asset_hashes(VERSION, staged)) == expected
    assert all(name.isascii() for name in expected)


def test_draft_publishes_only_after_all_assets_and_retry_is_read_only(staged):
    api = OfflineGitHub()
    publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.operations == [
        ("draft", TAG, COMMIT), ("upload", CHECKSUM),
        *(("upload", name) for name in publisher.public_files(VERSION).values()),
        ("publish", RELEASE_ID),
    ]
    api.operations.clear()
    publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.operations == []


def test_partial_upload_keeps_draft_and_retry_resumes_original_bundle(staged):
    api = OfflineGitHub(draft=True)
    installer = next(iter(publisher.public_files(VERSION).values()))
    api.interrupt_asset = installer
    with pytest.raises(ConnectionError, match="interrupted"):
        publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.release["draft"]
    assert api.operations == [("upload", CHECKSUM)]
    api.interrupt_asset = None
    publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.operations.count(("upload", CHECKSUM)) == 1
    assert api.operations[-1] == ("publish", RELEASE_ID)


def test_partial_draft_rejects_a_rebuilt_bundle_before_any_writes(staged):
    api = OfflineGitHub(draft=True)
    api.add_asset(CHECKSUM, "0" * 64)
    with pytest.raises(publisher.ReleaseError, match="SHA256 不一致"):
        publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.release["draft"]
    assert api.operations == []


@pytest.mark.parametrize("case", ["incomplete_public", "different_public", "unanchored", "starter", "extra"])
def test_conflicts_stop_without_modifying_release(staged, case):
    api = OfflineGitHub(draft=case not in {"incomplete_public", "different_public"})
    hashes = publisher.checked_asset_hashes(VERSION, staged)
    installer = next(iter(publisher.public_files(VERSION).values()))
    if case == "unanchored":
        api.add_asset(installer, hashes[installer])
    elif case == "starter":
        api.add_asset(CHECKSUM, "", state="starter")
    elif case == "extra":
        api.add_asset("unexpected.txt", "0" * 64)
    else:
        api.add_asset(CHECKSUM, hashes[CHECKSUM])
        api.add_asset(installer, hashes[installer] if case == "incomplete_public" else "0" * 64)
    with pytest.raises(publisher.ReleaseError):
        publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.operations == []


def test_intervening_identical_upload_is_verified_without_overwriting(staged):
    api = OfflineGitHub(draft=True)
    api.race_asset = CHECKSUM
    publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.operations.count(("upload", CHECKSUM)) == 1
    assert api.operations[-1] == ("publish", RELEASE_ID)


def test_lost_publish_response_can_be_retried_without_changes(staged):
    api = OfflineGitHub()
    api.lose_publish_response = True
    with pytest.raises(ConnectionError, match="response lost"):
        publisher.publish_assets(api, TAG, COMMIT, staged)
    assert not api.release["draft"]
    api.operations.clear()
    publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.operations == []


def test_tampered_local_archive_never_creates_a_draft(staged):
    api = OfflineGitHub()
    installer = next(iter(publisher.public_files(VERSION).values()))
    (staged / installer).write_bytes(b"tampered")
    with pytest.raises(publisher.ReleaseError, match="SHA256 不匹配"):
        publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.operations == []


def test_tag_changes_after_upload_leave_release_in_draft(staged, monkeypatch):
    api = OfflineGitHub()

    def verify_remote_tag(tag, commit):
        if len(api.assets) == 4:
            raise publisher.ReleaseError("tag moved")

    monkeypatch.setattr(publisher, "verify_remote_tag", verify_remote_tag)
    with pytest.raises(publisher.ReleaseError, match="tag moved"):
        publisher.publish_assets(api, TAG, COMMIT, staged)
    assert api.release["draft"]
    assert ("publish", RELEASE_ID) not in api.operations


def test_http_client_targets_release_id_and_streams_missing_digest(staged, monkeypatch):
    requests = []
    asset_bytes = (staged / CHECKSUM).read_bytes()

    def offline_urlopen(request, *, timeout):
        assert timeout > 0
        assert request.get_header("Authorization") == "Bearer fake"
        payload = request.data.read() if hasattr(request.data, "read") else request.data
        requests.append((request.method, request.full_url, payload))
        if request.get_header("Accept") == "application/octet-stream":
            return io.BytesIO(asset_bytes)
        if request.method == "PATCH":
            return io.BytesIO(json.dumps({"draft": False}).encode())
        return io.BytesIO(b"{}")

    monkeypatch.setattr(publisher, "urlopen", offline_urlopen)
    api = publisher.GitHubReleases("test-owner/test-repo", "fake")
    api.upload(RELEASE_ID, staged / CHECKSUM)
    digest = api.asset_hash({"id": 42})
    expected_digest = publisher.file_hash(staged / CHECKSUM)
    assert digest == expected_digest
    assert api.asset_hash({"id": 42, "digest": f"sha256:{expected_digest}"}) == expected_digest
    assert api.publish(RELEASE_ID) == {"draft": False}
    repo = "repos/test-owner/test-repo/releases"
    assert requests == [
        ("POST", f"https://uploads.github.com/{repo}/{RELEASE_ID}/assets?name={CHECKSUM}", asset_bytes),
        ("GET", f"https://api.github.com/{repo}/assets/42", None),
        ("PATCH", f"https://api.github.com/{repo}/{RELEASE_ID}", b'{"draft": false}'),
    ]
