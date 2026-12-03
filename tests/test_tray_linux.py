"""Linux tepsi simgesi: AppIndicator yoksa simge yok; sihirbaz bunu söyler."""

import os
import sys

import pytest
from test_wizard import FakePlatform, _installed_home, make, store  # noqa: F401

from tgdisk import tray


def test_windows_always_available(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert tray.available() is True


def test_linux_needs_appindicator(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(tray, "_appindicator_present", lambda: False)
    assert tray.available() is False
    monkeypatch.setattr(tray, "_appindicator_present", lambda: True)
    assert tray.available() is True


def test_linux_backend_env(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("PYSTRAY_BACKEND", raising=False)
    tray.select_backend()
    assert os.environ["PYSTRAY_BACKEND"] == "appindicator"
    monkeypatch.setenv("PYSTRAY_BACKEND", "xorg")          # kullanıcının seçimi korunur
    tray.select_backend()
    assert os.environ["PYSTRAY_BACKEND"] == "xorg"


def test_wizard_reports_tray_missing(make, monkeypatch):
    monkeypatch.setattr(tray, "available", lambda: False)
    w = make()
    _installed_home(w)
    assert w.state()["tray_ok"] is False
    monkeypatch.setattr(tray, "available", lambda: True)
    assert w.state()["tray_ok"] is True
