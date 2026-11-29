"""水泥试算应用入口。"""

from .standard_modules import gb16780, get_standard_module

trial_definition = gb16780.trial_definition


def assess_cement(catalogue, request):
    return get_standard_module(gb16780.STANDARD_ID).assess(catalogue, request)
