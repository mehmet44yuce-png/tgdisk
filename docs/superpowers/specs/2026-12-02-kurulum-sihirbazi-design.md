# Tasarım: tek dosyalık kurulum programı ve katılma sihirbazı

Tarih: 2026-12-02 · Durum: taslak (kullanıcı onayı bekliyor)

## Amaç ve neden

TgDisk şu an yalnızca komut satırıyla kuruluyor (Python, `pip`, `tgdisk join`). Kullanıcı aynı
diski ikinci bir bilgisayarda (ör. evde) **komut yazmadan** açmak istiyor. Kurulumu yapan kişi
TgDisk parolasını bilir ve kurulum sırasında girer; aynı parola orada da geçerli olur (kasa
kanaldan gelir, `tgdisk join` ile aynı).

Hedef kullanıcı teknik değildir: her adım ekranda Türkçe, sade, tek kararlık olmalı.

## Hedefler

- Çift tıklanan tek dosya: `TgDisk-Kurulum-<sürüm>.exe`.
- Hedef bilgisayarda Python, rclone ya da komut satırı bilgisi gerekmez.
- WinFsp yoksa kurulum onu kurar (Windows bir kez yönetici izni sorar).
- Kurulum bitince pencereli **katılma sihirbazı** açılır: API bilgileri → Telegram girişi
  (QR ya da telefon+kod) → kanal seçimi → TgDisk parolası (ya da kurtarma anahtarı) → bitti.
- Bitince: parola bu Windows kullanıcısında hatırlanır (DPAPI), `T:` Windows açılışında
  pencere açmadan gelir ve hemen açılır.
- Program Başlat menüsünde görünür, Windows "Uygulamalar" listesinden kaldırılabilir.
- Yeni sürüm: yeni kurulum dosyasını çalıştırmak yeterli; ayarlar ve veri korunur.

## Hedef dışı (bu iş değil)

- "Yeni disk oluştur" (`tgdisk init` karşılığı). Sonra eklenecek; sihirbaz buna yer bırakır.
- Tepsi simgesi, durum penceresi, dosya tarayıcısı.
- Otomatik güncelleme denetimi.
- Kod imzalama sertifikası.
- Windows dışı sistemler, 32 bit Windows.

## Olmaması gerekenler (çalışsa bile başarısızlık sayılır)

- Açılışta ya da arka planda **görünür konsol penceresi** açılması (sürücü `wscript` + gizli
  VBS ile başlar; yeni hiçbir başlatıcı pencere açmamalı).
- API hash, parola, kurtarma anahtarı, telefon, Telegram kodu ya da QR içeriğinin herhangi bir
  günlüğe, dosyaya (config dışı) ya da hata mesajına yazılması. `config.json`'daki API ID/hash
  bugünkü davranıştır, değişmez.
- QR kodunun dış bir servise gönderilerek üretilmesi (QR yerelde çizilir).
- Telegram'da görünen yerlere (cihaz modeli, uygulama sürümü, kanal adı) program adı ya da
  "disk/depolama" sözcüklerinin gitmesi. Mevcut nötr değerler (`PC`, `1.0`) korunur.
- Bu bilgisayardaki mevcut kurulumun (geliştirme ortamı, çalışan `T:`) bozulması.
- Zaten kurulu bir bilgisayarda kasanın/dizinin üzerine yazılması (`join` bugün de reddeder).

## Kısıtlar

- Windows 10/11 x64. Pencereler Edge WebView2 ile çizilir: Windows 11'de hazırdır; yoksa
  kurulum Microsoft'un resmi küçük yükleyicisini indirip çalıştırır.
- İmzasız exe: SmartScreen ilk çalıştırmada "Windows bilgisayarınızı korudu" der; kullanıcı
  "Ek bilgi → Yine de çalıştır" seçer. README ve sihirbazın ilk sayfası bunu anlatır.
- WinFsp çekirdek sürücüsüdür: yönetici izni ister. Kurulumun geri kalanı yönetici gerektirmez
  (kullanıcı başına kurulum).
- Depo herkese açık: derlenmiş dosyalar depoya girmez (`dist/`, `build/` git dışı). Kişisel
  ayrıntı (kullanıcı adı, yerel yollar) koda, belgeye, commit'e yazılmaz.
- Lisans: rclone MIT (exe ile birlikte lisans metni konur). WinFsp GPLv3 + FLOSS istisnası;
  dağıtım belirsizliğinden kaçınmak için **pakete gömülmez**, kurulum sırasında resmi GitHub
  sürümünden sabit sürüm + SHA-256 doğrulamasıyla indirilir (internet zaten Telegram için şart).

## Yaklaşımlar

1. **Windows kurulum programı (Inno Setup) + pencereli sihirbaz (pywebview), program
   PyInstaller ile klasör hâlinde paketlenir.** *Seçilen.* Bildik "İleri/Kur" deneyimi,
   Başlat menüsü ve kaldırma kaydı hazır gelir; WinFsp için yalnız o adımda yönetici izni
   istenir; güncelleme aynı dosyayla olur. Bedeli: derleme makinesinde Inno Setup gerekir,
   paket ~60–90 MB.
2. **Kurulumsuz tek exe (PyInstaller onefile), kendini kopyalar.** Daha az parça, ama kaldırma
   elle, her açılışta geçici klasöre açılma gecikmesi, antivirüs yanlış alarmı daha sık.
3. **tkinter sihirbazı.** Ek bağımlılık yok, ama görünüm kaba, QR gösterimi ve Türkçe
   düzen zahmetli; ileride planlanan masaüstü arayüzüyle (pywebview) ortaklık yok.

Kullanıcı "önerilerinle uygula" dedi: yöntem seçimi Claude'un kararıdır.

## Tasarım

### Kurulan dosyalar

`%LOCALAPPDATA%\Programs\TgDisk\` (kullanıcı başına, yönetici gerektirmez):

| Dosya | Görev |
|---|---|
| `TgDisk-Sihirbaz.exe` | pencereli program (pywebview): bu işte yalnız katılma sihirbazı |
| `tgdisk.exe` | komut satırı programı; Windows açılışında `mount --background` bununla çalışır |

(NTFS büyük/küçük harf ayırmaz: `TgDisk.exe` ile `tgdisk.exe` aynı klasörde duramaz; pencereli
programın adı bu yüzden farklı. *Claude'un kararı.*)
| `rclone.exe` + `rclone-LICENSE.txt` | sürücü köprüsü |
| `_internal\` | PyInstaller'ın paylaşılan Python çalışma dosyaları (iki exe ortak kullanır) |

Veri klasörü değişmez: `%LOCALAPPDATA%\TgDisk` (`vault.json`, `index.db`, `config.json` …).
Başlat menüsü: "TgDisk Kurulum Sihirbazı" (`TgDisk-Sihirbaz.exe`). Kaldırma kaydı: Uygulamalar listesinde
"TgDisk".

### Kurulum programının akışı (Inno Setup)

1. Türkçe arayüz. Hoş geldiniz sayfası: ne kurulacağı + "ayrı Telegram hesabı kullanın,
   önemli dosyaların başka bir kopyasını tutun" uyarısı.
2. Önceki sürüm çalışıyorsa (`tgdisk.exe status` "açık"): kullanıcıya "T: kapatılacak, bekleyen
   yüklemeler bitince devam edilecek" denir, `tgdisk.exe stop` çalıştırılır ve beklenir
   (pencere açmadan; ilerleme Inno sayfasında).
3. Dosyalar kopyalanır.
4. WinFsp kurulu değilse (kayıt: `HKLM\SOFTWARE\WOW6432Node\WinFsp`, `InstallDir`): sabit
   sürümlü MSI indirilir, SHA-256 doğrulanır, yönetici izniyle sessiz kurulur
   (`msiexec /i … /qb`). İzin reddedilirse kurulum yine biter; sihirbaz WinFsp'in eksik
   olduğunu söyler ve yeniden deneme düğmesi sunar.
5. WebView2 yoksa Microsoft'un resmi Evergreen yükleyicisi indirilip çalıştırılır.
6. Bitiş: kasa yoksa sihirbaz açılır. Kasa varsa (güncelleme): `T:` yalnızca adım 2'de
   açıktıysa yeniden başlatılır. Otomatik başlatma kaydı (`HKCU\…\Run\TgDisk`) yalnızca zaten
   bu kurulumun `tgdisk.exe`'sini gösteriyorsa yenilenir; başka bir programı gösteriyorsa
   (ör. geliştirme ortamındaki `python.exe -m tgdisk`) dokunulmaz ve bitiş sayfası bunu söyler.
   *Claude'un kararı:* kurulum programı, kullanıcının bilmediği bir anda çalışan `T:`'nin hangi
   kodla açıldığını değiştirmesin.

### Sihirbaz sayfaları (pywebview; HTML/CSS/JS paketin içinde, Python tarafı `js_api`)

Her sayfa tek iş yapar; "Geri" ve "İleri" düğmeleri; hata mesajları Türkçe ve sade.

1. **Başlangıç.** Bu bilgisayarda kasa varsa: "TgDisk bu bilgisayarda zaten kurulu" + "T:'yi
   başlat" düğmesi (katılma yapılmaz). WinFsp yoksa: uyarı + "WinFsp'i kur" düğmesi.
2. **Kurulum kodu.** Tek bir yapıştırma kutusu: asıl bilgisayarda `tgdisk kurulum-kodu` ile
   alınan kod (aşağıya bakın). Kod çözülemezse ya da sağlama tutmazsa "kod eksik ya da hatalı
   kopyalanmış" denir. "Kodum yok" bağlantısı iki ayrı kutu açar: API ID (yalnız rakam) ve
   API hash (32 onaltılık karakter), my.telegram.org bağlantısıyla. *Kullanıcının kararı:*
   kurulum kodu (my.telegram.org'a girmeden taşıma).
3. **Telegram girişi.** Varsayılan: QR (yerelde çizilir, ~30 sn'de bir yenilenir, toplam 2 dk);
   "Telefon numarasıyla gir" bağlantısı: telefon (`normalize_phone` kuralları), gelen kod,
   gerekirse iki adımlı doğrulama parolası. Mevcut `TelegramBackend.login_qr` /
   `login_interactive` kullanılır.
4. **Kanal seçimi.** `owned_channels()` listesi; tek kanal varsa seçili gelir. Hiç yoksa
   "Bu hesapta TgDisk kanalı yok — asıl bilgisayardaki hesapla girdiğinizden emin olun".
5. **Parola.** TgDisk parolası; "Parolamı unuttum" → kurtarma anahtarı alanı. Yanlışsa sade
   mesaj, yeniden deneme. Kanalda kasa/anlık görüntü yoksa: "Önce asıl bilgisayarda TgDisk'in
   yeni sürümünü bir kez açın".
6. **Kurulum.** İlerleme: kasa indiriliyor → dizin kuruluyor → kaydediliyor. Parola bu
   Windows kullanıcısında her zaman hatırlanır (DPAPI): `T:` pencere açmadan ancak böyle
   başlayabilir; sayfa bunu bir cümleyle söyler. Tek seçenek (varsayılan açık): "T: Windows
   açılışında gelsin". *Claude'un kararı:* hatırlamayı kapatmak `T:`'yi bu kullanıcı için
   kullanılamaz yapardı (arka plan başlatıcısı hatırlanan anahtar yoksa çıkar).
7. **Bitti.** `T:` başlatılır; hazır olunca "T: hazır" + "Gezgin'de aç" düğmesi.

Uzun işler (Telegram, indirme) arka planda bir asyncio döngüsünde koşar; arayüz donmaz.
Mevcut `login_qr` / `login_interactive` eşzamanlı geri çağırma alır: sihirbaz bunları arayüzden
gelen cevabı bekleyen köprülerle besler (builder'a kalır).
Sihirbaz kapatılırsa yarım katılma bugünkü `join_from_backend` temizliğiyle geri alınır.

### Kurulum kodu

- Yeni komut `tgdisk kurulum-kodu` (asıl bilgisayarda; `T:` açıkken de çalışır, dizini açmaz,
  yalnız `config.json` okur). Ekrana tek satır yazar: `TGD1-` + base64url(JSON: `api_id`,
  `api_hash`, `channel_id`) + kısa sağlama (SHA-256'nın ilk 4 baytı, kopyalama hatasını
  yakalamak için). Kod hiçbir dosyaya ya da günlüğe yazılmaz.
- Kodun içindeki `channel_id` sihirbazda kanal listesinde o kanalı önceden seçili getirir;
  kanal yine bu hesabın kanalları arasından doğrulanır (erişim anahtarı hesaptan alınır).
- Komut çıktısının altında uyarı: "Bu kod API bilgilerinizi içerir. Hesabınıza ve dosyalarınıza
  erişim vermez, ama yalnız kendinize gönderin ve kurulumdan sonra silin."
- Kod şifreli değildir (taşınabilirlik için); gizliliği kullanıcının taşıma yoluna bağlıdır.
  API hash tek başına hesaba giriş sağlamaz (telefon kodu ya da QR yine gerekir).

### Kod değişiklikleri

- **Katılma mantığı paylaşılır.** `cli.cmd_join` içindeki adımlar (API → giriş → kanal →
  `join_from_backend` → `save_session` → hatırla → otomatik başlat) çağrılabilir fonksiyonlara
  ayrılır; CLI ve sihirbaz aynı kodu kullanır. Davranış değişmez (mevcut testler korunur).
- **Paketlenmiş çalışma desteği** (`sys.frozen`):
  - `autostart_vbs`: paketliyken komut `"<klasör>\tgdisk.exe" mount --background` olur
    (bugün `python.exe -m tgdisk`). Pencere kuralı aynı: `sh.Run(..., 0, True)`.
  - `find_rclone`: önce exe'nin yanındaki `rclone.exe`.
  - `cmd_autostart --now`: paketliyken aynı VBS'yi gizli başlatır (bugünkü yol).
- **Yeni paket** `tgdisk/gui/`: `wizard.py` (sayfa durumu + Python API), `assets/` (html, css,
  js, simge), `__main__` → `TgDisk-Sihirbaz.exe` girişi.
- **Derleme** `packaging/`:
  - `tgdisk.spec` — PyInstaller, iki exe tek klasör (`TgDisk-Sihirbaz.exe` pencereli, `tgdisk.exe`
    konsol).
  - `tgdisk.iss` — Inno Setup betiği (Türkçe, kullanıcı başına, WinFsp/WebView2 adımları).
  - `build.py` — rclone'u sabit sürüm + SHA-256 ile indirir, PyInstaller'ı ve Inno Setup
    derleyicisini çalıştırır; çıktı `dist/TgDisk-Kurulum-<sürüm>.exe`.
- **Bağımlılıklar:** `pywebview`, `qrcode` (çalışma); `pyinstaller` (geliştirme, `[build]`
  ekstrası). Derleme makinesinde Inno Setup 6.
- **Günlük:** sihirbaz `<veri klasörü>\kurulum.log`'a yalnız adım adlarını ve gizli olmayan
  hata türlerini yazar.

### Güncelleme ve kaldırma

- Güncelleme: aynı akış; adım 2 sürücüyü durdurur, dosyalar değişir, bitişte `T:` yeniden
  başlar. Veri klasörüne dokunulmaz.
- Kaldırma: program dosyaları silinir, otomatik başlatma kaydı (`HKCU\…\Run\TgDisk`) ve VBS
  kaldırılır, önce `tgdisk.exe stop`. **Veri klasörü silinmez** (kasa ve dizin kalır; kaldırma
  sonunda bunu söyleyen bir not). WinFsp başka programlar da kullanabileceği için kaldırılmaz.

### Doğrulama

- Birim testleri (yerel arka uçla): katılma fonksiyonları (doğru parola, kurtarma anahtarı,
  yanlış parola, kurulu bilgisayar, anlık görüntü yok), sihirbaz durum makinesi (sayfa
  geçişleri, hata mesajları, gizli değerlerin günlüğe düşmemesi), paketliyken VBS komutu ve
  rclone yolu.
- Derleme denemesi: `build.py` bu bilgisayarda kurulum dosyasını üretir.
- Bu bilgisayarda deneme: sihirbaz ayrı bir veri klasörüyle (yalnız geliştirme bayrağı
  `--home`) çalıştırılır, otomatik başlatmaya dokunmaz; gerçek Telegram'la katılma ve dosya
  gidip gelmesi denenir.
- Son deneme: kullanıcı kurulum dosyasını ikinci bilgisayarda çalıştırır.

## Builder'a kalanlar

- Sayfa görünümü (renk, yazı tipi, boşluklar), sade ve okunaklı olsun; basit bir simge.
- Inno sayfalarındaki metinlerin tam ifadesi.
- Sabit sürümler (rclone, WinFsp, WebView2 yükleyicisi) ve SHA-256 değerleri derleme anında
  resmi kaynaklardan alınıp `build.py`'ye yazılır.
