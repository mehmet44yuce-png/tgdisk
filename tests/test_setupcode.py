"""Kurulum kodu: API bilgilerini diğer bilgisayara tek satırla taşır."""

import pytest

from tgdisk import cli
from tgdisk.config import Config, Paths, save_config
from tgdisk.setupcode import SetupCode, SetupCodeError, make_code, parse_code, validate_api


def test_roundtrip():
    c = make_code(1234567, "a" * 32, -100123)
    assert c.startswith("TGD1-")
    assert parse_code(c) == SetupCode(1234567, "a" * 32, -100123)


def test_pasted_with_noise_is_accepted():
    c = make_code(42, "0123456789abcdef" * 2, None)
    noisy = f'  "{c[:10]}\n {c[10:25]}\r\n{c[25:]}" > '
    assert parse_code(noisy) == SetupCode(42, "0123456789abcdef" * 2, None)
    assert parse_code(f"<{c}>") == SetupCode(42, "0123456789abcdef" * 2, None)


@pytest.mark.parametrize("wrap", [
    "“{}”", "‘{}’", "{}.", "Kodum: {} teşekkürler", "`{}`", "﻿{}",
    "{}​", "({})",
])
def test_paste_damage_from_mail_and_phones_is_tolerated(wrap):
    c = make_code(42, "0123456789abcdef" * 2, -77)
    assert parse_code(wrap.format(c)) == SetupCode(42, "0123456789abcdef" * 2, -77)


def test_invisible_chars_inside_code_are_ignored():
    c = make_code(42, "0123456789abcdef" * 2, -77)
    damaged = c[:12] + "­" + c[12:20] + "​" + c[20:]
    assert parse_code(damaged).api_id == 42


@pytest.mark.parametrize("bad",["", "TGD2-abc-00000000", "merhaba", "TGD1-", "TGD1-abc"])
def test_garbage_rejected(bad):
    with pytest.raises(SetupCodeError, match="Kurulum kodu"):
        parse_code(bad)


def test_one_changed_char_is_caught():
    c = make_code(42, "b" * 32, None)
    for i in range(5, len(c)):
        if c[i] == "-":
            continue
        flipped = c[:i] + ("A" if c[i] != "A" else "B") + c[i + 1:]
        with pytest.raises(SetupCodeError):
            parse_code(flipped)


def test_validate_api():
    assert validate_api(" 123 ", "AB" * 16) == (123, "ab" * 16)
    for bad in [("12a", "a" * 32), ("", "a" * 32), ("123", "a" * 31), ("123", "g" * 32)]:
        with pytest.raises(SetupCodeError):
            validate_api(*bad)


def test_cli_prints_code_and_writes_nothing(tmp_path, capsys):
    save_config(Paths(tmp_path), Config(api_id=7, api_hash="c" * 32, channel_id=-1005))
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    cli.main(["--home", str(tmp_path), "kurulum-kodu"])
    out = capsys.readouterr().out
    code = next(w for w in out.split() if w.startswith("TGD1-"))
    assert parse_code(code) == SetupCode(7, "c" * 32, -1005)
    assert "Kurulum kodu" in out and "yapıştırın" in out and "hesabınıza" in out
    after = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    assert after == before                       # hiçbir dosya yazılmadı ya da değişmedi


def test_cli_refuses_local_backend(tmp_path, capsys):
    save_config(Paths(tmp_path), Config(backend="local", local_store=str(tmp_path / "s")))
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(tmp_path), "kurulum-kodu"])
    assert e.value.code == 1
    assert "TGD1-" not in capsys.readouterr().out
