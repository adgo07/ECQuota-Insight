from __future__ import annotations

import os

import pytest


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def qt_application(qt_app):
    from uebench.main import configure_application_font

    configure_application_font(qt_app)
    return qt_app
