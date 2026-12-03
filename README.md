# TgDisk

Telegram'ı uçtan uca şifreli bir depolama alanı olarak kullanan ve Windows'ta
`T:` sürücüsü olarak görünen sanal disk. Kendi Telegram API anahtarınızla çalışır;
dosyalarınız bilgisayarınızda şifrelenir, Telegram'a yalnızca anlamsız veri gider.

> **Durum:** Komut satırı ve `T:` sürücüsü çalışıyor; gerçek Telegram'da 1 GiB'tan büyük
> dosyalarla denendi. Aynı disk birden çok bilgisayarda kullanılabilir; ikinci bilgisayar
> tek dosyalık kurulum programı ve kurulum sihirbazıyla eklenir.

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
- **Birden çok bilgisayar:** Her bilgisayar yaptığı değişiklikleri (klasör, dosya, taşıma,
  silme) şifreli küçük kayıtlar olarak kanala yazar, diğerlerininkini okuyup uygular.
  Bilgisayarlar aynı anda açık olabilir; değişiklikler yaklaşık bir dakikada karşıya geçer.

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
pip install -e .[dev,gui]       # gui: saat yanındaki simge ve pencereler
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
| `index.db` | Klasör ağacı ve parça eşlemesi (kanalda şifreli kopyası da tutulur) |
| `config.json` | API ID, kanal kimliği, sürücü ayarları |
| `cache\` | rclone ön belleği (varsayılan en fazla 20 GB) |

## Saatin yanındaki simge ve güncellemeler

`T:` arka planda açıldığında saatin yanında TgDisk simgesi gelir (Windows 11 yeni simgeleri
önce **^** okunun altına koyar; sürekli görünsün isterseniz oradan görev çubuğuna sürükleyin).
Menüsünde sürücünün durumu, `T:` sürücüsünü açma, **Güncellemeler** (sürüm sürüm neler
değişti), **Ayarlar** (kurulum sihirbazı) ve **Sürücüyü kapat** vardır. Sürücü açılamazsa
(ör. parola hatırlanmamışsa) simge yine gelir ve nedenini söyler; çift tıklamak sihirbazı açar.
Başlat menüsündeki **TgDisk** kısayolu kapalı sürücüyü yeniden başlatır.

Kurulum programıyla kurulan TgDisk yeni sürümü kendisi bulur: açılışta **Şimdi güncelle /
Sonra** diye sorar; çalışırken çıkan sürüm için simgede "Güncelleme var" satırı belirir.
İndirilen kurulum dosyası, sürümle yayınlanan SHA-256 özetiyle doğrulanır; tutmazsa
çalıştırılmaz. Kurulum dosyası kod imzalı değildir: güncellemenin güveni GitHub sürüm
sayfasına ve bu özete dayanır. Pencerelerin ve sayfaların sağ üstündeki `S-0001`, `P-0001`
gibi kodlar tıklayınca kopyalanır; bir sorunu bildirirken nerede olduğunuzu söylemeye yarar.

### Toplu yükleme sınırı

Kısa sürede çok fazla yükleme Telegram hesabının kısıtlanmasına yol açabilir. Bu yüzden son
24 saatte yüklenen miktar izlenir (varsayılan sınır **20 GB / 2.000 dosya**; `config.json` →
`gunluk_sinir_gb`, `gunluk_sinir_dosya`). Bekleyenlerle birlikte sınır aşılınca bir pencere
durumu, tahmini süreyi ve ön bellek diskinde kalan yeri gösterir:

- **Güvenli hızda yükle** (varsayılan; cevap verilmezse de bu geçerlidir): sınıra ulaşınca
  yeni dosyalar bilgisayarda bekler, ertesi gün kendiliğinden gönderilir. Hiçbir dosya kaybolmaz.
- **Riski alıyorum, hepsini yükle**: sınır bu toplu iş için kalkar (kuyruk boşalınca ya da
  24 saat sonra yeniden devreye girer).

Sürücü kapatılırken yalnız o an gönderilen dosya beklenir; kuyruktakiler ön bellekte kalır ve
sürücü yeniden açılınca (yine sınıra uyarak) gönderilir. `tgdisk put` sınırı aşacaksa önce
sorar (`--evet` ile sormaz); komut satırı yüklemesi yavaşlatılmaz ama günlük toplama sayılır.

## Başka bir bilgisayardan kullanma

Aynı dosyaları ikinci bir bilgisayarda (ör. evde) görmek için:

1. Asıl bilgisayarda bu sürüm bir kez açılmış olmalı (`T:` açılışta ya da `tgdisk info`).
   İlk açılışta dizinin şifreli kopyası ve kasa kanala konur; dosyalar yeniden yüklenmez.
2. Asıl bilgisayarda bir komut penceresinde `tgdisk kurulum-kodu` yazın. Çıkan `TGD1-...`
   kodunu kendinize gönderin (kod API bilgilerinizi taşır; hesabınıza ya da dosyalarınıza
   erişim vermez, yine de yalnız kendinize gönderin).
3. İkinci bilgisayarda `TgDisk-Kurulum-<sürüm>.exe` dosyasını çalıştırın. Windows
   "bilinmeyen yayımcı" uyarısı verirse **Ek bilgi → Yine de çalıştır**. Kurulum yönetici izni
   istemez; WinFsp yoksa indirip kurar (bunun için Windows bir kez izin ister).
4. Kurulumun sonunda açılan **TgDisk Kurulum Sihirbazı** sırayla şunları ister: kurulum
   kodu, Telegram girişi (telefonla QR okutma ya da numara + kod), kanal seçimi ve
   **asıl bilgisayardaki TgDisk parolası** (unuttuysanız kurtarma anahtarı). Parola bu
   bilgisayarda Windows hesabınıza bağlı olarak saklanır; `T:` Windows açılışında gelir.

Komut satırını tercih ederseniz sihirbaz yerine yukarıdaki kurulum adımlarından sonra
`tgdisk join` aynı işi soru-cevapla yapar (`--recovery`: kurtarma anahtarıyla).

Kurulum dosyasını kendiniz üretmek için (Windows, Python 3.12, Inno Setup 6):

```powershell
pip install -e .[gui,build]
python packaging/build.py      # dist\TgDisk-Kurulum-<sürüm>.exe (+ .sha256, guncellemeler.json)
python packaging/publish.py --dry-run   # yayın öncesi denetim; --dry-run olmadan GitHub'a yükler
```

Aynı dosyayı iki bilgisayarda aynı anda kaydederseniz kanala **en son ulaşan** geçerli olur;
diğeri Çöp Kutusu'na gider. Bir parolayı bir bilgisayarda değiştirmek (`tgdisk passwd`)
diğerlerinde de geçerli olur.

## Komutlar

```text
tgdisk mount                        T: sürücüsünü bu pencerede aç (Ctrl+C ile kapanır)
tgdisk autostart on|off [--now]     Windows açılışında gizli başlat / kapat
tgdisk status                       sürücü açık mı, bekleyen yükleme var mı
tgdisk start                        sürücüyü pencere açmadan arka planda başlat
tgdisk stop                         o an yüklenen dosya bitince sürücüyü kapat
tgdisk remember | forget            bu bilgisayarda parolayı hatırla / unut
tgdisk kurulum-kodu                 diğer bilgisayarın kurulum sihirbazı için kod
tgdisk join [--recovery]            başka bilgisayardaki TgDisk'e katıl

tgdisk info                         kullanım özeti
tgdisk ls [yol] [-l]                listele
tgdisk mkdir [-p] /Arşiv/2026       klasör oluştur
tgdisk put video.mp4 /Arşiv/2026/   yükle  (klasör için -r; günlük sınır sorusunu --evet geçer)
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
- Kurulum dosyası kod imzalı değildir: Windows ilk çalıştırmada "bilinmeyen yayımcı" uyarısı
  verebilir. Otomatik güncelleme yalnız bu deponun GitHub sürümlerinden ve özeti tutan
  dosyayla yapılır.
- Bilgisayarlar arası eşitleme anlık değildir: bir değişiklik diğerinde yaklaşık bir dakikada görünür.
- Aynı adlı dosya iki bilgisayarda aynı anda kaydedilirse kanala son ulaşan geçerli olur,
  diğeri Çöp Kutusu'na gider (kaybolmaz).
- Çöpten kalıcı silinen dosyaların parçaları Telegram'dan 7 gün sonra silinir (diğer bilgisayar
  o arada açık bir dosyayı okuyabilsin diye).

## Yol haritası

| Aşama | İçerik | Durum |
|---|---|---|
| 1 | Şifreleme, parçalama, SQLite dizin, CLI | ✅ |
| 2 | WebDAV + rclone/WinFsp ile `T:` sürücüsü, parolasız açılış, otomatik başlatma, çöp kutusu klasörü | ✅ |
| 3 | Dizin eşitleme (birden çok bilgisayar, `tgdisk join`) ✅ · devam ettirilebilir yükleme ⏳ | ⏳ |
| 4 | Tek dosyalık kurulum programı ✅ · katılma sihirbazı ✅ · tepsi simgesi ✅ · otomatik güncelleme ✅ | ✅ |
| 5 | Küçük dosya paketleme, dedup, çoklu hesap | ⏳ |
