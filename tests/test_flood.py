"""Telegram'ın hız sınırı (flood wait) cezası görünür olmalı: günlükte ve `tgdisk status`'ta."""

import json
import time

import pytest

from tgdisk import cli, mount
from tgdisk.backends.local import LocalBackend
from tgdisk.mount import read_status


async def test_telegram_backend_reports_flood_wait_until():
    from tgdisk.backends.telegram import TelegramBackend
    be = TelegramBackend(1, "0" * 32)
    now = time.time()
    be.client._flood_waited_requests = {1: now + 600, 2: now + 60}
    assert be.wait_until() == pytest.approx(now + 600)
    be.client._flood_waited_requests = {1: now - 5}
    assert be.wait_until() is None


def test_local_backend_never_waits(tmp_path):
    assert LocalBackend(tmp_path).wait_until() is None


class _Proc:
    def poll(self):
        return None


async def test_watch_logs_telegram_wait_and_writes_it_to_status(tmp_path, monkeypatch):
    until = time.time() + 900
    said = []

    async def no_stats(rc):
        return None

    async def fake_sleep(_s):
        mount.stop_file(tmp_path).write_text("")          # ikinci turda dur

    monkeypatch.setattr(mount, "_stats", no_stats)
    monkeypatch.setattr(mount.asyncio, "sleep", fake_sleep)
    await mount._watch(_Proc(), None, said.append, tmp_path, "T:",
                       lambda: {"wait_until": until})
    assert any("Telegram" in m and "bekletiyor" in m for m in said)
    assert read_status(tmp_path)["wait_until"] == pytest.approx(until)


async def test_watch_says_the_same_wait_once(tmp_path, monkeypatch):
    until = time.time() + 900
    said, rounds = [], {"n": 0}

    async def no_stats(rc):
        return None

    async def fake_sleep(_s):
        rounds["n"] += 1
        if rounds["n"] >= 3:
            mount.stop_file(tmp_path).write_text("")

    monkeypatch.setattr(mount, "_stats", no_stats)
    monkeypatch.setattr(mount.asyncio, "sleep", fake_sleep)
    await mount._watch(_Proc(), None, said.append, tmp_path, "T:",
                       lambda: {"wait_until": until})
    assert sum("bekletiyor" in m for m in said) == 1


def test_status_prints_telegram_wait(tmp_path, capsys, monkeypatch):
    (tmp_path / "mount.status.json").write_text(json.dumps(
        {"drive": "T:", "pending": 5, "wait_until": time.time() + 900}))
    monkeypatch.setattr(cli, "_is_running", lambda paths: True)
    cli.main(["--home", str(tmp_path), "status"])
    out = capsys.readouterr().out
    assert "Telegram yüklemeyi" in out and "bekletiyor" in out


def test_status_ignores_finished_wait(tmp_path, capsys, monkeypatch):
    (tmp_path / "mount.status.json").write_text(json.dumps(
        {"drive": "T:", "pending": 0, "wait_until": time.time() - 10}))
    monkeypatch.setattr(cli, "_is_running", lambda paths: True)
    cli.main(["--home", str(tmp_path), "status"])
    assert "bekletiyor" not in capsys.readouterr().out
