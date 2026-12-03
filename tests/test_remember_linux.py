"""Linux: ana anahtar sistemin parola kasasında (Secret Service) saklanır; dosyaya yazılmaz."""

import sys

import pytest

from tgdisk import remember, remember_linux
from tgdisk.config import Paths


class FakeItem:
    def __init__(self, store, attrs, secret):
        self._store, self.attrs, self.secret = store, attrs, secret

    def get_secret(self):
        return self.secret

    def delete(self):
        self._store.items.remove(self)


class FakeStore:
    """secretstorage bağlantısı + varsayılan koleksiyonun yerine geçer."""

    def __init__(self):
        self.items = []

    def search(self, attrs):
        return [i for i in self.items if all(i.attrs.get(k) == v for k, v in attrs.items())]

    def create(self, label, attrs, secret):
        for i in self.search(attrs):
            i.delete()
        self.items.append(FakeItem(self, dict(attrs), secret))


@pytest.fixture
def linux(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    store = FakeStore()
    monkeypatch.setattr(remember_linux, "_open", lambda: store)
    return Paths(tmp_path / "home"), store


VAULT = {"master_by_recovery": "abc"}


def test_save_and_load_roundtrip_without_files(linux):
    paths, store = linux
    remember.save_remembered(paths, b"k" * 32, VAULT)
    assert remember.load_remembered(paths, VAULT) == b"k" * 32
    assert remember.has_remembered(paths)
    assert not (paths.home / "master.dpapi").exists()
    assert len(store.items) == 1 and store.items[0].attrs["uygulama"] == "tgdisk"


def test_other_vault_is_ignored(linux):
    paths, _ = linux
    remember.save_remembered(paths, b"k" * 32, VAULT)
    assert remember.load_remembered(paths, {"master_by_recovery": "baska"}) is None


def test_forget_deletes(linux):
    paths, store = linux
    remember.save_remembered(paths, b"k" * 32, VAULT)
    assert remember.forget(paths) is True
    assert store.items == [] and not remember.has_remembered(paths)


def test_no_secret_service(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")

    def boom():
        raise remember_linux.Unavailable("yok")
    monkeypatch.setattr(remember_linux, "_open", boom)
    paths = Paths(tmp_path)
    assert remember.available() is False
    assert remember.load_remembered(paths, VAULT) is None
    assert remember.has_remembered(paths) is False
    with pytest.raises(OSError):
        remember.save_remembered(paths, b"k" * 32, VAULT)


def test_windows_available(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert remember.available() is True
