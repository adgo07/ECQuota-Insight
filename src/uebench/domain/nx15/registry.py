"""产业试算标准与领域适配器的固定对应关系。"""

from types import ModuleType

from . import (
    coal,
    construction_products,
    materials,
    metals,
    power_metals,
    process_chemistry,
    remaining_chemical,
    remaining_metals,
    remaining_products,
    terminal,
)


_BATCH_ONE = (
    (coal, "29445-2025 29995-2024 30180-2024 29436-2023 21341-2022"),
    (metals, "21346-2022 21347-2023 21351-2023 25324-2022 21370-2017"),
    (materials, "36888-2018 38263-2019 33654-2017 36892-2018 30526-2019"),
)
_BATCH_TWO = (
    (power_metals, "21256-2025 21258-2024 45247-2025 31335-2024 21350-2023"),
    (process_chemistry, "21257-2024 21343-2023 29140-2024 29449-2024 29438-2012"),
    (construction_products, "21252-2023 21340-2019 30183-2013 30184-2013 36891-2018"),
)
_REMAINING = (
    (remaining_metals,
     "29435-2012 29447-2022 25323-2023 29145-2023 29435-2025 29447-2026 "
     "29448-2022 32032-2024 45549-2025 47835-2026 21345-2024"),
    (remaining_chemical,
     "21344-2023 29141-2024 29141-2012 30251-2024 30530-2024 31830-2024 "
     "32051-2024 40878-2021 46029-2025 36889-2025"),
    (remaining_products,
     "29450-2012 30182-2013 30185-2025 31825-2024 32044-2015 32047-2025 "
     "36887-2018 36890-2018 40877-2021 45246-2025"),
    (terminal, "31823-2021"),
)


def _build_index(groups: tuple[tuple[ModuleType, str], ...]) -> dict[str, ModuleType]:
    return {f"gb-{number}": adapter for adapter, numbers in groups for number in numbers.split()}


_FIRST_ADAPTERS = _build_index(_BATCH_ONE)
_SECOND_ADAPTERS = _build_index(_BATCH_TWO)
_REMAINING_ADAPTERS = _build_index(_REMAINING)
_ADAPTERS = _FIRST_ADAPTERS | _SECOND_ADAPTERS | _REMAINING_ADAPTERS

BATCH_ONE = frozenset(_FIRST_ADAPTERS)
BATCH_TWO = frozenset(_SECOND_ADAPTERS)
STANDARDS = frozenset(_ADAPTERS)


def adapter_for(standard_id: str) -> ModuleType:
    try:
        return _ADAPTERS[standard_id]
    except KeyError:
        raise ValueError("未知能耗限额标准") from None
