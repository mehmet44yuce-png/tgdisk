# Birden çok bilgisayarda aynı T: sürücüsü (dizin eşitleme)

Tarih: 2026-12-02 · Durum: taslak, onay bekliyor

## Amaç ve neden

Kullanıcı aynı Telegram hesabıyla birden çok Windows bilgisayarında (iş + ev) TgDisk
kullanmak ve **ikisinde de aynı `T:` içeriğini** görmek istiyor. `T:` her bilgisayarda
"hep açık" (Windows açılışında gizli başlıyor), kullanıcı teknik değil: hiçbir bilgisayarda
bir şeyi elle kapatıp açmak zorunda kalmamalı.

Bugün dizin (`index.db`: klasör ağacı, dosya → parça mesajı eşlemesi) yalnızca kurulu
bilgisayarda. Parçalar Telegram kanalında, ama hangi parçanın hangi dosya olduğunu yalnızca
o dizin biliyor; ana anahtar da (`vault.json`) yalnızca o bilgisayarda.

Başarı: bir bilgisayarda `T:`'ye eklenen / silinen / taşınan / geri alınan bir şey, diğer
bilgisayarda **yaklaşık bir dakika içinde** aynı görünür; ikisi aynı anda açıktır; çakışmada
veri kaybolmaz.

## Hedefler

1. İki (ya da daha çok) bilgisayar aynı anda açık; değişiklikler ~1 dk içinde yakınsar.
2. Aynı adda eşzamanlı değişiklikte kayıp yok: kaybeden sürüm Çöp Kutusu'na gider.
3. Yeni bilgisayara katılma: Telegram girişi + kanal seçimi + **mevcut TgDisk parolası**.
   Aynı parola orada da geçerli (kullanıcı kararı).
4. Mevcut kurulum (bu bilgisayar, 1,1 GB veri) yeniden yükleme olmadan eşitlemeye geçer.

## Hedef olmayanlar

- Saniyeler içinde anlık eşitleme.
- Aynı dosyanın iki bilgisayarda birlikte düzenlenmesi / içerik birleştirme.
- Farklı Telegram hesapları arasında paylaşım.

## Asla olmaması gerekenler (anti-hedefler)

- Telegram'a düz metin dosya adı, klasör yapısı ya da anahtar gitmesi. Eşitleme kayıtları da
  ana anahtarla şifrelenir; belge adları rastgele kalır, "disk/depolama/tgdisk" geçmez.
- Bir bilgisayarın, diğerinin hâlâ kullandığı parça mesajlarını Telegram'dan silmesi
  (kalıcı silme yalnızca çöpten ve açık bir "kalıcı sil" işlemiyle).
- Kullanıcının bir bilgisayarda `T:`'yi kapatmak zorunda kalması.
- Eşitleme hatası yüzünden `T:`'nin açılmaması: eşitleme koparsa sürücü yerel dizinle çalışmaya
  devam eder, eşitleme arkada yeniden dener.

## Kısıtlar

- Tek depolama yeri Telegram kanalı (sunucu yok). Telegram hız sınırları; agresif istek yok.
- Ana anahtar rastgele üretilmiş; paroladan türetilemez. `vault.json` ana anahtarı parolayla
  (Argon2id) ve kurtarma anahtarıyla sarılmış halde tutuyor.
- Dosyalar değişmez (immutable): üzerine yazma = yeni düğüm (yeni `uid`) + eskisi çöpe.
- Düğümlerin zaten küresel kimliği var: `nodes.uid` (UUID). Yerel tamsayı `id` bilgisayara özel.
- Her bilgisayarın kendi Telegram oturumu olur (aynı hesap, ayrı giriş).
- Her bilgisayarda tek örnek kilidi sürer (sürücü açıkken CLI komutları çalışmaz).

## Düşünülen yaklaşımlar

| Yaklaşım | Artı | Eksi | Karar |
|---|---|---|---|
| **A. Değişiklik günlüğü (journal) kanalda** — her bilgisayar yaptığı dizin değişikliklerini şifreli küçük kayıtlar olarak kanala yazar, diğerleri okuyup uygular | İkisi aynı anda açık; küçük veri; Telegram mesaj sırası doğal toplam sıra verir | Çakışma kuralları ve ilk eşitleme (anlık görüntü) gerekir | **Seçildi** (kullanıcı: "ikisinde de aynı olsun", aynı anda açık) |
| B. Tek yazar kilidi — dizin kanala yüklenir, aynı anda tek bilgisayar açık | Basit | `T:` hep açık olduğu için diğer bilgisayar hiç açılamaz | Reddedildi |
| C. Her değişiklikte tüm dizini yükle, son yazan kazanır | Basit | İki bilgisayar aynı anda değiştirirse birinin değişiklikleri sessizce kaybolur | Reddedildi |

## Tasarım (kullanıcının karar verdiği kısımlar)

### 1. Anahtarın ikinci bilgisayara ulaşması — kullanıcı kararı

Kurulumu yapan kişi TgDisk parolasını bildiği için kurulumda parolayı girer ve **aynı parola
orada da geçerli** olur. Bunun için `vault.json` (zaten parola + kurtarma anahtarıyla sarılı)
kanala bir belge olarak yüklenir ve sabitlenir (pin). Yeni bilgisayar onu indirir, parolayla
açar. Parola değişirse (`tgdisk passwd`) güncel `vault.json` yeniden yüklenip sabitlenir;
ana anahtar değişmediği için diğer bilgisayarlar etkilenmez. Kurtarma anahtarıyla katılmak da
mümkün olmalı (parola unutulduysa).

Bedel (kullanıcıya söylendi): hem Telegram hesabına giren hem de parolayı bilen biri dosyaları
açabilir.

### 2. Eşitleme davranışı — kullanıcı kararı

İki bilgisayar aynı anda açık; değişiklikler yaklaşık bir dakikada karşıya geçer; aynı adda
çakışmada son kaydedilen geçerli olur, diğeri Çöp Kutusu'na gider.

## Teknik tasarım (benim önerim, yapıcı değiştirebilir)

### Cihaz kimliği
Her kurulum rastgele bir `device_id` (UUID) üretir, `config.json`'da saklar.

### Günlük kaydı (op)
Her yerel dizin değişikliği, değişikliği yapan SQLite işleminin **içinde** `sync_outbox`
tablosuna bir op olarak yazılır. Düğümler `uid` ile anılır. Op türleri:

| op | alanlar |
|---|---|
| `mkdir` | uid, parent_uid, name, ts |
| `file` | uid, parent_uid, name, size, mtime, ctime, sha256, file_key (sarılı), bpp, parts[(idx, msg_id, plain, cipher)], ts |
| `move` | uid, parent_uid, name, ts |
| `trash` | uid, ts (çöpe atma damgası) |
| `restore` | uid, parent_uid, name, ts |
| `purge` | uid listesi, ts (kalıcı silme; parçaları purge eden bilgisayar Telegram'dan siler) |

Her op `device_id` taşır. `ts` = op'u üreten bilgisayarın saati (çakışma sıralamasında
yalnızca eşitlik bozucu ile birlikte kullanılır; bkz. çakışma kuralları).

### Gönderme
Arka planda bir görev, `sync_outbox`'taki gönderilmemiş op'ları birkaç saniyelik bekleme
(debounce) ile toplar, JSON → ana anahtarla `seal` (ayrı AAD, ör. `tgdisk/journal`) → rastgele
adlı belge olarak kanala yükler. Yüklenince op'lar gönderildi olarak işaretlenir. Yükleme
başarısızsa op'lar outbox'ta kalır, tekrar denenir. Parçalar her zaman `file` op'undan **önce**
yüklenmiş olur (mevcut akışta zaten öyle).

### Alma
Arka planda ~30 sn'de bir kanalın `son_uygulanan_mesaj_id`'den sonraki mesajları listelenir.
Belge türü dosya adından anlaşılır (parçalar ve günlük/anlık görüntü belgeleri farklı uzantı ya
da farklı ad kalıbı; adlar yine anlamsız). Günlük belgeleri indirilir, çözülür, **başka
cihazların** op'ları sırayla uygulanır (kendi op'ları zaten uygulanmıştır). Çözülemeyen belge
atlanır ve günlüğe yazılır.

### Uygulama ve çakışma kuralları
Kurallar, iki bilgisayarın op'ları farklı sırayla görse bile **aynı sonuca** varacak şekilde
yalnızca düğüm özniteliklerine bağlı olmalı:

- Her düğüm, adını/yerini belirleyen son op'un `(rev_ts, rev_device)` çiftini saklar.
- `mkdir` / `file`: bilinmeyen `uid` eklenir. Üst klasör (`parent_uid`) henüz yoksa op
  bekletilir (`sync_pending`), üst gelince uygulanır.
- `move` / `restore`: yalnızca gelen `(ts, device)` düğümdeki `(rev_ts, rev_device)`'den
  büyükse uygulanır (son yazan kazanır).
- **Ad çakışması** (aynı klasörde aynı adlı iki canlı düğüm): `(rev_ts, rev_device, uid)` büyük
  olan adı tutar. Kaybeden **dosya** ise çöpe gider; kaybeden **klasör** ise
  "ad (çakışma xxxx)" diye yeniden adlandırılır (içerik kaybolmaz).
- `trash`: düğüm canlıysa çöpe atılır (alt ağacıyla).
- `purge`: düğüm(ler) yerel dizinden silinir; parçalar zaten Telegram'dan silinmiştir.
- Üzerine yazma iki op üretir: yeni düğüm için `file`, eski sürüm için `trash`.

### Anlık görüntü (snapshot)
- Eşitlemeye geçen ilk (mevcut) bilgisayar, mevcut dizinin tamamını (canlı + çöpteki düğümler
  ve parça eşlemeleri) şifreli tek belge olarak yükler; içinde "bu görüntü şu mesaj id'sine kadar
  olan günlüğü kapsar" bilgisi olur.
- Günlük büyüdükçe (ör. her ~1000 op) bir bilgisayar yeni anlık görüntü yükler.
- Yeni bilgisayar: en yeni anlık görüntüyü yükler, sonrasındaki günlüğü uygular.

### Yeni bilgisayara katılma (`tgdisk join`)
1. API ID / hash sorulur (aynı uygulama bilgileri kullanılabilir).
2. Telegram girişi (telefon + kod, yeni oturum).
3. Kullanıcının sahibi olduğu kanallar listelenir, kullanıcı seçer (adıyla).
4. Sabitlenmiş `vault.json` indirilir, **parola** (ya da kurtarma anahtarı) sorulur.
5. Anlık görüntü + sonraki günlük indirilip dizin kurulur.
6. "Bu bilgisayarda parola hatırlansın mı?" (`remember`) ve otomatik başlatma (`autostart on`).

Kurulum programı (sonraki iş) bu adımları bir sihirbaza saracak.

### Mevcut bilgisayarın geçişi
Yeni sürümle ilk açılışta (dizin meta'sında eşitleme bayrağı yoksa): `vault.json` kanala
yüklenip sabitlenir, ilk anlık görüntü yüklenir, bayrak yazılır. Yeniden yükleme yok.

### rclone ön belleği
Başka bilgisayardan gelen değişiklik `T:`'de `--dir-cache-time` (10 sn) sonra görünür.
Aynı boyutta yeni sürüm gelirse rclone'un eski önbelleği sunmaması için WebDAV
`getlastmodified` sürüme özgü olmalı (yeni düğüm = yeni zaman); yapıcı rclone'un
parmak izinde bunun yettiğini doğrulamalı.

### Durum ve hata
- `tgdisk status`: son eşitleme zamanı, gönderilmeyi bekleyen değişiklik sayısı.
- Eşitleme hatası sürücüyü durdurmaz; `mount.log`'a yazılır, sonraki turda yeniden denenir.

## Yapıcı kontrolünden sonra verilen kararlar (benim kararlarım)

Bağımsız bir okuma sekiz soru çıkardı; hepsi aşağıdaki gibi karara bağlandı. Bunlar yukarıdaki
teknik tasarımın önüne geçer.

1. **Sıra = kanal sırası, saat değil.** Çakışmalarda "son yazan" bilgisayar saatine göre değil,
   op'un kanaldaki konumuna göre belirlenir: `rev = (günlük belgesinin msg_id'si, belgedeki sıra)`.
   Kendi op'u henüz gönderilmemiş düğümün rev'i "beklemede" (sonsuz) sayılır; gönderilince gerçek
   konumu yazılır. Böylece saat kayması sonucu etkilemez ve tüm bilgisayarlar aynı toplam sırayı
   görür. (`ts` alanı yalnızca bilgi amaçlı kalır.) Kullanıcının "son kaydedilen geçerli" kuralı
   pratikte "son eşitlenen geçerli" olur.
2. **`trash` ve `restore` da rev'li** (son yazan kazanır): sonra gelen geri alma, önceki çöpe
   atmayı yener; sonra gelen çöpe atma, önceki geri almayı yener.
3. **Kalıcı silme kesindir ama Telegram'dan silme gecikmeli.** `purge` op'u düğümü her bilgisayarda
   kaldırır; aynı düğüm için gelen `restore`/`move` (bilinmeyen uid) yok sayılır. Parça mesajları
   Telegram'dan **7 gün sonra** silinir (`orphan_msgs`'a "şu tarihten sonra sil" ile girer), böylece
   kalıcı silmeyi henüz görmemiş bir bilgisayar o arada parçaları okumaya devam edebilir.
   Cihaz listesi / onay mekanizması yok; bilgisayar sayısına üst sınır yok.
4. **Ortak kök kimliği.** Kök klasörün `uid`'i sabit, iyi bilinen bir değer olur (ör. `root`).
   Geçişte mevcut kurulumun kökü bu değere yeniden yazılır; anlık görüntü de onu taşır.
5. **Çöpe atılmış / silinmiş üst klasör.** Çöpteki bir klasörün altına gelen düğüm onunla birlikte
   çöpte sayılır (klasör geri alınınca birlikte döner). Kalıcı silinmiş ya da hiç gelmemiş bir
   üst klasöre bağlı düğüm (bekleme 24 saati aşarsa) kökteki **"Kurtarılanlar"** klasörüne alınır;
   hiçbir şey sessizce kaybolmaz. Ad çakışması çözümü canlı ad eşsizlik indeksini hiç ihlal
   etmeyecek şekilde tek işlemde yapılır (önce kaybeden taşınır/çöpe atılır, sonra kazanan yerleşir).
6. **Anlık görüntü kesim noktası.** Görüntü yalnızca outbox ve `sync_pending` boşken alınır; içinde
   `X` = etkisi görüntüye yansımış en yüksek kanal msg_id'si yazar. Katılan bilgisayar görüntüyü
   yükler, sonra `msg_id > X` olan tüm günlükleri uygular. Op'lar uid + rev denetimiyle
   **tekrar uygulanabilir** (idempotent) olduğu için arada kalan kayıtların iki kez uygulanması
   zararsızdır. Herhangi bir bilgisayar görüntü alabilir; en yenisi kullanılır. En yeni görüntüden
   30 gün daha eski günlük/görüntü belgeleri kanaldan silinebilir.
7. **Yerel kalanlar.** Bitmemiş yüklemeler (`state='uploading'`) outbox'a ve görüntüye girmez.
   `flush_orphans` yalnızca hiç yayımlanmamış (yarım kalmış) yüklemelerin parçalarını hemen,
   `purge` edilenleri 7 gün sonra siler.
8. **Kasa (`vault.json`) çakışması.** Son sabitlenen geçerlidir; `passwd` her çalıştığında güncel
   kasayı yeniden yükleyip sabitler. `init` her zaman yeni kanal açar; var olan kanala yalnızca
   `join` ile katılınır.

## Test yaklaşımı
- `LocalBackend`'e mesaj listeleme / küçük belge / sabitleme eklenir; **aynı yerel deponun
  üzerinde iki ayrı dizin (iki "bilgisayar")** çalıştırılarak yakınsama sınanır.
- Senaryolar: iki tarafta farklı dosyalar; aynı adda eşzamanlı dosya (ikisi de aynı kazananı
  seçmeli, kaybeden çöpte); farklı sırayla gelen op'lar; üst klasörü sonra gelen dosya;
  silme ↔ taşıma yarışı; kalıcı silme; anlık görüntüden katılma; parola ve kurtarma anahtarıyla
  katılma; gönderme hatasında op'ların kaybolmaması.
- Gerçek Telegram'da: bu bilgisayar + ikinci bir `--home` ile aynı kanala katılıp `T:`
  dışından (CLI) yakınsama denemesi.

## Yapıcıya bırakılanlar
- Tablo şemaları, toplama/yoklama aralıklarının tam değerleri, anlık görüntü eşiği.
- Belge türünü ad kalıbından ayırma biçimi (adlar anlamsız kalmak şartıyla).
- Telethon'da kanal geçmişi / sabitleme çağrıları.
- `rev_ts` için saat kayması önlemi (gerekirse Telegram mesaj tarihini kullanmak).

## Sonra gelecek ayrı iş
Kurulum programı (Python kurulu olmadan çalışan tek dosya, WinFsp/rclone kurulumu, katılma
sihirbazı). Bu tasarım onaylanıp eşitleme bittikten sonra ayrıca tasarlanacak.
