"""内置试点计算模块的静态注册入口。"""

from types import ModuleType

from uebench.application.standard_record_operations import DEFAULT_RECORD_OPERATIONS, StandardRecordOperations


GB16780_STANDARD_ID = "gb-16780-2021"
GB21342_STANDARD_ID = "gb-21342-2025"
GB30185_STANDARD_ID = "gb-30185-2025"


def get_standard_module(standard_id: str) -> ModuleType | None:
    """按精确版本 ID 查找试点，仅导入该标准的模块。"""
    if standard_id == GB16780_STANDARD_ID:
        from . import gb16780

        return gb16780
    if standard_id == GB21342_STANDARD_ID:
        from . import gb21342

        return gb21342
    if standard_id == GB30185_STANDARD_ID:
        from . import gb30185

        return gb30185
    return None


def get_record_operations(standard_id: str) -> StandardRecordOperations:
    """取得标准的记录操作。普通记录继续走共用流程。"""
    return getattr(get_standard_module(standard_id), "RECORD_OPERATIONS", DEFAULT_RECORD_OPERATIONS)
