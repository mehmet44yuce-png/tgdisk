# TgDisk

Telegram'ı uçtan uca şifreli bir depolama alanı olarak kullanan ve Windows'ta
`T:` sürücüsü olarak görünen sanal disk. Kendi Telegram API anahtarınızla çalışır;
dosyalarınız bilgisayarınızda şifrelenir, Telegram'a yalnızca anlamsız veri gider.

> **Durum:** Komut satırı ve `T:` sürücüsü çalışıyor; gerçek Telegram'da 1 GiB'tan büyük
> dosyalarla denendi. Sırada: aynı diski birden çok bilgisayarda kullanma ve tek tıkla kurulum.

## Nasıl çalışır

```
Gezgin (T:) → rclone + WinFsp → TgDisk (yalnızca 127.0.0.1) → şifreleme → özel Telegram kanalı
                                              │
                                SQLite dizin (klasör ağacı, parça → mesaj eşlemesi)
```

- **Şifreleme bilgisayarda yapılır.** Dosyalar 1 MiB'lık bloklar halinde AES-256-GCM ile
  şifrelenir ve 1 GiB'lık parçalar halinde kanala yüklenir. Belge adları rastgeledir;
  gerçek dosya adları ve klasör yapısı Telegram'a hiç gitmez.
- **Anahtarlar:** parola → Argon2id → ana anahtar → her dosya sürümü için ayrı anahtar.
  Kurulumda verilen **kurtarma anahtarı**, parola unutulursa tek çaredir.
- **Telegram oturumu** ana anahtarla şifrelenip saklanır (`session.enc`).
- **Rastgele erişim:** Büyük bir videonun ortasını açmak tüm dosyayı indirmeyi gerektirmez.
- **Bütünlük:** Bloklar kimlik doğrulamalı şifrelenir; değiştirilmiş ya da kesilmiş veri
  tespit edilir, indirmede SHA-256 da kontrol edilir.
- **Çöp kutusu:** Silinen ya da üzerine yazılan dosyalar önce çöp kutusuna gider
  (`T:\Çöp Kutusu`); Telegram'dan ancak oradan da silinince kalıcı olarak gider.

## Kurulum (Windows)

1. Python 3.11+ ve [WinFsp](https://winfsp.dev) kurun, rclone'u kurun:
   `winget install WinFsp.WinFsp Rclone.Rclone`
2. Bu iş için **ayrı bir Telegram hesabı** kullanın (ana hesabınızı değil).
3. O hesapla <https://my.telegram.org> → *API development tools* → bir uygulama oluşturup
   **API ID** ve **API hash** alın.
4. Projeyi indirip kurun:

```powershell
git clone https://github.com/mehmet44yuce-png/tgdisk.git
cd tgdisk
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
tgdisk init
```

`init` API bilgilerini ve parolayı sorar, kurtarma anahtarını gösterir, Telegram'a giriş
yapar ve özel bir kanal oluşturur (adı `config.json` → `channel_title`, varsayılan "Arşiv").

5. Sürücüyü açın:

```powershell
tgdisk remember             # isteğe bağlı: bu bilgisayarda parolayı Windows'a emanet et
tgdisk autostart on --now   # T: Windows açılışında, pencere açmadan gelsin
```

Veriler `%LOCALAPPDATA%\TgDisk` altında durur (`--home` ya da `TGDISK_HOME` ile değiştirilebilir):

| Dosya | İçerik |
|---|---|
| `vault.json` | Parola ve kurtarma anahtarıyla sarılmış ana anahtar |
| `master.dpapi` | `tgdisk remember` ile Windows'a emanet edilen anahtar (yalnızca bu kullanıcı açar) |
| `session.enc` | Şifreli Telegram oturumu |
| `index.db` | Klasör ağacı ve parça eşlemesi (**düzenli yedekleyin**) |
| `config.json` | API ID, kanal kimliği, sürücü ayarları |
| `cache\` | rclone ön belleği (varsayılan en fazla 20 GB) |

## Komutlar

```text
tgdisk mount                        T: sürücüsünü bu pencerede aç (Ctrl+C ile kapanır)
tgdisk autostart on|off [--now]     Windows açılışında gizli başlat / kapat
tgdisk status                       sürücü açık mı, bekleyen yükleme var mı
tgdisk stop                         yüklemeler bitince sürücüyü kapat
tgdisk remember | forget            bu bilgisayarda parolayı hatırla / unut

tgdisk info                         kullanım özeti
tgdisk ls [yol] [-l]                listele
tgdisk mkdir [-p] /Arşiv/2026       klasör oluştur
tgdisk put video.mp4 /Arşiv/2026/   yükle  (klasör için -r)
tgdisk get /Arşiv/2026/video.mp4 .  indir  (klasör için -r)
tgdisk mv /a.txt /Belgeler/         taşı / yeniden adlandır
tgdisk rm [-r] /eski                çöp kutusuna at
tgdisk trash | restore ID           çöp kutusunu listele / geri al
tgdisk empty-trash [ID...]          çöpü kalıcı boşalt
tgdisk verify [--deep]              bütünlük kontrolü
tgdisk passwd [--recovery]          parolayı değiştir
tgdisk login                        Telegram oturumunu yeniden aç
```

Sürücü açıkken diğer komutlar çalışmaz (aynı dizini iki süreç kullanmasın diye);
önce `tgdisk stop`.

### Telegram olmadan denemek

```powershell
tgdisk --home C:\tgdisk-deneme init --backend local --store C:\tgdisk-deneme\store
```

Bu modda parçalar Telegram yerine yerel klasöre yazılır; geri kalan her şey aynıdır.

## Testler

```powershell
pytest
```

Kasa ve kurtarma anahtarı, blok kurcalama tespiti, parça sınırlarında rastgele okuma,
Türkçe adlar, çöp kutusu, yarım kalan yükleme temizliği, WebDAV (Range, taşıma, çöp kutusu
klasörü), sürücü başlatma ayarları ve Windows anahtar saklama testleri.

## Bilinen sınırlar

- Telegram bu kullanım için tasarlanmadı; kurallar değişebilir, hesap kısıtlanabilir.
  **Ayrı hesap kullanın, önemli verilerin başka bir kopyasını tutun, toplu yüklemeden kaçının.**
- Yükleme hızı bağlantıya bağlı (denemede ~2,5 MB/s). Yarıda kesilen büyük bir dosya
  sonraki açılışta baştan gönderilir.
- Çok sayıda küçük dosya yavaştır (her biri ayrı mesaj).
- Dizin (`index.db`) şimdilik yalnızca kurulu bilgisayarda; başka bilgisayarda aynı diski
  görmek için dizin eşitleme henüz yok.

## Yol haritası

| Aşama | İçerik | Durum |
|---|---|---|
| 1 | Şifreleme, parçalama, SQLite dizin, CLI | ✅ |
| 2 | WebDAV + rclone/WinFsp ile `T:` sürücüsü, parolasız açılış, otomatik başlatma, çöp kutusu klasörü | ✅ |
| 3 | Dizinin şifreli kopyasını kanala eşitleme (birden çok bilgisayar), devam ettirilebilir yükleme | ⏳ |
| 4 | Tek dosyalık kurulum programı, tepsi simgesi, kurulum sihirbazı | ⏳ |
| 5 | Küçük dosya paketleme, dedup, çoklu hesap | ⏳ |
