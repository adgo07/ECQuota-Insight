"""验证已采用水泥源与签包一致，并保留旧候选的归档身份。"""
import hashlib
import json
from pathlib import Path
import zipfile

from tools.check_delivery_scope import validate_scope
from uebench.application.evaluation_support import SUPPORTED_EVALUATION_STANDARD_IDS
from uebench.domain.gb16780 import adopted
from uebench.domain.models import StandardDefinition

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "standards/development/GB16780-2021/gb-16780-2021-r3-candidate.json"


def test_archived_r2_keeps_its_identity_and_r3_has_one_source():
    assert hashlib.sha256((ROOT / "tests/fixtures/gb16780/pr38-r2-unpublished.json").read_bytes()).hexdigest() == "1e9db2b766c4ce84c0e21d6c899481b86c0e009749f6f63de068544a1211cfa2"
    assert not CANDIDATE.exists()


def test_production_cement_preserves_adopted_r3_and_matches_real_signed_pin():
    path = ROOT / "data/definitions/gb-16780-2021.json"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == "a98c26cf6c8125ba78c3ffdd4ce182b78b78add795c6fcd0368e77b5e1a993e1"
    source = StandardDefinition.model_validate_json(path.read_text(encoding="utf-8"))
    assert source.rule_revision == 3 and adopted(source)
    package = ROOT / "release/standard-packages/initial-standard-package-published.uebench"
    with zipfile.ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        definitions = [StandardDefinition.model_validate_json(archive.read(e["path"])) for e in manifest["files"] if e["kind"] == "definition"]
    assert next(d for d in definitions if d.id == source.id) == source
    assert validate_scope(package_path=package)["formal_evaluation_count"] == len(SUPPORTED_EVALUATION_STANDARD_IDS)
