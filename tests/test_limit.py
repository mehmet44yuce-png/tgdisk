"""Günlük yükleme sınırı ve toplu yükleme uyarısı.

Saat gerçek zamana göredir (sabit bir tarih değil): testler hangi gün çalışırsa çalışsın aynı
sonucu verir."""

import json
import time

import pytest

from tgdisk.config import Config
from tgdisk.index import Index
from tgdisk.limit import GIB, Limiter

DAY = 24 * 3600


class Clock:
    def __init__(self):
        self.now = time.time()

    def __call__(self):
        return self.now


@pytest.fixture
def setup(tmp_path):
    idx = Index(tmp_path / "index.db")
    cfg = Config(gunluk_sinir_gb=20, gunluk_sinir_dosya=2000)
    clock = Clock()
    lim = Limiter(idx, cfg, tmp_path, clock=clock, cache_dir=tmp_path)
    yield idx, lim, clock, tmp_path
    idx.close()


def test_risk_choice_survives_queue_not_yet_seen(setup):
    """Kopya yeni başlarken (kuyruk henüz 0 görünürken) seçilen 'risk' silinmez;
    yalnız dolu kuyruk boşalınca sıfırlanır."""
    _, lim, clock, home = setup
    (home / "toplu.json").write_text(json.dumps({"secim": "risk", "zaman": clock.now}))
    lim.set_queue(0, 0)
    assert lim.mode() == "risk"
    lim.set_queue(5 * GIB, 3)
    lim.set_queue(0, 0)
    assert json.loads((home / "toplu.json").read_text()) == {}


def test_cli_bulk_warning_only_when_over_limit(setup):
    from tgdisk.limit import bulk_warning
    idx, lim, clock, _ = setup
    assert bulk_warning(lim, 5 * GIB, 100) is None
    idx.record_upload(clock.now - 60, 18 * GIB)
    msg = bulk_warning(lim, 5 * GIB, 100)
    assert msg and "20 GB" in msg and "Telegram" in msg
    assert bulk_warning(lim, 1, 2500) is not None       # dosya sayısı da sayılır
    assert lim.queue_bytes == 0                         # sürücü kuyruğuna karışmaz


def test_upload_record_survives_reopen_and_slides(tmp_path):
    idx = Index(tmp_path / "i.db")
    now = time.time()
    idx.record_upload(now - DAY - 10, 5 * GIB)      # pencerenin dışında
    idx.record_upload(now - 100, 3 * GIB)
    idx.record_upload(now - 50, 1 * GIB)
    idx.close()
    idx = Index(tmp_path / "i.db")
    assert idx.usage_since(now - DAY) == (4 * GIB, 2)
    idx.close()


def test_normal_under_limit(setup):
    idx, lim, clock, _ = setup
    idx.record_upload(clock.now - 10, 5 * GIB)
    lim.set_queue(2 * GIB, 10)
    s = lim.state()
    assert s["mod"] == "normal" and s["uyari"] is False
    assert lim.allow(1 * GIB) == 0


def test_warning_exactly_when_limit_would_bite(setup):
    idx, lim, clock, _ = setup
    idx.record_upload(clock.now - 10, 15 * GIB)
    lim.set_queue(5 * GIB, 1)                       # 15 + 5 = 20: sınırda, henüz aşmıyor
    assert lim.state()["uyari"] is False
    lim.set_queue(5 * GIB + 1, 1)
    s = lim.state()
    assert s["uyari"] is True and s["mod"] == "guvenli"


def test_file_count_limit_also_warns(setup):
    _idx, lim, _clock, _ = setup
    lim.set_queue(1 * GIB, 2001)
    assert lim.state()["uyari"] is True


def test_safe_mode_defers_until_window_frees(setup):
    idx, lim, clock, _ = setup
    idx.record_upload(clock.now - 3600, 20 * GIB)  # bugünün hakkı doldu
    lim.set_queue(1 * GIB, 1)
    wait = lim.allow(1 * GIB)
    assert wait > 0
    clock.now += DAY - 3600 + 1                     # en eski yükleme pencereden çıktı
    assert lim.allow(1 * GIB) == 0


def test_single_file_larger_than_limit_goes_when_window_empty(setup):
    _idx, lim, _clock, _ = setup
    assert lim.allow(30 * GIB) == 0


def test_risk_lifts_limit_until_queue_empties(setup):
    idx, lim, clock, home = setup
    idx.record_upload(clock.now - 10, 20 * GIB)
    lim.set_queue(40 * GIB, 100)
    (home / "toplu.json").write_text(json.dumps({"secim": "risk", "zaman": clock.now}),
                                     encoding="utf-8")
    assert lim.state()["mod"] == "risk" and lim.allow(1 * GIB) == 0
    lim.set_queue(0, 0)                             # toplu iş bitti
    lim.set_queue(5 * GIB, 1)
    assert lim.state()["mod"] == "guvenli" and lim.allow(1 * GIB) > 0


def test_risk_expires_after_24_hours(setup):
    idx, lim, clock, home = setup
    (home / "toplu.json").write_text(json.dumps({"secim": "risk", "zaman": clock.now}),
                                     encoding="utf-8")
    lim.set_queue(40 * GIB, 100)
    assert lim.state()["mod"] == "risk"
    clock.now += DAY + 1
    idx.record_upload(clock.now - 10, 20 * GIB)
    assert lim.state()["mod"] == "guvenli"


def test_prompt_once_per_batch(setup):
    idx, lim, clock, _ = setup
    idx.record_upload(clock.now - 10, 20 * GIB)
    lim.set_queue(5 * GIB, 3)
    assert lim.should_prompt() is True
    assert lim.should_prompt() is False             # aynı toplu iş: bir kez
    lim.set_queue(0, 0)
    lim.set_queue(5 * GIB, 3)
    assert lim.should_prompt() is True              # yeni toplu iş: yeniden sorar


def test_state_numbers_for_window(setup):
    idx, lim, clock, _ = setup
    idx.record_upload(clock.now - 10, 20 * GIB)
    lim.set_queue(85 * GIB, 12400)
    s = lim.state()
    assert s["bugun_gb"] == 20 and s["sinir_gb"] == 20 and s["sinir_dosya"] == 2000
    assert s["bekleyen_gb"] == 85 and s["bekleyen_dosya"] == 12400
    assert 4 < s["tahmini_gun"] <= 7
    assert s["bos_yer_gb"] > 0
