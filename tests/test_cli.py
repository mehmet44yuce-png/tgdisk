import pytest

from tgdisk.cli import normalize_phone


@pytest.mark.parametrize("raw", [
    "05321234567",
    "0532 123 45 67",
    "5321234567",
    "532 123 4567",
    "+905321234567",
    "+90 532 123 45 67",
    "905321234567",
    "00905321234567",
    "(0532) 123-45-67",
])
def test_normalize_phone_turkish_forms(raw):
    assert normalize_phone(raw) == "+905321234567"


def test_normalize_phone_keeps_foreign_number_with_plus():
    assert normalize_phone("+49 151 23456789") == "+4915123456789"


@pytest.mark.parametrize("raw", ["", "   ", "abc", "12345", "15123456789"])
def test_normalize_phone_rejects_unclear_input(raw):
    with pytest.raises(ValueError):
        normalize_phone(raw)
