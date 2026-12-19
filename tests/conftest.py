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


@pytest.fixture
def synthetic_catalogue(monkeypatch):
    """仅为使用合成标准的应用测试注册虚拟目录，正式评价权限仍由各用例单独设置。"""
    from uebench.application import product_scope

    synthetic = {"gb-00000-2026", "gb-00001-2012", "gb-00003-2027", "gb-00004-2027", "gb-00005-2027", "gb-99999-2023"}
    monkeypatch.setattr(product_scope, "CATALOGUE_IDS", product_scope.CATALOGUE_IDS | synthetic)
