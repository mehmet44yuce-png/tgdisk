import hashlib
import io
import os
import random

import pytest

from tgdisk import crypto
from tgdisk.config import BLOCK_SIZE
from tgdisk.core import DiskError
from tgdisk.index import AlreadyExists, DirectoryNotEmpty, NotFound

MB = BLOCK_SIZE


@pytest.mark.parametrize("size", [0, 1, MB - 1, MB, MB + 1, 4 * MB, 4 * MB + 1, 13 * MB + 12345])
async def test_put_get_roundtrip(disk, make_file, tmp_path, size):
    src, data = make_file("src.bin", size)
    node = await disk.put(src, "/dosya.bin")
    assert node.size == size
    assert node.sha256 == hashlib.sha256(data).hexdigest()
    assert len(disk.index.parts(node.id)) == max(1, -(-max(1, -(-size // MB)) // 4))
    out = tmp_path / "out.bin"
    await disk.get("/dosya.bin", out)
    assert out.read_bytes() == data


async def test_random_reads(disk, make_file):
    src, data = make_file("v.bin", 13 * MB + 777)
    node = await disk.put(src, "/video.mp4")
    rnd = random.Random(42)
    for _ in range(60):
        off = rnd.randrange(0, len(data))
        ln = rnd.choice([1, 100, MB, 3 * MB + 5, 9 * MB])
        assert await disk.read(node, off, ln) == data[off:off + ln]
    # parça sınırlarını kesen okuma
    assert await disk.read(node, 4 * MB - 10, 20) == data[4 * MB - 10: 4 * MB + 10]
    assert await disk.read(node, len(data) - 5, 100) == data[-5:]
    assert await disk.read(node, len(data) + 5, 100) == b""


async def test_ciphertext_does_not_contain_plaintext(disk, tmp_path):
    secret = b"COK-GIZLI-ICERIK-" * 1000
    await disk.put_stream(io.BytesIO(secret), len(secret), "/gizli.txt")
    for f in (tmp_path / "store").glob("*.bin"):
        blob = f.read_bytes()
        assert b"COK-GIZLI" not in blob
        assert b"gizli.txt" not in blob


async def test_header_allows_recovery_info(disk, master, make_file, tmp_path):
    src, _ = make_file("a.bin", 5 * MB)
    await disk.mkdir("/klasor")
    node = await disk.put(src, "/klasor/a.bin")
    parts = disk.index.parts(node.id)
    hdr = await disk.backend.read(parts[1].msg_id, 0, crypto.HEADER_SIZE)
    info = crypto.parse_header(master, hdr)
    assert info["uid"] == node.uid and info["part"] == 1 and info["parts"] == 2
    assert info["path"] == "/klasor/a.bin" and info["size"] == 5 * MB


async def test_tamper_detected(disk, make_file, tmp_path):
    src, data = make_file("t.bin", 2 * MB)
    node = await disk.put(src, "/t.bin")
    msg = disk.index.parts(node.id)[0].msg_id
    f = tmp_path / "store" / f"{msg:012d}.bin"
    b = bytearray(f.read_bytes())
    b[crypto.HEADER_SIZE + 50] ^= 0xFF
    f.write_bytes(bytes(b))
    with pytest.raises(crypto.CryptoError):
        await disk.read(node, 0, 100, use_cache=False)


async def test_dirs_mv_rm_trash(disk, make_file):
    src, data = make_file("x.bin", 3 * MB)
    await disk.mkdir("/a/b/c", parents=True)
    await disk.put(src, "/a/b/c/x.bin")
    with pytest.raises(AlreadyExists):
        await disk.mkdir("/a")
    assert [n.name for n in disk.ls("/a/b")] == ["c"]

    await disk.mv("/a/b/c/x.bin", "/a/y.bin")
    assert disk.stat("/a/y.bin").size == 3 * MB
    await disk.mv("/a/y.bin", "/a/b")                 # klasörün içine
    assert disk.stat("/a/b/y.bin")
    with pytest.raises(Exception):
        await disk.mv("/a", "/a/b/c")                 # kendi içine

    with pytest.raises(DirectoryNotEmpty):
        await disk.rm("/a")
    await disk.rm("/a", recursive=True)
    with pytest.raises(NotFound):
        disk.stat("/a/b/y.bin")
    trash = disk.index.trash()
    assert [n.name for n in trash] == ["a"]           # yalnızca üst kayıt listelenir

    await disk.restore(trash[0].id)
    assert disk.stat("/a/b/y.bin").size == 3 * MB


async def test_overwrite_keeps_old_version_in_trash(disk, tmp_path):
    v1, v2 = os.urandom(MB + 3), os.urandom(2 * MB)
    await disk.put_stream(io.BytesIO(v1), len(v1), "/f.bin")
    await disk.put_stream(io.BytesIO(v2), len(v2), "/f.bin")
    node = disk.stat("/f.bin")
    assert await disk.read(node, 0, len(v2)) == v2
    trash = disk.index.trash()
    assert len(trash) == 1 and trash[0].size == len(v1)
    assert await disk.read(trash[0], 0, len(v1)) == v1


async def test_empty_trash_deletes_messages(disk, make_file, tmp_path):
    src, _ = make_file("e.bin", 9 * MB)
    await disk.put(src, "/e.bin")
    store = tmp_path / "store"
    assert len(list(store.glob("*.bin"))) == 3
    await disk.rm("/e.bin")
    assert len(list(store.glob("*.bin"))) == 3        # çöpteyken hâlâ duruyor
    n = await disk.empty_trash()
    assert n == 3
    assert list(store.glob("*.bin")) == []
    assert disk.index.usage()["trash_files"] == 0


async def test_failed_upload_is_cleaned(disk, tmp_path):
    class Flaky:
        def __init__(self, data):
            self.b = io.BytesIO(data)

        def read(self, n):
            if self.b.tell() > 5 * MB:
                raise OSError("disk okunamadı")
            return self.b.read(n)

    data = os.urandom(10 * MB)
    with pytest.raises(OSError):
        await disk.put_stream(Flaky(data), len(data), "/yarim.bin")
    assert disk.index.try_resolve("/yarim.bin") is None
    assert disk.index.stale_uploads() == []
    assert list((tmp_path / "store").glob("*.bin")) == []   # yüklenen ilk parça da silindi
    assert list((tmp_path / "tmp").glob("*.bin")) == []


async def test_source_shrinks(disk):
    with pytest.raises(DiskError):
        await disk.put_stream(io.BytesIO(b"abc"), 10, "/kisa.bin")
    assert disk.index.try_resolve("/kisa.bin") is None


async def test_interrupted_upload_recovered_on_start(disk, master):
    wrapped = crypto.wrap_file_key(master, crypto.new_file_key())
    node = disk.index.begin_file(1, "asili.bin", 100, 0, wrapped, 4)
    assert disk.index.try_resolve("/asili.bin") is None
    assert await disk.recover_interrupted() == 1
    with pytest.raises(NotFound):
        disk.index.node(node.id)


async def test_verify(disk, make_file, tmp_path):
    src, _ = make_file("v.bin", 6 * MB)
    node = await disk.put(src, "/v.bin")
    assert await disk.verify(deep=True) == []
    msg = disk.index.parts(node.id)[1].msg_id
    (tmp_path / "store" / f"{msg:012d}.bin").unlink()
    probs = await disk.verify()
    assert len(probs) == 1 and probs[0].part == 1


async def test_turkish_names(disk):
    await disk.mkdir("/Ürün Görselleri/Şubat", parents=True)
    await disk.put_stream(io.BytesIO(b"merhaba"), 7, "/Ürün Görselleri/Şubat/çiçek ışık.txt")
    n = disk.stat("/Ürün Görselleri/Şubat/çiçek ışık.txt")
    assert await disk.read(n, 0, 7) == b"merhaba"
    assert disk.index.path_of(n.id) == "/Ürün Görselleri/Şubat/çiçek ışık.txt"
