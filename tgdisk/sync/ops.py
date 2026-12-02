"""Eşitleme sabitleri, op kurucuları ve belge kodlama."""

from __future__ import annotations

POS_MUL = 1_000_000              # kanal konumu = msg_id * POS_MUL + belgedeki sıra
PUSH_DEBOUNCE = 3.0              # sn: yerel değişiklikler bu kadar biriktirilip gönderilir
PULL_INTERVAL = 30.0             # sn: kanal bu aralıkla yoklanır
SNAPSHOT_EVERY = 1000            # op: bu kadar değişiklikte bir anlık görüntü
RESCUE_AFTER = 24 * 3600         # sn: üst klasörü gelmeyen kayıt "Kurtarılanlar"a
PURGE_DELAY = 7 * 24 * 3600      # sn: kalıcı silinen parçalar Telegram'dan bu kadar sonra silinir
SEEN_KEEP = 30 * 24 * 3600       # sn: tekrar koruması için görülen op kimlikleri
ROOT_UID = "root"
RESCUE_UID = "recovered"
RESCUE_NAME = "Kurtarılanlar"
