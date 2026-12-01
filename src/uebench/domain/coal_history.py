"""从旧选煤规则快照校验保存时的哈希，保留原 JSON 的字段集合。"""
import hashlib
import json

from pydantic import PrivateAttr

from .models import StandardDefinition


class HistoricalCoalStandard(StandardDefinition):
    _saved_json: str = PrivateAttr()

    def original_hash(self) -> str:
        original = json.loads(self._saved_json)
        if self.model_dump(mode="json") != StandardDefinition.model_validate(original).model_dump(mode="json"):
            raise ValueError("选煤历史规则快照内容已改变，无法核对原始规则哈希。")
        canonical = json.dumps(original, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def retain_saved_coal_fields(standard: StandardDefinition, saved_json: str) -> StandardDefinition:
    if standard.id == "gb-29446-2019" and json.loads(saved_json) != standard.model_dump(mode="json"):
        historical = HistoricalCoalStandard.model_validate_json(saved_json)
        historical._saved_json = saved_json
        return historical
    return standard
