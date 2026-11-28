"""本批单位产品能耗限额候选适配器。设备能效标准在目录中单独标注。"""
METALS = frozenset("gb-" + n for n in
    "29435-2012 29447-2022 25323-2023 29145-2023 29435-2025 29447-2026 29448-2022 32032-2024 45549-2025 47835-2026 21345-2024".split())
CHEMICAL = frozenset("gb-" + n for n in
    "21344-2023 29141-2024 29141-2012 30251-2024 30530-2024 31830-2024 32051-2024 40878-2021 46029-2025 36889-2025".split())
PRODUCTS = frozenset("gb-" + n for n in
    "29450-2012 30182-2013 30185-2025 31825-2024 32044-2015 32047-2025 36887-2018 36890-2018 40877-2021 45246-2025".split())
PORT = "gb-31823-2021"
STANDARDS = METALS | CHEMICAL | PRODUCTS | {PORT}


def adapter_for(standard_id):
    if standard_id in METALS:
        from uebench.domain.nx15 import remaining_metals as adapter
    elif standard_id in CHEMICAL:
        from uebench.domain.nx15 import remaining_chemical as adapter
    elif standard_id in PRODUCTS:
        from uebench.domain.nx15 import remaining_products as adapter
    elif standard_id == PORT:
        from uebench.domain.nx15 import terminal as adapter
    else:
        raise ValueError("未知能耗限额标准")
    return adapter


CATALOGUE_ONLY_IDS = ('gb-21345-2024', 'gb-29145-2023', 'gb-29450-2012', 'gb-30182-2013', 'gb-30185-2025', 'gb-30530-2024', 'gb-31823-2021', 'gb-31830-2024', 'gb-32032-2024', 'gb-32044-2015', 'gb-32051-2024', 'gb-36887-2018', 'gb-36890-2018', 'gb-40877-2021', 'gb-40878-2021', 'gb-45246-2025')
