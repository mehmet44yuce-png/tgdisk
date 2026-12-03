import os
import secrets

import pytest

from tgdisk import crypto
from tgdisk.backends.local import LocalBackend
from tgdisk.core import Disk
from tgdisk.index import Index


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "windows: Windows'a özgü davranış (VBS, exe, sürücü harfi, DPAPI); Linux "
        "karşılığı *_linux.py testlerinde")


def pytest_collection_modifyitems(config, items):
    import sys
    if sys.platform == "win32":
        return
    skip = pytest.mark.skip(reason="yalnız Windows (Linux karşılığı ayrı testte)")
    for item in items:
        if "windows" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def master():
    return secrets.token_bytes(32)


@pytest.fixture
def disk(tmp_path, master):
    idx = Index(tmp_path / "index.db")
    be = LocalBackend(tmp_path / "store")
    d = Disk(idx, be, master, tmp_path / "tmp", blocks_per_part=4)  # 4 MiB parça
    yield d
    idx.close()


@pytest.fixture
def make_file(tmp_path):
    def _make(name: str, size: int) -> tuple[str, bytes]:
        data = os.urandom(size)
        p = tmp_path / name
        p.write_bytes(data)
        return str(p), data
    return _make


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    # Testlerde Argon2'yi hafiflet
    monkeypatch.setattr(crypto, "ARGON2_MEMORY_KIB", 8 * 1024)
    monkeypatch.setattr(crypto, "ARGON2_TIME", 1)
