import pytest

from tgdisk import crypto
from tgdisk.config import BLOCK_SIZE
from tgdisk.crypto import Layout


def test_vault_roundtrip():
    vault, master, rk = crypto.create_vault("dogru-parola-123")
    assert crypto.unlock_vault(vault, "dogru-parola-123") == master
    assert crypto.unlock_vault_with_recovery(vault, rk) == master
    assert crypto.unlock_vault_with_recovery(vault, rk.lower().replace("-", " ")) == master
    with pytest.raises(crypto.WrongPassword):
        crypto.unlock_vault(vault, "yanlis-parola-123")


def test_change_password():
    vault, master, rk = crypto.create_vault("eski-parola-123")
    v2 = crypto.change_password(vault, master, "yeni-parola-456")
    assert crypto.unlock_vault(v2, "yeni-parola-456") == master
    assert crypto.unlock_vault_with_recovery(v2, rk) == master
    with pytest.raises(crypto.WrongPassword):
        crypto.unlock_vault(v2, "eski-parola-123")


def test_block_tamper_and_reorder_detected():
    fk = crypto.new_file_key()
    ct = crypto.encrypt_block(fk, 0, 5, False, b"x" * 100)
    assert crypto.decrypt_block(fk, 0, 5, False, ct) == b"x" * 100
    bad = bytearray(ct)
    bad[3] ^= 1
    with pytest.raises(crypto.CryptoError):
        crypto.decrypt_block(fk, 0, 5, False, bytes(bad))
    with pytest.raises(crypto.CryptoError):      # başka konum
        crypto.decrypt_block(fk, 0, 6, False, ct)
    with pytest.raises(crypto.CryptoError):      # "son blok" bilgisi değişti (kesme saldırısı)
        crypto.decrypt_block(fk, 0, 5, True, ct)


def test_header_roundtrip(master):
    info = {"uid": "abc", "path": "/a/ğüşıöç.txt", "part": 2}
    h = crypto.build_header(master, info)
    assert len(h) == crypto.HEADER_SIZE
    assert crypto.parse_header(master, h) == info
    with pytest.raises(crypto.CryptoError):
        crypto.parse_header(crypto.new_file_key(), h)


def test_layout():
    lay = Layout(size=10 * BLOCK_SIZE + 5, blocks_per_part=4)
    assert lay.total_blocks == 11
    assert lay.total_parts == 3
    assert lay.block_plain_len(10) == 5
    assert lay.part_of(9) == (2, 1)
    assert Layout(0, 4).total_blocks == 1 and Layout(0, 4).block_plain_len(0) == 0
    assert Layout(8 * BLOCK_SIZE, 4).total_parts == 2
