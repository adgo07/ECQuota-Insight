"""Check the explicit boundary between editable definitions and delivery.

The current package carries 48 definitions, including historical GB 29141-2012.
The formal evaluation list is validated against the application registry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from uebench.application.evaluation_support import SUPPORTED_EVALUATION_STANDARD_IDS  # noqa: E402
from uebench.application.product_scope import is_in_product_scope  # noqa: E402
from uebench.domain.models import StandardDefinition  # noqa: E402

SCOPE = ROOT / "data/delivery-scope.json"
DEFINITIONS = ROOT / "data/definitions"
PINNED_PACKAGE = ROOT / "release/standard-packages/initial-standard-package-published.uebench"


# 已发行原包的兼容凭据。新构建的签包不能沿用其中的设备能效定义。
LEGACY_MIXED_PACKAGE_SHA256 = "f649e085941b41e3c942c37038ab41d582797cf0473d49a26c860b1b9d609b2f"


def validate_scope(scope_path: Path = SCOPE, definitions_dir: Path = DEFINITIONS,
                   package_path: Path | None = None) -> dict[str, int]:
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    bundled = scope["bundled_definition_ids"]
    formal = scope["formal_evaluation_standard_ids"]
    if scope.get("schema_version") != "1.0":
        raise ValueError("交付范围清单版本不兼容")
    if len(bundled) != 48 or len(set(bundled)) != 48:
        raise ValueError("随包定义必须是明确的48项且无重复")
    if (set(formal) != SUPPORTED_EVALUATION_STANDARD_IDS or len(formal) != len(set(formal))
            or not set(formal) <= set(bundled)):
        raise ValueError("交付清单的正式评价范围须与应用注册表一致，并且全部随包")
    if "gb-29141-2012" not in bundled:
        raise ValueError("历史随包定义 GB 29141—2012 不得丢失")
    paths = {path.stem: path for path in definitions_dir.glob("*.json")}
    missing = set(bundled) - set(paths)
    if missing:
        raise ValueError(f"随包定义源文件缺失：{sorted(missing)}")
    for standard_id, path in paths.items():
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("id") != standard_id:
            raise ValueError(f"定义 ID 与文件名不一致：{path}")
        if standard_id != "gb-47834-2026" and not is_in_product_scope(StandardDefinition.model_validate(payload)):
            raise ValueError(f"开发标准不属于国家单位产品能耗限额：{standard_id}")
        if standard_id in bundled and payload.get("publication_status") != "published":
            raise ValueError(f"草稿不得进入随包清单：{standard_id}")
        if standard_id not in bundled and payload.get("publication_status") != "draft":
            raise ValueError(f"非随包定义须保持 draft：{standard_id}")
    if package_path is not None:
        with zipfile.ZipFile(package_path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            entries = [entry for entry in manifest["files"] if entry["kind"] == "definition"]
            package_definitions = {
                payload["id"]: payload
                for entry in entries
                for payload in [json.loads(archive.read(entry["path"]))]
            }
            ids = set(package_definitions)
        if ids != set(bundled) or len(entries) != 48:
            raise ValueError("签名包定义范围与显式随包清单不一致")
        legacy_package = hashlib.sha256(package_path.read_bytes()).hexdigest() == LEGACY_MIXED_PACKAGE_SHA256
        for standard_id in bundled:
            current = StandardDefinition.model_validate_json(paths[standard_id].read_text(encoding="utf-8"))
            packaged = StandardDefinition.model_validate(package_definitions[standard_id])
            if not legacy_package and not is_in_product_scope(packaged):
                raise ValueError(f"新签包仅接受国家单位产品能耗限额标准：{packaged.number}")
            if packaged != current:
                raise ValueError(f"签名包与当前唯一机器定义源内容不一致：{standard_id}")
    return {"definition_count": len(paths), "bundled_count": len(bundled),
            "formal_evaluation_count": len(formal), "draft_count": len(paths) - len(bundled)}


def main() -> int:
    parser = argparse.ArgumentParser(description="校验开发、随包、正式评价范围")
    parser.add_argument("--package", type=Path, help="同时校验签名包的定义集合")
    args = parser.parse_args()
    try:
        print(json.dumps(validate_scope(package_path=args.package), ensure_ascii=False))
        return 0
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        print(f"交付范围校验失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
