"""独立启动与跨标准进入时，沿用最近一次成功正式保存的年度。"""
from uebench.ui.main_window import MainWindow

from .test_ui_phase1 import fill_and_calculate, installed_context, window


def test_saved_year_reused_for_new_forms_and_after_restart(window):
    coal = window.evaluation_editor("gb-29446-2019")
    coal.year_input.setText("2023")
    fill_and_calculate(window)
    assert window._evaluation_preferences.value("evaluation/statistics_year") == "2023"
    assert window.evaluation_editor("gb-16780-2021").year_input.text() == "2023"
    coal.year_input.setText("2024")
    restarted = MainWindow(window.context)
    try:
        for sid in ("gb-29446-2019", "gb-16780-2021", "gb-21342-2025"):
            assert restarted.evaluation_editor(sid).year_input.text() == "2023"
    finally:
        restarted.close()
