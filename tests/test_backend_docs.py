"""Kanal belgeleri: listeleme, en yeni belge, indirme, sabitleme (yerel arka uç)."""

from tgdisk.backends.local import LocalBackend


def _file(tmp_path, name: str, data: bytes):
    p = tmp_path / name
    p.write_bytes(data)
    return p


async def test_list_after_returns_names_in_order(tmp_path):
    a = LocalBackend(tmp_path / "store")
    b = LocalBackend(tmp_path / "store")          # aynı kanal, ikinci "bilgisayar"
    m1 = await a.upload(_file(tmp_path, "x", b"xx"), "aa.dat")
    m2 = await b.upload(_file(tmp_path, "y", b"yyy"), "bb.pak")
    docs = await a.list_after(0)
    assert [d.name for d in docs] == ["aa.dat", "bb.pak"]
    assert [d.msg_id for d in docs] == [m1, m2] and m1 < m2
    assert [d.size for d in docs] == [2, 3]
    assert [d.name for d in await b.list_after(m1)] == ["bb.pak"]


async def test_latest_doc_and_download(tmp_path):
    be = LocalBackend(tmp_path / "store")
    assert await be.latest_doc(".pak") is None
    await be.upload(_file(tmp_path, "p1", b"eski"), "11.pak")
    await be.upload(_file(tmp_path, "d", b"gunluk"), "22.dat")
    m = await be.upload(_file(tmp_path, "p2", b"yeni"), "33.pak")
    doc = await be.latest_doc(".pak")
    assert doc.msg_id == m and doc.name == "33.pak"
    assert await be.download(m) == b"yeni"


async def test_pin_roundtrip(tmp_path):
    a = LocalBackend(tmp_path / "store")
    assert await a.pinned() is None
    m1 = await a.upload(_file(tmp_path, "v1", b"{}"), "k1.cfg")
    m2 = await a.upload(_file(tmp_path, "v2", b"{ }"), "k2.cfg")
    await a.pin(m1)
    assert (await a.pinned()).msg_id == m1
    await a.pin(m2)
    b = LocalBackend(tmp_path / "store")
    doc = await b.pinned()
    assert doc.msg_id == m2 and doc.name == "k2.cfg" and doc.size == 3


async def test_delete_removes_name_sidecar(tmp_path):
    be = LocalBackend(tmp_path / "store")
    m1 = await be.upload(_file(tmp_path, "x", b"1"), "a.dat")
    m2 = await be.upload(_file(tmp_path, "y", b"2"), "b.dat")
    await be.delete([m1])
    assert [d.msg_id for d in await be.list_after(0)] == [m2]
    assert not list((tmp_path / "store").glob(f"{m1:012d}.*"))
