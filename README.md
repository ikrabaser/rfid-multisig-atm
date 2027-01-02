<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/vaultix-logo-koyu.png">
    <img src="docs/vaultix-logo-acik.png" alt="VAULTIX Operasyon Sistemi" width="560">
  </picture>
</p>

<p align="center">
  <b>Secure Banking Operations</b> &nbsp;·&nbsp; ATM &nbsp;·&nbsp; Vault &nbsp;·&nbsp; Authorization &nbsp;·&nbsp; Audit
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="Django" src="https://img.shields.io/badge/Django_5-092E20?style=flat-square&logo=django&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL_16-4169E1?style=flat-square&logo=postgresql&logoColor=white">
  <img alt="Arduino" src="https://img.shields.io/badge/Arduino-00878F?style=flat-square&logo=arduino&logoColor=white">
  <img alt="Procrastinate" src="https://img.shields.io/badge/Procrastinate-6B4FBB?style=flat-square">
  <img alt="Centrifugo" src="https://img.shields.io/badge/Centrifugo-1F2937?style=flat-square">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white">
</p>

<p align="center">
  <a href="#özellikler">Özellikler</a> ·
  <a href="#ekran-görüntüleri">Ekran görüntüleri</a> ·
  <a href="#kurulum-windows">Kurulum</a> ·
  <a href="#banka-operasyon-simülasyonu-yük-ve-operasyon-analizi">Operasyon simülasyonu</a> ·
  <a href="docs/proje-ozeti.md">Proje özeti</a>
</p>

---

Arduino + RC522 ile kartlı mini ATM. Küçük işlemler direkt geçer, büyük işlemler **N-of-M yetkili onayı** ister
(ör. 5 yetkiliden en az 3'ü, 30 saniye içinde, içlerinden biri müdür). Para hareketleri **çift taraflı deftere**,
her olay **HMAC'li hash zincirine** yazılır; geçmişte bir kayıt değiştirilirse ya da silinirse fark edilir.
Kasa dairesinin kilidi, onay tamamlanınca **röle** ile açılır.

> Bu bir **simülasyon**. RC522 gerçek banka kartlarını (EMV) okuyamaz, yalnızca UID görür. Para sanaldır.

### Öne çıkanlar

| | | |
|---|---|---|
| **Çok imzalı onay**<br>Tutara göre 0–3 onay, rol şartı, 30 sn pencere | **Çift taraflı defter**<br>Her hareket borç/alacak, bakiye defterden doğrulanır | **HMAC'li hash zinciri**<br>Denetim kaydı değiştirilirse ya da silinirse fark edilir |
| **Satır içi risk motoru**<br>İşlem uygulanmadan puanlanır: geç, ek onay, red, bloke | **İmzalı kart simülasyonu**<br>Sayaç + MAC ile klon ve tekrar oynatma yakalanır | **Maker-checker ve RBAC**<br>Hassas yönetim işlemleri başka kullanıcıların onayıyla |
| **PostgreSQL eşzamanlılığı**<br>Paralel işlemde bakiye, limit ve banknot stoğu aşılamaz | **Web ATM simülatörü**<br>Donanımsız deneme, hata enjeksiyonlu para dağıtıcı | **Operasyon simülasyonu**<br>100 sanal müşteriyle yük, kuyruk ve onay gecikmesi analizi |

Kısa özet, mühendislik kararları ve özgeçmiş metni: [docs/proje-ozeti.md](docs/proje-ozeti.md).

```mermaid
flowchart LR
    A["Arduino terminal<br/>RC522 + keypad + LCD + röle"] -- "seri USB<br/>CRC'li çerçeve" --> B["Python köprüsü<br/>serial_bridge.py"]
    B -- "HTTPS / JSON" --> C["Django backend<br/>politika, onay, defter, log"]
    C --> D[("PostgreSQL")]
    C --> E["Panel ve admin<br/>/ ve /admin/"]
```

Arduino **hiçbir karar vermez**: kart UID'sini ve tuşları yollar, cevaba göre ekrana yazar. PIN doğrulama, bakiye,
politika, onay kuralları, defter ve log tamamen sunucudadır.

## Özellikler

| Özellik | Nerede | Nasıl görürsün |
|---|---|---|
| **N-of-M onay** (tutara göre 0–3 onay, rol şartı, 30 sn pencere) | `services.py` | README'deki demo |
| **Çift taraflı defter**: her hareket borç/alacak, bakiye defterden doğrulanır | `ledger.py` | `python manage.py gun_sonu_mutabakat` |
| **Dekont ve hesap ekstresi**: mühürlü, zincir kaydına bağlı dekont ve kendini denetleyen ekstre (metin/CSV/JSON/web); her görüntüleme zincire yazılır | `dekont.py`, `ekstre.py`, `belgeler.py` | `python manage.py dekont 123`, `/ekstre/100001/` |
| **Idempotency**: aynı istek iki kez gelirse para iki kez çıkmaz | `services.islem_baslat` | Arduino ağ koparsa aynı anahtarla yeniden dener |
| **Günlük limit** + kasada yeterli nakit kontrolü | `Hesap.gunluk_limit` | admin panelinden değiştir |
| **Gün sonu mutabakatı**: defter ↔ bakiye ↔ işlem ↔ hash zinciri | `gun_sonu_mutabakat` | çıkış kodu 1 = fark var |
| **Anomali tespiti** (PIN saldırısı, gece işlemi, hızlı talepler…) | `anomali.py` | `python manage.py anomali_tara`, panel |
| **Kasa dairesi açma**: 3 onay + müdür, sonra röle | `kasa_acma_baslat`, firmware | yetkili kartı, "A:Kasa ac" |
| **PIN trafiği için HTTPS** + düz HTTP koruması | `https_sunucu.py`, köprü | aşağıda "HTTPS" |
| **HMAC'li hash zinciri** denetim kaydı | `hashlog.py` | `python manage.py log_dogrula` |
| **Çoklu terminal** + "imkânsız seyahat" kuralı | `Terminal`, `anomali.py` | admin panelinden terminal ekle |
| **Kuruş desteği** (klavyede `C` tuşu ondalık noktası) | firmware, `_tutar_coz` | `100.50` yaz |
| **Çevrimdışı günlük kuyruğu** (store-and-forward) | köprü, `terminal.py` | sunucuyu kapatıp terminali dene |
| **Bildirimler** (e-posta + SMS simülasyonu) | `bildirim.py` | talep açılınca yetkililere gider |
| **Maker-checker**: politika değişikliği 2 farklı kullanıcının onayını ister, korkuluklar, onaysız değişiklik tespiti | `politika_degisikligi.py` | admin → Politika değişikliği talepleri |
| **RBAC**: rol → yetki matrisi, admin grupları koddan, görev ayrımı denetimi | `rbac.py` | `python manage.py rbac_denetimi` |
| **Hassas yönetim işlemleri için maker-checker** (yetkili ekleme, rol, PIN, bloke, limit, terminal) | `yonetim_talepleri.py` | admin → Yönetim talepleri |
| **Web girişi**: hatalı deneme sınırı (kullanıcı ve IP başına, hash zincirinden sayılır), boşta oturum sonu, parola değiştirme, `/admin/login/` yan kapısı yok | `webgiris.py` | `/giris/` |
| **Müşteri PIN'ini terminalde kendisi değiştirir** (menüde `#`): açık oturum + eski PIN yeniden doğrulanır, yeni PIN iki kez girilir, mühür yenilenir, müşteriye SMS ile haber verilir | `services.pin_degistir` | simülatör: giriş → `#` |
| **Satır içi risk motoru**: çekme/havale uygulanmadan önce puanlanır; puana göre geçer, ek onay ister, reddedilir ya da kart bloke edilir; karar nedenleriyle zincire yazılır | `risk.py` | simülatör: farklı terminallerde aynı kart + hatalı PIN |
| **İmzalı kart (simülasyon)**: NTAG 424 DNA mantığı; kartın çipi her okutmada artan sayaç + MAC üretir, sunucu doğrular, klon ve tekrar oynatma reddedilir | `kart_imzasi.py` | simülatör: "Kart okutma türü" seçicisi |
| **Müşteri kartı ve PIN'i maker-checker'da**: kart tanımlama, PIN sıfırlama, telefon; PIN müşterinin telefonuna gider | `yonetim_talepleri.py` | admin → Yönetim talepleri |
| **Kart bütünlüğü**: satır başına HMAC mührü, sahte/değiştirilmiş kart yalnızca kendisi kapanır, ölçeklenir | `kart_butunlugu.py` | `python manage.py kart_goruntu_al` |
| **Bloke bütünlüğü**: veritabanından bloke kaldırma/ekleme log'dan türetilen beklenen durumla yakalanır | `bloke_butunlugu.py` | `python manage.py gun_sonu_mutabakat` |
| **Web ATM simülatörü**: tarayıcıda sanal terminal (LCD, tuş takımı, kartlar) + canlı şerit; gerçek servisleri kullanır | `simulator.py`, `static/banka/simulator.js` | `http://127.0.0.1:8000/simulator/` |
| **PIN gizliliği**: PIN yalnızca SMS sağlayıcıya verilir; log, veritabanı, panel ve e-postada görünmez | `sms.py` | `python manage.py sms_kutusu` |
| **Yetkili bütünlüğü**: sahte yetkili/rol/PIN değişikliği veritabanından yapılırsa onaylar kapanır | `personel_butunlugu.py` | `python manage.py personel_goruntu_al` |
| **Elle ters kayıt**: yanlış havale/yatırma dört göz onayıyla, orijinal satırlara dokunmadan ters kaydedilir | `services._elle_ters_kayit_islemi`, `yonetim_talepleri.py` | `python manage.py ters_kayit_talep` |
| **Ön provizyon (hold) ve müşteri işlem SMS'i**: onay bekleyen işlem parayı tutar; elle provizyon tahsil/serbest; her işlem müşterinin telefonuna bildirilir | `provizyon.py`, `bildirim.islem_sms` | `python manage.py provizyon liste` |
| **Ücret (komisyon) motoru ve zarar hesabı**: havale ücreti, ayda N ücretsiz çekme, ücret iadesi; banka gelir ve zarar hesapları defterde | `ucret.py`, `ledger.py` | `.env`'de `UCRET_ACIK=true` |
| **İtiraz (dispute) vakası**: müşteri işleme itiraz eder, analist inceler; kabul dört göz iade talebiyle, ret gerekçeyle kapanır, her adımda SMS | `itiraz.py` | `python manage.py itiraz liste` |
| **Kart yaşam döngüsü**: kayıp/çalıntı/geçici blokaj, son kullanma, dört göz kart yenileme; bloke/iptal kartlar çevrimdışı terminale negatif listeyle bildirilir | `kart_yasam.py`, `bloke_butunlugu.py` | `python manage.py kart_yasam liste` |
| **Çevrimdışı (stand-in) mod**: sunucu kesilince imzalı kartla küçük nakit çekme; belge, provizyonla ayrılmış limit, yüklemede yeniden doğrulama | `standin.py`, `bridge/standin.py` | `python manage.py standin liste`, köprüde `--standin` |
| **Ters kayıt + para teslimi**: para alınmazsa çekme otomatik geri alınır (orijinal satırlara dokunmadan) | `services.teslim_bildir` | çekimde 8 sn içinde A tuşuna basma |
| **Banknot stoğu ve para dağıtımı**: tutar eldeki banknotlarla bölünür ve rezerve edilir; sıkışma, eksik verme ve bağlantı kopması güvenli yönetilir | `nakit.py`, `services.teslim_bildir`, `nakit_coz` | simülatörde "Para dağıtıcı" paneli, `python manage.py nakit_durumu` |
| **Banka operasyon simülasyonu**: panelden başlatılan 100 sanal müşterili yük testi (ayrı sandbox DB, Procrastinate görevi, Centrifugo canlı akışı); ATM yoğunluğu, kuyruk, başarısızlık ve onay gecikmesi raporu | `banka/operasyon/` | panel → Operasyon simülasyonu |
| **PostgreSQL ve eşzamanlılık**: aynı anda gelen işlemlerde bakiye, günlük limit, banknot stoğu ve PIN deneme sınırı aşılamaz | `kilit.py`, `services.py` | `python manage.py test` (eşzamanlılık testleri) |

## Ekran görüntüleri

Web ATM simülatörü (`/simulator/`): sanal terminal, para dağıtıcı ve demo kartları (canlı şerit aşağıda ayrı görselde).

![Web ATM simülatörü](docs/simulator.png)

*Tam ekran görünüm: [docs/simulator-tam.png](docs/simulator-tam.png)*

Para dağıtıcı paneli: kasetler, rezerve edilen planlar ve kapanan dağıtıcı (sıkışma sonrası).

![Para dağıtıcı paneli](docs/dagitici-arizasi.png)

Canlı şerit: hesap bakiyeleri, bekleyen onaylar, defter hareketleri ve hash zincirli denetim kaydı (dağıtıcı kapanınca
anomali rozeti de uyarıya döner).

![Canlı şerit](docs/canli-serit.png)

## Klasör yapısı

| Yol | Ne var |
|---|---|
| `arduino/atm_terminal/atm_terminal.ino` | Terminal yazılımı (kart, PIN, LCD menü, onay bekleme, röle) |
| `bridge/serial_bridge.py` | Seri port ↔ API köprüsü (`--konsol` ile Arduino'suz da denenir) |
| `bridge/standin.py` | Çevrimdışı (stand-in) mod: belge, imza doğrulayıcıları, limitler, tek kullanımlık sayaç |
| `bridge/cerceve.py` | Seri protokol v2: CRC-16 çerçeve, tekrar önbelleği, NAK, eski satır uyumluluğu |
| `arduino/atm_terminal/*.cpp,*.h` | Firmware çekirdeği (Arduino'dan bağımsız): durum makinesi, bağlantı katmanı, çerçeve, açılış sayacı |
| `arduino/test/` | Firmware'i PC'de çalıştıran testler, gürültülü hat benzetimi ve C++ ⇄ Python birlikte çalışma (`make`) |
| `arduino/araclar/avr_derle.sh` | Gerçek ATmega328P derlemesi ve flash/RAM ölçümü (donanımsız) |
| `arduino/wokwi/`, `arduino/araclar/wokwi_hazirla.py` | Wokwi devresi (`diagram.json`) ve tek dosyalık sketch üretici |
| `arduino/wasm/` | Firmware çekirdeğinin WebAssembly sarmalayıcısı (`vx_wasm.cpp`) ve `derle.sh` |
| `backend/banka/firmware_lab.py`, `static/banka/firmware-lab/` | Firmware Laboratuvarı: sayfa, hat ve onay panosu endpoint'leri, arayüz, kasa açma otopilotu ve derlenmiş wasm |
| `backend/banka/models.py` | Müşteri, Hesap, Kart, Personel, Politika, İşlem, HesapHareketi, OnayTalebi, Onay, LogKaydi |
| `backend/banka/services.py` | PIN/bloke, oturum token'ı, politika, onay akışı, idempotency, limit, kasa açma |
| `backend/banka/ledger.py` | Defter satırları ve mutabakat |
| `backend/banka/provizyon.py` | Ön provizyon (hold) ve kullanılabilir bakiye |
| `backend/banka/standin.py` | Çevrimdışı (stand-in) belge üretimi ve yüklenen çekmelerin yeniden doğrulanıp işlenmesi |
| `backend/banka/anomali.py` | Log üzerinde anomali kuralları (sonradan tarama) |
| `backend/banka/risk.py` | Satır içi risk motoru: işlem anında puan, ek onay / ret / bloke |
| `backend/banka/ml_risk/` | ML risk katmanı: özellikler, sıfırdan Isolation Forest, açıklama, sentetik veri, kural karşılaştırması (karar vermez) |
| `backend/banka/hashlog.py` | Hash zinciri ekleme ve doğrulama |
| `backend/banka/terminal.py` | Terminal doğrulama, çevrimdışı günlüğün yüklenmesi |
| `backend/banka/bildirim.py` | E-posta ve SMS (simülasyon) bildirimleri |
| `backend/banka/baglam.py` | İsteğin terminalini log katmanına taşıyan bağlam |
| `backend/banka/politika_degisikligi.py` | Maker-checker, korkuluklar, politika bütünlüğü (onaylı görüntü) |
| `backend/banka/rbac.py` | Rol → yetki matrisi, admin grupları, görev ayrımı denetimi |
| `backend/banka/yonetim_talepleri.py` | Hassas yönetim işlemleri için maker-checker (12 işlem türü, nakit çözümü ve elle ters kayıt dahil) |
| `backend/banka/personel_butunlugu.py` | Yetkili kümesinin onaylı görüntüsü ve sapma tespiti |
| `backend/banka/kart_butunlugu.py` | Kart satırı mührü (HMAC), onaylı özet ve kart başına O(1) doğrulama |
| `backend/banka/bloke_butunlugu.py` | Bloke durumunu log'dan türetip veritabanıyla karşılaştırır |
| `backend/banka/sms.py` | SMS sağlayıcı soyutlaması (dosya/bellek) ve simülasyon gelen kutusu |
| `backend/banka/simulator.py` | Web ATM simülatörü: firmware satır protokolünü servislere çevirir, şerit verileri |
| `backend/banka/static/banka/simulator.js` | Simülatörün ekran akışı (firmware'in JS karşılığı) ve tarayıcı bağlantısı |
| `backend/js_testleri/simulator_akis.test.js` | Ekran akışının Node ile (sahte sunucuya karşı) testi |
| `backend/banka/api.py` | Köprünün konuştuğu JSON API |
| `backend/https_sunucu.py` | Geliştirme için HTTPS sunucusu |
| `backend/banka/tests.py` | Politika, onay, defter, idempotency, limit, anomali, kasa açma, zincir testleri |

## Kurulum (Windows)

Veritabanı artık **PostgreSQL** (SQLite yalnızca hızlı deneme içindir). Önce PostgreSQL'i ayağa kaldır, iki yoldan biriyle:

1. **Docker** (önerilen): repo kökünde `docker compose up -d`. `docker-compose.yml`, `settings.py` varsayılanlarıyla aynı
   bağlantıyı açar (veritabanı `kasa`, kullanıcı `kasa`, parola `kasa`, `127.0.0.1:5432`).
2. **Kendi PostgreSQL'in**: bir veritabanı ve kullanıcı oluştur (testler için kullanıcıda `CREATEDB` yetkisi gerekir),
   sonra `$env:POSTGRES_DB`, `$env:POSTGRES_USER`, `$env:POSTGRES_PASSWORD`, `$env:POSTGRES_HOST`, `$env:POSTGRES_PORT` ayarla.
   Örnek (psql ile, varsayılan ayarlarla uyumlu):

```sql
CREATE USER kasa WITH PASSWORD 'kasa' CREATEDB;
CREATE DATABASE kasa OWNER kasa;
```

```bat
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

python manage.py makemigrations banka
python manage.py migrate
python manage.py seed_demo
python manage.py createsuperuser
python manage.py test
python manage.py runserver
```

PostgreSQL kurmadan hızlıca denemek istersen (eşzamanlılık testleri atlanır): PowerShell'de `$env:DB_ENGINE="sqlite"` yaz ve
aynı komutları çalıştır. Ortam değişkenleri tek yerde: `backend/.env.example`.

**Tüm kontroller tek komutla.** Kök klasörden `python kontrol.py` sırayla Django sistem denetimini, migration farkı denetimini, Django
testlerini, köprü testlerini ve (kuruluysa) C++ firmware ile WebAssembly çekirdek testlerini çalıştırır, sonda özet ve çıkış kodu verir
(hepsi geçtiyse 0, biri başarısızsa 1). `--hizli` Django test paketini atlar, `--paralel 2` onu iki süreçte çalıştırır, `--liste`
hiçbir şey çalıştırmadan adımları yazar, `--postgres` varsayılan `DB_ENGINE=sqlite` ayarını zorlamaz. `make`/`g++` ya da `node` kurulu
değilse ilgili adım "atlandı" yazılır ve hata sayılmaz. Salt okunurdur; donanım gerekmez.

Belgelerde `kod biçiminde` geçen dosya adları ve Markdown bağlantı/görsel yolları da gerçek dosyalara gitmeli
(`banka.test_dokuman_yollari`); taşınan ya da silinen bir dosyaya kalan eski gönderme testte görünür. Çalışma sırasında üretilen ve git'e
girmeyen dosyalar (`.gitignore`'daki yollar) bu denetimden muaftır.

Ortam değişkenleri `backend/.env.example` dosyasında tek yerde anlatılır ve `banka.test_env_ornegi` iki yönü de denetler: `settings.py`'nin
okuduğu her değişken örnekte olmalı, örnekteki her değişken de `settings.py` tarafından okunmalı (silinmiş ya da adı değişmiş ayar
kalmamalı). Anahtar/parola satırlarına örnekte değer yazılmaz.

Dokümanın koddan kopmaması da test edilir (`banka.test_dokuman_tutarliligi`): README ve proje özetindeki `manage.py` komutları ve
seçenekleri gerçekten var mı, ve yazılı test sayıları (Python, köprü, firmware, wasm) koddaki sayıyla aynı mı. Test ekleyince ya da
silince bu test hangi sayının güncellenmesi gerektiğini söyler.

Gereken Django sürümü **5.1 veya üstü**, sürücü `psycopg` 3 (`requirements.txt`). `seed_demo` sahte UID'li demo
müşteri/yetkili/politika, **nakit kasa hesabı** ve her terminale **banknot kasetleri** üretir, PIN'leri yazdırır
(müşteriler `1234` / `4321`, yetkililer `1111`…`5555`). Gerçek kartlarının UID'sini admin panelinden (`/admin/`) gir.

> **SQLite'tan geçiyorsan:** Demo veritabanı taşınmaz, PostgreSQL'de sıfırdan başlar (`migrate`, `seed_demo`). Eski
> `db.sqlite3` yalnızca `DB_ENGINE=sqlite` iken kullanılır. Yeni alanlar (banknot kasetleri, dağıtım planı, dağıtıcı durumu)
> için `makemigrations banka` bir migration üretir. `seed_demo`, onaylı başlangıç görüntülerini kaydeder, RBAC gruplarını
> kurar ve 8 demo yönetim kullanıcısı oluşturur (`politika_talep`, `politika_onay1-2`, `yonetim_talep`,
> `yonetim_onay1-3`, `denetci`); **şifreleri yalnızca ilk çalıştırmada ekrana yazar**, not al.

İkinci terminalde köprü:

```bat
cd bridge
pip install -r requirements.txt
python serial_bridge.py --port COM3 --terminal ATM-01
```

Bir kartın UID'sini öğrenmek için kartı terminale okut; köprü satırı `KART|c518cc4f -> TIP` diye yazdırır.
Seri port aynı anda tek programda açık olabilir, **Arduino IDE'nin Serial Monitor'unu kapat**.

Panel: `http://127.0.0.1:8000/` (staff girişi ister): anomali uyarıları, bekleyen onaylar, son işlemler, defter
hareketleri, hesaplar, zincir durumu.

## Bağlantılar (Uno)

| Parça | Pin |
|---|---|
| RC522 | SDA=10, RST=9, MOSI=11, MISO=12, SCK=13, **3.3V** |
| Keypad 4x4 | satırlar 2,3,4,5 — sütunlar 6,7,8,A0 |
| I2C LCD 16x2 | SDA=A4, SCL=A5 (adres `0x27`, olmazsa `0x3F`) |
| Buzzer | A1 |
| "Para çıkışı" LED'i | A2 |
| Kasa kilidi rölesi (IN) | A3 |

Kütüphaneler (Library Manager): **MFRC522**, **Keypad**, **LiquidCrystal I2C**.
Uno'da RAM dar; metinler bu yüzden `F()` ile flash'ta tutuluyor. "Low memory" uyarısı alırsan Mega ya da ESP32 kullan.

Parçalar gelince adım adım doğrulama sırası, beklenen sonuçlar ve ölçülecekler: [docs/donanim-hazirlik.md](docs/donanim-hazirlik.md).

### Kasa kilidi (röle)

Arduino pini kilidi süremez. 5V röle modülü araya girer, kilit **ayrı 12V adaptörden** beslenir:

- Röle modülü: `VCC` → 5V, `GND` → GND, `IN` → A3
- Adaptör `+` → rölenin `COM`; rölenin `NO` → kilidin `+`; kilidin `-` → adaptör `-`
- Kilidin uçlarına ters yönde bir **1N4007 diyot** bağla (bobinin gerilim sıçramasını söndürür)
- Çoğu modül LOW'da çeker. Seninki tersse `atm_terminal.ino` içinde `ROLE_ACIK` ile `ROLE_KAPALI` değerlerini yer değiştir.
- İlk denemede kilit yerine LED ya da rölenin "klik" sesiyle dene. Kilit 5 sn açık kalır (`KILIT_ACIK_MS`).

## Terminal ekranları

16x2 LCD'de görünen ekranlar. 1-13, 15 ve 20-22 numaralı ekranlar `atm_terminal.ino` ile simülatörde aynıdır (11-13: PIN değiştirme, 22: imzalı kart reddi); 14 ve 16-19 numaralı
para dağıtıcı ekranları (sayım, sıkışma, eksik verme, bağlantı kopması) yalnızca simülatörde oynatılır, çünkü Arduino'da dağıtıcı donanımı yoktur.
Görsel `python docs/lcd_uret.py` ile üretilir:

![Terminal LCD ekranları](docs/lcd-ekranlari.svg)

## Kurallar (varsayılan politika, admin panelinden değişir)

| Tutar (çekme / havale) | Gereken onay |
|---|---|
| ≤ 5.000 | Onay yok |
| 5.000 – 50.000 | 1 yetkili |
| 50.000 – 500.000 | 2 yetkili, en az biri müdür yardımcısı veya üstü |
| > 500.000 | 3 yetkili, en az biri müdür |

```mermaid
flowchart TD
    A["İşlem isteği"] --> K{"Aynı idempotency<br/>anahtarı geldi mi?"}
    K -- "Evet" --> KS["Eski sonucu döndür<br/>yeni işlem açma"]
    K -- "Hayır" --> B{"Tür?"}
    B -- "Yatırma" --> OK["Defter hareketlerini yaz<br/>ve uygula"]
    B -- "Çekme veya havale" --> C{"Bakiye, kasada nakit<br/>ve günlük limit yeterli?"}
    C -- "Hayır" --> R["Reddet"]
    C -- "Evet" --> D{"Tutar?"}
    D -- "5.000 ve altı" --> OK
    D -- "5.000 ile 50.000" --> P1["1 yetkili onayı"]
    D -- "50.000 ile 500.000" --> P2["2 yetkili, en az müdür yrd."]
    D -- "500.000 üstü" --> P3["3 yetkili, en az müdür"]
    P1 --> W["Onay talebi açılır<br/>30 sn pencere"]
    P2 --> W
    P3 --> W
```

- Yatırma onaysız geçer ve günlük limite takılmaz.
- **Günlük limit** (varsayılan 1.000.000 TL/hesap) bugünkü uygulanmış ve onay bekleyen çekme/havaleleri sayar.
- Çekme için **kasada yeterli nakit** de gerekir (`seed_demo` kasaya 10.000.000 TL koyar).
- Onaylar talep açıldıktan sonra `ONAY_PENCERESI_SN` (varsayılan 30 sn) içinde toplanmalı, yoksa talep düşer. Demo/simülatör için
  ortam değişkeniyle uzatılabilir (10–600 sn): PowerShell'de `$env:ONAY_PENCERESI_SN=120` yazıp `runserver`'ı o pencerede başlat.
- Aynı yetkili iki kez sayılmaz. İşlemi başlatan kendi işlemini onaylayamaz. Herhangi bir yetkili reddedebilir.
- **Mesai dışı** (09–18 dışı ve hafta sonu) onay isteyen işlemlerde **+1 onay** ve **bir üst rol** gerekir.
  Gece denerken fazladan onay istemesini istemiyorsan: `set MESAI_DISI_KURALI=0` (sonra `runserver`).
- Aktif yetkili sayısı ya da gerekli rol yetmiyorsa işlem açılmaz (güvenli tarafta kalır).
- 3 yanlış PIN kartı bloke eder (müşteri ve yetkili). Blokeyi admin panelinden kaldır.

## Akış

600.000 TL çekme örneği (3 onay, en az biri müdür):

```mermaid
sequenceDiagram
    actor M as Müşteri
    participant T as Terminal
    participant S as Django
    actor Y as Yetkililer
    M->>T: Kart ve PIN
    T->>S: Giriş (köprü üzerinden)
    S-->>T: Kısa ömürlü oturum token
    M->>T: Çekme 600.000 TL
    T->>S: İşlem isteği + idempotency anahtarı
    S-->>T: BEKLE, 3 onay ve en az müdür gerekli
    loop 30 sn içinde
        Y->>T: Kart ve PIN ile onay
        T->>S: Onay oyu
        S-->>T: Verilen ve gereken onay sayısı
    end
    S->>S: Defter hareketlerini atomik yaz ve log ekle
    S-->>T: UYGULANDI
```

Onay talebinin yaşam döngüsü:

```mermaid
stateDiagram-v2
    [*] --> BEKLIYOR: talep açıldı
    BEKLIYOR --> ONAYLANDI: yeterli onay ve rol şartı
    BEKLIYOR --> REDDEDILDI: bir yetkili reddetti
    BEKLIYOR --> SURESI_DOLDU: 30 sn doldu
    ONAYLANDI --> UYGULANDI: defter yazıldı
    ONAYLANDI --> BASARISIZ: bakiye ya da nakit yetersiz
    UYGULANDI --> [*]
    REDDEDILDI --> [*]
    SURESI_DOLDU --> [*]
    BASARISIZ --> [*]
```

## Kasa dairesini açma

Bekleyen talep yokken **müdür yardımcısı ya da müdürün kartını** okut → `A:Kasa ac` → PIN (görevli rolünün bu yetkisi yok, bkz. RBAC). 3 onay gerekir ve en az biri müdür olmalıdır
(`KASA_ACMA_GEREKEN_ONAY`, `KASA_ACMA_EN_AZ_ROL`). Diğer yetkililer kartlarını okutup onaylar; **talebi başlatan kendi
talebini onaylayamaz**, bu yüzden onaylayabilecek başka yeterli yetkili yoksa talep hiç açılmaz (tek müdürün
başlattığı talep sonsuza dek takılırdı). Son onayda sunucu `UYGULANDI` der ve terminal röleyi 5 sn çeker.

## Çift taraflı defter ve mutabakat

Bakiye tek bir sayı değildir; her para hareketi, toplamı sıfır olan borç/alacak satırlarıdır:

| İşlem | Borç | Alacak |
|---|---|---|
| Çekme | müşteri hesabı | kasa |
| Yatırma | kasa | müşteri hesabı |
| Havale | gönderen müşteri | alıcı müşteri |
| İşlem ücreti | müşteri hesabı | banka gelir hesabı (900001) |
| Ücret iadesi | banka gelir hesabı | müşteri hesabı |
| Zarar kaydı (stand-in riski) | banka zarar hesabı (900002) | kasa |

`Hesap.bakiye` hızlı okuma için tutulan önbelleğdir. `Hesap.acilis_bakiyesi` + defterin net etkisi gerçek bakiyedir.

```bat
python manage.py gun_sonu_mutabakat                 :: bugün
python manage.py gun_sonu_mutabakat --tarih 2026-11-05
```

Komut şunları karşılaştırır, fark varsa çıkış kodu 1 verir ve sonucu denetim loguna yazar:
kayıtlı bakiye ↔ defterden hesaplanan bakiye, her işlemde borç = alacak = tutar, uygulanmış işlemin defter satırı olması,
uygulanmamış işleme ait yetim satır olmaması, ücret/iade/zarar kayıtlarının kaynak işlemle tutarlılığı, hash zincirinin sağlamlığı.
Çıktıda gelir ve zarar hesaplarının defterden hesaplanan bakiyesi de görünür.

### Ücret (komisyon) ve zarar hesabı

Bankanın kendi hesapları da defterdedir: `GELIR` (ücret geliri, 900001) ve `ZARAR` (üstlenilen risk, 900002). Gelir hesabı
müşteri gibi ALACAK ile, zarar hesabı kasa gibi BORÇ ile artar. `seed_demo` ikisini de açar; eksikse ilk kullanımda otomatik açılır.

Ücret, ana işlemin satırlarına dokunmadan **ayrı bir `UCRET` işlemi** olarak yazılır (müşteri BORÇ, gelir ALACAK) ve ana işlemle aynı
veritabanı işleminde uygulanır. Tarife ayardadır ve varsayılan **kapalıdır** (`UCRET_ACIK=false`):

| Ayar | Varsayılan | Anlamı |
|---|---|---|
| `UCRET_HAVALE_ORAN` / `_EN_AZ` / `_EN_COK` | 0,002 / 2,50 / 50 | havale ücreti: tutarın oranı, alt ve üst sınırıyla |
| `UCRET_UCRETSIZ_CEKME` | 4 | takvim ayında ücretsiz nakit çekme adedi (ters kaydedilenler sayılmaz) |
| `UCRET_CEKME` | 5 | ücretsiz hakkı aşan her çekmenin ücreti |

- Yatırma ücretsizdir; alıcı havale ücreti ödemez. **İşlem tutarı + ücret kullanılabilir bakiyeyi aşamazsa işlem reddedilir**
  (onay bekleyen işlemde ücret, işlem uygulanırken o günün tarifesine göre hesaplanır).
- Para teslim edilmediği için çekme **tam** ters kaydedilirse ve havale/yatırma elle ters kaydedilirse ücret de `UCRET_IADE` ile geri
  verilir (gelir BORÇ, müşteri ALACAK); eksik vermede (kısmi iade) ücret kalır. İade iki kez yazılamaz.
- Dekontta `ucret` alanı (mühre dahil), ekstrede ayrı "İşlem ücreti" satırı, müşteri SMS'inde "İşlem ücreti: …" bulunur.
- **Zarar kaydı:** çevrimdışı (stand-in) çekmede ATM para verdi ama müşteri borçlandırılamadıysa (`RISK_USTLENILDI`), tutar kasadan
  düşülüp zarar hesabına BORÇ yazılır (`ZARAR` işlemi, kasa ALACAK). Böylece kayıp, defterde ve mutabakatta görünen gerçek bir kayıttır;
  kasada nakit kalmadıysa yazılamaz ve `zarar_kaydi_yazilamadi` olarak zincire düşer.
- Mutabakat: ücretin kaynağı uygulanmış bir çekme/havale olmalı, iade gerçekten ters kaydedilmiş işleme ait olmalı, zarar başarısız
  bir çekmeden aynı tutarla türemeli; aksi halde `ucret_sorunlari` dolar ve mutabakat sağlam sayılmaz.

## Dekont ve hesap ekstresi

Gerçek bankalardaki gibi, uygulanmış bir para işleminin **dekontu** ve bir hesabın tarih aralığı **ekstresi** üretilir. İkisi de defterden
ve hash zincirinden türetilir, salt okunurdur ve hesap numaralarını maskeler (`10**01`).

**Dekont** (`dekont.py`): çekme, yatırma, havale ve ters kayıt için verilir (uygulanmamış işlem ve kasa açma için verilmez). İçerik
(referans `VX-00000123`, tutar, tarih, terminal, defter satırları) HMAC-SHA256 ile mühürlenir ve işlemin denetim kaydının zincirdeki sırası
ve hash'i dekonta yazılır. Doğrulama dört şeye bakar: mühür tutuyor mu, zincirdeki kayıt hâlâ yerinde ve bozulmamış mı, zincirdeki işlem/tutar
dekontla aynı mı, veritabanındaki işlem dekontla aynı mı. Yani tutarı değiştirilmiş bir dekont mühürden, mührü yeniden hesaplayan biri
zincirden, veritabanındaki satırı kurcalayan biri de kendi kendine uyuşmazlıktan yakalanır.

```powershell
python manage.py dekont 123                    # dekont (düz metin)
python manage.py dekont 123 --json > d.json    # saklanacak/verilecek biçim
python manage.py dekont --dogrula d.json       # mühür + zincir + veritabanı; geçersizse çıkış kodu 1
```

**Ekstre** (`ekstre.py`): açılış bakiyesi, tarih aralığındaki borç/alacak satırları, toplamlar ve kapanış bakiyesi. Kaynak defterdir,
`Hesap.bakiye` önbelleğine güvenilmez; ekstre kendini denetler (açılış + hareketlerin net etkisi = kapanış) ve tutmazsa uyarır.
Aralık yerel gün sınırlarıyla alınır ve en çok 366 gün olabilir. CSV'de `=`, `+`, `-`, `@` ile başlayan metinlerin başına `'` konur
(Excel'de formül olarak çalışmasın).

```powershell
python manage.py ekstre 100001                                   # son 30 gün (düz metin)
python manage.py ekstre 100001 --baslangic 2027-01-01 --bitis 2027-01-31
python manage.py ekstre 100001 --csv ekstre.csv                  # UTF-8 BOM'lu: Excel'de Türkçe karakterler bozulmaz
python manage.py ekstre 100001 --json                            # defter tutarsızsa çıkış kodu 1
```

**Web** (`belgeler.py`): `/dekont/<işlem no>/` (yazdırılabilir, doğrulama sonucu üstte; `?bicim=json` indirir) ve
`/ekstre/<hesap no>/` (tarih seçicili; `?bicim=csv` indirir). Yetki: dekont için `view_islem`, ekstre için `view_hesap` ve
`view_hesaphareketi` (Denetçi grubunda vardır, superuser elbette). Müşteri verisi içerdiği için her görüntüleme ve indirme zincire
`belge_goruntulendi` olarak yazılır: kim, hangi belge, hangi aralık. Belgenin içeriği ve hesap numarası (maskesiz) zincire girmez.
Sayfalar `Cache-Control: no-store` ile gelir.

## Idempotency

Ağ koparsa ya da cevap gecikirse aynı istek iki kez gelebilir. Terminal her işlem için rastgele bir **anahtar** üretir;
cevap gelmezse AYNI anahtarla en fazla 2 kez yeniden dener. Sunucu `(hesap, anahtar)` çiftini tekil tutar: ikinci istek
yeni işlem açmaz, ilk işlemin sonucunu döndürür (`"tekrar": true`). Aynı anahtar farklı tutar/hedefle gelirse reddedilir.

## Anomali tespiti

```bat
python manage.py anomali_tara --saat 24        :: yüksek ciddiyette bulgu varsa çıkış kodu 1
```

| Kural | Ciddiyet | Ne yakalar |
|---|---|---|
| `pin_yagmuru` | yüksek | Aynı kimlikte 10 dk içinde 3+ hatalı PIN |
| `dagitik_pin` | yüksek | 10 dk içinde 3+ farklı kimlikte toplam 5+ hatalı PIN |
| `bilinmeyen_kart_tekrar` | orta | Tanımsız kartın 10 dk içinde 3+ kez okutulması |
| `bloke_kart_denemesi` | orta | Bloke kimlikle ısrarlı deneme |
| `hizli_talep` | orta | Aynı hesapta 10 dk içinde 3+ onay talebi |
| `gece_yetkili_islemi` | orta / yüksek | 00:00–05:00 arasında onay ya da kasa açma |
| `imkansiz_seyahat` | yüksek | Aynı kart/yetkili, kısa sürede birbirine uzak iki terminalde (varsayılan eşik 150 km/sa) |
| `farkli_terminal_kisa_surede` | orta | Terminal konumu bilinmiyorsa: aynı kimlik 2 dk içinde iki terminalde |
| `uzun_cevrimdisi` | orta | Terminal 30 dk'dan uzun çevrimdışı kaldı (terminalin kendi beyanı) |
| `teslim_belirsiz` | orta | Nakit çekmenin para teslimi 5 dk'dan uzun süredir bildirilmedi |
| `cok_ters_kayit` | orta | Aynı hesapta 60 dk içinde 3+ ters kayıt (dağıtıcı arızası ya da suistimal) |
| `kart_klon_suphesi` | yüksek | İmzalı kartta geçersiz imza, tekrar oynatma ya da imzasız kart (zorunlu modda) |
| `riskli_islem` | orta / yüksek | Risk motoru ek onay istedi (orta), işlemi reddetti ya da kartı bloke etti (yüksek) |

Bu kurallar olaylara **sonradan** bakar ve rapor eder. İşlem anında durduran kısım aşağıdaki "Satır içi risk motoru"dur.

Kurallar hash zincirli logdaki olaylara bakar, bulgular panelin üstünde görünür. Kimlik başına son görüldüğü terminal tutulur; terminal koordinatları varsa haversine mesafesi ve hız hesaplanır.
`python manage.py anomali_tara --bildir` yüksek ciddiyetteki bulguları müdür yardımcısı ve üstüne bildirir.

## Satır içi risk motoru

`anomali.py` raporlar; `risk.py` ise para çekme ve havale anında, hesap satırı ve zincir kilidi **altında** çalışır ve işlemi durdurabilir.
Yatırma ve bakiye sorgusu kapsam dışıdır (para vermezler).

Puan, bağımsız faktörlerin toplamıdır:

| Faktör | Puan | Ne yakalar |
|---|---|---|
| `pin_hatali` | 15 (en çok 45) | Son 30 dk'da bu kartta hatalı PIN, her biri için |
| `imkansiz_seyahat` | 60 | Aynı kart 30 dk içinde uzak bir terminalde de kullanıldı, hız eşiği aşılıyor |
| `farkli_terminal` | 25 | Aynı kart 10 dk içinde başka terminalde de kullanıldı (konum yok ya da hız makul) |
| `olagan_disi_tutar` | 30 | Tutar, hesabın 90 günlük ortalamasının 3 katından ve geçmiş en büyüğünden fazla (en az 3 işlem varsa) |
| `yeni_hesap_buyuk` | 15 | Geçmişi az (3'ten az işlem) hesapta `RISK_YENI_HESAP_TUTAR` ve üstü |
| `islem_hizi` | 20 / 35 | Hesapta son 10 dk'da 3+ / 5+ çekme ya da havale |
| `gece` | 10 | 00:00–05:00 arası |
| `kart_imzasi` | 40 | Son 24 saatte bu kartta imza ihlali (klon, tekrar oynatma, imzasız) |

| Puan | Karar | Ne olur |
|---|---|---|
| < 40 | geç | Normal akış (puan işlemde saklanır) |
| ≥ 40 | **ek onay** | Politika ne derse desin en az 1 yetkili onayı (`RISK_EK_ONAY_SAYISI`); politika daha fazlasını istiyorsa o geçerlidir. Yetkililere giden bildirimde risk gerekçesi yazar |
| ≥ 80 | **ret** | İşlem oluşmaz, müşterinin telefonuna SMS gider |
| ≥ 120 | **bloke** | Ret + kart bloke. Beklenen durum log'dan türetilir (`risk_bloke`), yani veritabanından blokeyi silmek işe yaramaz; kaldırma maker-checker talebiyle olur |

Her karar `risk_karari` olayıyla (puan, faktör kodları) hash zincirine yazılır ve işlemde `risk_skoru` / `risk_notu` olarak görünür;
anomali taraması `riskli_islem` bulgusu üretir. Eşikler ayarlardan değişir (`.env.example`: `RISK_*`). Açık oturum token'ı, kart
sonradan bloke edilse de (ya da bloke alanı veritabanında sıfırlansa da) işlem yaptıramaz.

**Dürüst sınırlar:**

- Faktörler ve eşikler elle seçilmiştir; gerçek dolandırıcılık verisiyle ayarlanmamıştır. Yanlış pozitif meşru müşteriyi engelleyebilir,
  bu yüzden önce ek onay basamağı vardır ve bloke yalnızca birkaç güçlü sinyal birleşince olur (ör. imkânsız seyahat + imza ihlali + hatalı PIN).
- Eşikler Politika tablosunda değil ayarlardadır; yani maker-checker ile değişmezler (kod/ortam değişikliği gerektirir).
- Testlerde varsayılan olarak kapalıdır (`RISK_MOTORU_AKTIF`); risk testleri açıkça açar. Üretimde açık olmalıdır.
- ML katmanı (sıfırdan Isolation Forest, aşağıdaki "ML risk katmanı") yalnızca isteğe bağlı gölge modda çalışır; kural skorunu ve kararı değiştirmez, yanına bir sinyal olarak kaydedilir.

**Simülatörde deneme:** (şeritte "Risk motoru: açık" rozeti görünür)

1. ATM-01'de müşteri kartıyla giriş yap, ardından ATM-02'de aynı kartla giriş yap ve çek: imkânsız seyahat (Istanbul → Ankara) puanı 60,
   işlem **ek onay** bekler ("Onay gerekli" ekranı).
2. Önce iki kez yanlış PIN gir (üçüncüsü kartı kilitler), sonra yukarıdaki adımları yap: puan 90, işlem **reddedilir**.

## ML risk katmanı (sıfırdan Isolation Forest)

Kural motoru yalnızca bilinen kalıpları yakalar. ML katmanı "bu müşteri için bu işlem alışılmadık mı?" sorusunu sorar ve
kuralların tasarlanmadığı sapmaları işaretler. **Karar vermez**: `risk.py` skorunu değiştirmez. Model saf Python bir paket
(`backend/banka/ml_risk/`) olarak durur; sunucuya yalnızca isteğe bağlı **gölge modla** bağlanır (aşağıda).

| Dosya | İş |
|---|---|
| `ml_risk/ozellikler.py` | İşlem + müşterinin geçmişinden 11 sayısal özellik (tutarın alışılmış tutara oranı, bakiyeye oranı, saatin dairesel sapması, gece, son 10 dk / 1 sa işlem sayısı, yeni terminal, yeni havale hedefi, hatalı PIN, ...) |
| `ml_risk/orman.py` | Saf Python Isolation Forest (numpy/sklearn yok), JSON'a yazılır, SHA-256 mührü taşır |
| `ml_risk/aciklama.py` | Skoru hangi özelliklerin yükselttiğini söyler (medyan/MAD ile sağlam z-skoru) |
| `ml_risk/sentetik.py` | Sentetik müşteri akışı ve etiketli saldırı senaryoları (tohumla tekrarlanabilir) |
| `ml_risk/degerlendir.py` | Kural tabanıyla karşılaştırma: ROC AUC, aynı yanlış alarm oranında yakalama |

**Isolation Forest nasıl çalışır?** Rastgele bir özellik ve rastgele bir kesim noktasıyla veriyi bölmeyi tekrarlarsın.
Aykırı bir nokta az adımda tek başına kalır, sıradan bir nokta çok adım ister. 100 ağacın ortalama derinliği `E[h]` alınır ve
`s = 2^(-E[h] / c(ψ))` ile 0–1 arasına çevrilir. `c(n) = 2(ln(n-1) + 0,5772) - 2(n-1)/n`, n örnekli bir ağacın beklenen derinliğidir
(ψ = 256 için 10,24). Örnek: ortalama derinlik 10,24 ise `s = 0,5` (sıradan), 3 ise `s = 0,82` (kolay ayrıştı), 14 ise `s = 0,39`.
Ham skor eğitim skorlarının yüzdeliğine çevrilir; yani "0–100 puan" bu işlemin eğitimdeki normal işlemlerin yüzde kaçından
daha tuhaf olduğunu söyler.

**Ölçüm** (`python manage.py ml_risk_degerlendir --tohumlar 5 --ornek`, 200 müşteri, 60 gün eğitim, 15 gün test, 60 saldırı, 5 tohum):

| 5 tohumun ortalaması (aralık) | Kural tabanı | Isolation Forest |
|---|---|---|
| ROC AUC | 0,786 (0,777–0,805) | 0,971 (0,954–0,982) |
| Yakalanan saldırı, kural eşiği 40 (yanlış alarm %0) | %30 (%26,7–%33,3) | |
| Yakalanan saldırı, ML yanlış alarm %1 | | %77 (%75–%78) |
| Yakalanan saldırı, ML yanlış alarm %5 | | %83 (%82–%87) |
| Kural **veya** ML, yanlış alarm %1 / %5 | | %80 / %83 |

Saldırı türüne göre (tohum 1, saldırı düzeyinde, yani bir saldırı olaylarından biri yakalanınca sayılır):

| Tür | Kural | ML (%1) | ML (%5) |
|---|---|---|---|
| `klon_hizli` (yabancı terminalde hızlı çekimler) | %0 | %100 | %100 |
| `gece_buyuk_havale` (yeni alıcıya gece büyük havale) | %33 | %100 | %100 |
| `bosaltma` (bakiyenin çoğunu çekme) | %0 | %100 | %100 |
| `pin_deneme` (art arda yanlış PIN) | %100 | %75 | %100 |
| `yavas_kucuk` (alışılmış tutarın hemen üstü, zor vaka) | %0 | %0 | %8 |

**Doğrulama:** kendi uygulamamız scikit-learn `IsolationForest` ile aynı veride karşılaştırıldı (tek seferlik; scikit-learn
repoya bağımlılık olarak eklenmedi): AUC farkı en çok 0,008, sıralama korelasyonu (Spearman) 0,976–0,983.
Testler (`test_ml_risk.py`) `c(256)`, deterministik tohum, JSON gidiş-dönüş, mühür değişimi, özellik uç durumları, AUC'nin bilinen
değerleri ve kural sabitlerinin `risk.py` ile eşitliğini içerir.

### Gölge mod (`ML_RISK_MODU=golge`)

Gölge modda her para çekme ve havalede ML skoru hesaplanır, `Islem.ml_puan` / `ml_gerekce` alanlarına yazılır ve kural skoruyla
birlikte hash zincirine `ml_risk_golge` olarak kaydedilir. **İşlemin kararı değişmez**: yüksek ML puanı hiçbir işlemi durdurmaz.
Varsayılan `kapali`dır; hiçbir şey hesaplanmaz.

```powershell
cd backend
python manage.py ml_risk_egit              # sentetik veriyle eğitir, ml_risk_model.json yazar, mührü zincire kaydeder
python manage.py ml_risk_egit --dogrula    # dosya mührü + zincirdeki son eğitim kaydı eşleşiyor mu?
python manage.py ml_risk_egit --dogrula --json   # aynı doğrulama JSON olarak (geçersizse yine çıkış kodu 1)
python manage.py ml_risk_egit --kaynak veritabani --kuru       # hiçbir şey yazmadan: kaç olay çıkar, yeterli mi, özellik dağılımı
python manage.py ml_risk_egit --kaynak veritabani              # gerçek geçmişten eğitir (uygulanmış çekme/havale)
python manage.py ml_risk_egit --kaynak veritabani --gun 60 --en-az 1000
python manage.py ml_risk_esik              # gölge skorlardan alarm hacmi ve eşik raporu (salt okunur)
python manage.py ml_risk_esik --gun 14 --hedef 0.01
python manage.py ml_risk_esik --kayma-hata # kayma uyarısı varsa çıkış kodu 1 (zamanlanmış kontrol için)
python manage.py ml_risk_esik --json       # aynı rapor JSON olarak (yüzdelikler, aday eşikler, öneri, uyarılar)
python manage.py ml_risk_esik --son-modelle   # yalnızca son model eğitiminden sonra skorlanan işlemler (eski model puanları karışmaz)
python manage.py ml_risk_esik --karisim-hata  # pencerede başka modelle skorlanan işlem varsa çıkış kodu 1
python manage.py ml_risk_durum             # mod, model mührü, kaynak, model yaşı, son 7 günün sayıları
python manage.py ml_risk_durum --katı      # gölge mod açıkken model kullanılamıyorsa çıkış kodu 1
python manage.py ml_risk_durum --karisim-hata   # başka modelle skorlanan skor varsa çıkış kodu 1 (zincir kaydına göre)
python manage.py ml_risk_durum --json      # aynı bilgi JSON (izleme betiği için; işlem satırı ve gerekçe içermez)
$env:ML_RISK_MODU = "golge"; python manage.py runserver
```

- **Arıza işlemi bozmaz:** model yok, mühür tutmuyor, özellik listesi uyumsuz ya da hesap hata verirse skor boş (`NULL`) kalır, işlem
  eskisi gibi sürer, sebep bir kez günlüğe yazılır. Veritabanı sorguları savepoint içindedir.
- **Model bütünlüğü iki katlı:** dosya kendi SHA-256 mührünü taşır; ayrıca eğitimde mühür hash zincirine yazılır ve yüklenirken
  zincirdeki SON eğitim kaydıyla eşleşmesi aranır. Dosya mührüyle birlikte değiştirilse ya da eski bir model geri konsa bile
  zincir bunu yakalar (yeniden eğitim zincire yeni kayıt açar).
- **Kapsam:** yalnızca çekme ve havale skorlanır. Kural motoru işlemi reddederse (RED/BLOKE) işlem satırı oluşmadığı için ML skoru
  da kaydedilmez; karşılaştırma uygulanan ve ek onaya giden işlemler üzerindendir.
**Gerçek geçmişle yeniden eğitim (`--kaynak veritabani`).** Model, sentetik müşteriler yerine veritabanındaki uygulanmış çekme ve
havalelerle eğitilir. Her olay için canlı skorlamayla **aynı** özellik hesabı kullanılır (aynı pencereler: son 90 gün, en çok 300 olay;
işlem öncesi bakiye, hesap defterindeki BORÇ satırından `bakiye_sonrasi + tutar` olarak bulunur; yanlış PIN sayısı `pin_hatali`
günlüklerinden, olaydan önceki 30 dakika içinde kart başına sayılır). Eğitim ile canlı skorlamanın aynı vektörü ürettiği bir testle
korunur (sapma olursa test kırılır). Defter satırı olmayan olaylar atlanır ve sayılır; `--en-az` (varsayılan 500) altında yeterli
geçmiş yoksa komut model yazmadan "Yeterli geçmiş yok" diyerek durur. `--gun N` yalnızca eğitime giren olayları son N güne
sınırlar, özellikler için geçmişin tamamı kullanılır. Eğitimin kaynağı (`kaynak`, `olay_sayisi`) hash zincirindeki `ml_model_egitildi`
kaydına yazılır; Command Center "eğitim: veritabanı geçmişi (N olay)" satırını dosyadan değil **zincir kaydından** okur, yani model
dosyasındaki bilgi elle değiştirilse bile panel yanıltılamaz.

**Eşik kalibrasyonu (`ml_risk_esik`).** Gölge modda biriken skorlar üzerinden hangi `ML_RISK_ISARET_PUANI` değerinin kaç alarm
üreteceğini gösterir: ML puanı yüzdelikleri (p50/p90/p95/p99/maks.), her aday eşik (80, 90, 95, 98, 99, 100) için işaretlenen işlem
sayısı ve oranı, beklenen oran, kuralla çakışma ve "yalnız ML" sayısı. `--hedef` (varsayılan 0,02) altında kalan en küçük eşik
`ML_RISK_ISARET_PUANI=N` olarak önerilir. Puan, eğitim skorlarının yüzdeliği olduğu için eşik e iken beklenen işaretlenme oranı
yaklaşık `(100,5 − e)/100`'dür; gözlenen oran bunun 3 katını aşar (ve en az 5 işlem işaretlenmişse) komut "kayma" uyarısı verir, yani
gerçek trafik eğitim verisinden farklılaşmıştır ve yeniden eğitim gerekebilir. Komut hiçbir şeyi değiştirmez; eşiği elle ayarlarsın.

**Durum ve eskime.** `ml_risk_durum` panelin ML bölümünün komut satırı karşılığıdır (salt okunur): mod, model mührünün zincirle
eşleşmesi, eğitim kaynağı, modelin kaç gün önce eğitildiği, o günden beri kaç işlemin skorlandığı ve son 7 günün kural/ML sayıları.
Model 30 günden eskiyse (`ML_ESKI_GUN`) komut ve panel "yeniden eğitmeyi düşün" ipucu verir; bu bir hatırlatmadır, model yine de
çalışır ve hiçbir karar değişmez. Yeniden eğitmeden önce `ml_risk_egit --kaynak veritabani --kuru` ile kaç olayla ve hangi özellik
dağılımıyla eğitileceğine bakılabilir (model dosyası ve zincir kaydı yazılmaz).

`ml_risk_durum` ayrıca penceredeki skorların kaçının yüklü modelle üretildiğini gösterir (`model_karisimi` alanı: `son_model`, `baska_model`,
`izsiz`). Bilgi, her skorla birlikte zincire yazılan `ml_risk_golge` kaydındaki model mührüdür; başka modelle skorlananlar varsa komut uyarır
ve eşik seçerken `ml_risk_esik --son-modelle` kullanmayı önerir. `izsiz`, zincir kaydı bulunmayan skorlardır (hangi modelle üretildiği
bilinemez). Yalnızca okur, karar etkilenmez. Panelin ML bölümü de aynı bilgiyi gösterir: başka modelle skorlanan varsa model satırında
"N skor başka bir modelle üretildi: yüzdelikler karışık olabilir" notu çıkar (yalnızca zincir kaydıyla kanıtlananlar sayılır).

**Ayar denetimi.** `manage.py check` (ve `runserver`) ayar hatalarını uyarır, hiçbir şeyi değiştirmez ve işlem kararına girmez:
`banka.W001` — `ML_RISK_MODU` tanınmayan bir değerdi (örn. `gölge`, `golgee`) ve sessizce `kapali` sayıldığı için ML hiç çalışmıyor;
`banka.W002` — gölge mod açık ama model dosyası yok, skorlar boş kalacak (`ml_risk_egit` ile oluştur); `banka.W003` — sayısal bir
ortam değişkeni geçersizdi ya da izinli aralığın dışındaydı ve varsayılana dönüldü (örn. `GIRIS_MAKS_HATA=2` aralığın altında olduğu için
5 kalır; önceden bu sessizce olurdu) (para ayarı `RISK_YENI_HESAP_TUTAR` için sayı olmayan ya da negatif değer de; eskiden geçersiz değer sunucuyu açılışta çökertirdi) ya da
mantıksal bir ayar `0`/`1` dışında yazılmıştı (`DJANGO_HTTPS=true` KAPALI sayılır; HTTPS
zorunluluğunu açtığını sanmak tehlikeli olduğu için artık uyarılır); `banka.W004` — risk eşikleri `EK_ONAY < RED < BLOKE` sırasında değil, bu durumda ara basamak
hiç çalışmaz; `banka.W005` — `DJANGO_DEBUG=0` ya da `DJANGO_HTTPS=1` ile canlıya benzer çalışırken `DJANGO_SECRET_KEY`,
`KOPRU_API_ANAHTARI`, `LOG_HMAC_ANAHTARI`, kart MAC/imza ve Centrifugo anahtarlarından ya da PostgreSQL parolasından biri hâlâ koddaki
geliştirme varsayılanında (yalnızca ayar **adı** yazılır, değer asla); `banka.W006` — `DJANGO_DEBUG=0` iken web simülatörü, operasyon
simülasyonu ya da `NAKIT_COZ_TEK_KISI` açıkça açılmış (sonuncusu dört göz kuralını atlar); `banka.W007` — canlıya benzer çalışırken
`DJANGO_ALLOWED_HOSTS` içinde `*` var (Host denetimi fiilen kapalı; `DJANGO_ALLOWED_HOSTS` artık `a.com, b.com` gibi boşluklu yazımı da doğru
okur). W005–W007, test koşucusu `DEBUG`'ı kendisi kapattığı için `settings.DEBUG`'a değil `DJANGO_DEBUG`'ın girilen değerine bakar.
Dokümandaki `manage.py` komutlarının ve `--seçenek`lerin gerçekten var olduğunu bir test denetler, böylece README koddan kopamaz. Benzer şekilde bir test, `docker-compose.yml`'deki PostgreSQL ve Centrifugo geliştirme varsayılanlarının
`settings.py` ile aynı kaldığını ve portların yalnızca `127.0.0.1`'e açıldığını denetler.

**Modeller karışmasın (`ml_risk_esik`).** ML puanı, modelin eğitim skorlarının yüzdeliğidir; yani her model kendi eğitim dağılımına göre puanlar.
Model yeniden eğitildiyse `--gun` penceresi iki farklı modelin puanını içerebilir ve yüzdelikler ile aday eşik tablosu anlamsızlaşır.
Hangi modelin skorladığı **kesin olarak** bilinir: her skor, hash zincirine `ml_risk_golge` olarak o anki modelin mührüyle yazılır
(`model` alanı), rapor bu mührü son eğitim kaydının mührüyle karşılaştırır. Farklıysa uyarı "N işlem, zincir kaydına göre son eğitilen
modelden farklı (başka bir modelle) skorlandı" der; aradaki modeller de ayrılır, yani pencerede birden çok eğitim olması sorun değildir.
Zincir kaydı olmayan işlemler (örneğin kayıt yazılamamış) için yalnızca tahmin yapılabilir: tarihi son eğitimden önceyse "büyük olasılıkla
başka bir modelle" denir ve ikisi ayrı sayılır. JSON'da `onceki_model_skoru` (toplam), `onceki_model_kesin` (zincirle kanıtlı olanlar),
`disarida_birakilan` ve `son_egitim` alanları vardır. `--son-modelle` son modelden farklı olanları baştan dışarıda bırakır; zincirde eğitim
kaydı yoksa açık bir hatayla durur. Sınır: bu ayrım zincirin bütünlüğüne dayanır (`log_dogrula` ile doğrulanır); zincirde kaydı olmayan
işlemler yalnızca tarihle ayrılabildiği için eğitim anına yakın işlemlerde tahmin yanılabilir.

**Makine okunur çıktı.** `ml_risk_durum`, `ml_risk_esik` ve `ml_risk_egit --dogrula` için `--json` tek satırlık JSON verir (izleme betiği ya da
zamanlanmış kontrol için). Yalnızca sayılar, durum alanları ve mühür özeti içerir; işlem satırı, hesap adı ya da gerekçe metni içermez.
`--katı` / `--kayma-hata` / `--karisim-hata` ile birlikte kullanılınca JSON yine yazılır ve koşul bozulmuşsa çıkış kodu 1 olur
(`--karisim-hata`: penceredeki skorlardan biri bile başka modelle üretildiyse; zincir kaydı olmayan skorlar kanıtlanmış karışım sayılmaz). Geçersiz modelde
`ml_risk_egit --dogrula --json` önce `{"gecerli": false, "sebep": ...}` yazar, sonra hata verir.

**Command Center'da kural ve ML.** Panelin "Kural ve ML risk skoru" bölümü (menüde "Risk (ML)") son 7 günün skorlanan çekme ve
havalelerini 2×2 sayar: ikisi de işaretledi, yalnız ML, yalnız kural, hiçbiri. Aşağıda "kuralın geçirdiği, ML'nin işaretlediği"
işlemler gerekçesiyle ve son skorlanan işlemler listelenir; fare ile gerekçenin tamamı görünür. "İşaretledi" eşikleri: kural için
`RISK_EK_ONAY_ESIGI` (40), ML için `ML_RISK_ISARET_PUANI` (varsayılan 99; puan eğitimdeki normal işlemlerin yüzdeliği olduğundan
99 = en uç %1). "Güvenlik durumu" kutusundaki "ML model mührü" satırı, model dosyasının zincirdeki son eğitim kaydıyla eşleştiğini
gösterir; model yoksa ya da eşleşmiyorsa uyarı verir. Bölüm ML kapalıyken de görünür ve nasıl açılacağını söyler.

![Command Center: kural ve ML risk skoru](docs/command-center-ml.png)

*Demo verisi, gölge mod. #3-#5: kuralın geçirdiği ama ML'nin işaretlediği art arda hızlı çekimler (kural puanı 0-20, ML 99-100); #6: ikisinin de
işaretlediği 5.000 TL'lik çekim. Demo hesabın birkaç dakikada 5 çekimi sentetik eğitim dağılımına göre sıra dışı olduğu için "yalnız ML" sayısı
yüksektir; bu bir başarı ölçüsü değil, panelin nasıl okunacağının örneğidir.*

- **Soğuk başlangıç:** geçmişi 3 işlemden az hesapta "olağan tutar/saat/terminal" bilinmediği için o özellikler tarafsız değer alır;
  hiç işlemi olmayan hesapta "son işlemden bu yana" da tipik bir süre (1 gün, eğitim medyanına yakın) sayılır. İlk denemede bu süre
  30 gün sayıldığı için yeni demo hesabın ilk çekmesi 69 puan almıştı; düzeltmeden sonra aynı çekme 27 alıyor. Yine de model sentetik
  müşterilerle eğitildiği için puanlar şimdilik kural skoruyla yan yana **bakmak** içindir; gerçek veriyle yeniden eğitim ayrı bir adımdır.

**Dürüst sınırlar:**

- Veri **sentetiktir**; gerçek dolandırıcılık verimiz yok. Saldırıları özelliklerin yakalayacağı biçimde ben yazdım, bu yüzden
  yüksek AUC iyimserdir. Gerçek saldırganlar bu varsayımlara uymaz.
- Kural tabanı basitleştirilmiş bir eşdeğerdir (imkânsız seyahat ve kart imzası yok, `farkli_terminal` bağlamı sınırlı); gerçek
  motoru olduğundan zayıf gösterir. Doğru karşılaştırma, gölge modda gerçek `risk.py` skoruyla yan yana toplanan verilerle yapılır.
- Zor vaka `yavas_kucuk` neredeyse hiç yakalanmıyor; sessiz, alışılmış tutarın hemen üstündeki saldırılar bu özelliklerle ayırt edilemez.
- Geçmişi 3 işlemden az hesaplarda alışılmış değerler bilinmediği için tarafsız özellik değerleri kullanılır (yeni hesabı
  "anormal" saymaz, ama yakalamaz da).
- Model müşteri başına değil, tüm müşteriler üzerinde tek eğitilir; müşteriye özgü alışkanlık özelliklerle (medyan tutar, tipik saat) girer.
- `model.json` mührü bozulmayı (zehirleme, el değişimi) yakalar, modelin doğru olduğunu garanti etmez.
- **Etiket yok:** veritabanından eğitirken geçmişteki her olay "normal" sayılır; içinde gizli dolandırıcılık varsa model onu da normal
  öğrenir. Kalibrasyon raporu da doğru/yanlış alarmı değil yalnızca alarm **hacmini** ve eğitim dağılımından kaymayı gösterir; "bu eşik
  dolandırıcılığı şu kadar yakalar" denemez. Kayma uyarısı tek yönlüdür (çok fazla alarmı yakalar, çok az alarmı yakalamaz).
- Demo ve simülasyon trafiği iki üç düzenli müşteriden oluşur; bunlarla eğitilen model küçük veride fazla hoşgörülü çıkar (denemede
  103 olayla eğitilen modelin sonraki 108 olayda en yüksek puanı 86 oldu, ≥90 eşiğinde %0 işaretlenme, beklenen %10,5). Bu bir
  kalite ölçüsü değil, aracın küçük veride nasıl davrandığının örneğidir; gerçek müşteri verisiyle yeniden eğitim ve eşik seçimi
  hâlâ yapılmadı.

## HTTPS (PIN trafiği)

PIN, Arduino → köprü arası USB'den düz gider (aynı bilgisayar). Köprü → API arası ise ağdan geçebilir; bu yüzden:

- Köprü, **bu bilgisayar dışındaki bir adrese düz HTTP ile bağlanmayı reddeder** (`--guvensiz-http` ile bilerek açılır).
- `DJANGO_HTTPS=1` ise API düz HTTP isteklerini `403` ile reddeder, oturum/CSRF çerezleri `Secure` olur.
- Köprü, geliştirme varsayılanı `KOPRU_API_ANAHTARI` ile **bu bilgisayar dışındaki** bir sunucuya bağlanırsa stderr'e uyarı yazar (bağlantıyı
  engellemez, anahtarı yazmaz): anahtar kodda yazılı olduğu için uzak sunucuda kimlik doğrulama anlamsız kalır.
- `backend/https_sunucu.py` geliştirme için TLS'li sunucu açar (üretimde gunicorn/waitress + Caddy/nginx kullan).

```bat
mkcert -install
mkcert localhost 127.0.0.1 ::1
set DJANGO_HTTPS=1
python https_sunucu.py --sertifika localhost+2.pem --anahtar localhost+2-key.pem

python serial_bridge.py --port COM3 --api https://127.0.0.1:8443 --ca-dosyasi "<mkcert -CAROOT klasörü>\rootCA.pem"
```

**Neden PIN'i Arduino'da hash'lemiyoruz?** 4 haneli PIN'in 10.000 olasılığı var; hash'i ele geçiren herkes saniyeler içinde
PIN'i bulur, üstelik hash'in kendisi "PIN yerine geçen sır" olur (pass-the-hash). Asıl koruma kanalın şifrelenmesi,
sunucuda yavaş hash (Django PBKDF2) ve deneme sınırıdır. Gerçek sistemlerde PIN, güvenli PIN-pad içinde şifrelenir (PIN block) ve HSM ile doğrulanır.

## Arduino olmadan deneme (köprü konsol modu)

```bat
python serial_bridge.py --konsol
```

```
KART|a0a0a001
PIN|a0a0a001|1234                 <- GIRIS|<token>|Ali Yilmaz
ISLEM|<token>|C|600000||anahtar1  <- BEKLE|1|3   (token 120 sn geçerli)
ISLEM|<token>|C|600000||anahtar1  <- BEKLE|1|3   (aynı anahtar: yeni talep açılmaz)
ONAY|1|b0b0b001|1111|E            <- ONAY|1|3|BEKLIYOR
ONAY|1|b0b0b002|2222|E
ONAY|1|b0b0b003|3333|E            <- 3 onay var ama müdür yok: BEKLIYOR, üst rol lazım
ONAY|1|b0b0b005|5555|E            <- UYGULANDI

KASAAC|b0b0b003|3333              <- BEKLE|2|3   (kasa dairesi açma talebi; Cem müdür yrd.)
ONAY|2|b0b0b001|1111|E            ... Ayşe, Burak, Elif onaylar; Cem kendi talebini onaylayamaz,
                                      görevli (Ayşe) talebi başlatamaz (HATA|Bu rol kasa acma talebi baslatamaz)
```

## Terminaller ve imkânsız seyahat

Her köprü kendini `--terminal ATM-01` ile tanıtır (`X-Terminal-Id` başlığı). Terminaller admin panelinde tanımlıdır
(kod, ad, enlem, boylam); tanımsız ya da kapatılmış terminal `403` alır, başlık yoksa `ATM-01` varsayılır.
Terminal kodu **her denetim kaydına** ve `Islem.terminal` alanına yazılır (hash zincirine de girer).

`seed_demo` iki terminal ekler: `ATM-01` (Ankara) ve `ATM-02` (İstanbul), aralarında yaklaşık 350 km var.
Aynı kartı iki terminalde birkaç saniye arayla kullanırsan `imkansiz_seyahat` alarmı çıkar. Birbirine 1 km'den yakın
terminaller aynı şube sayılır. Kasa açma talebini başlatan terminalin röle kilidi açılır, çünkü yalnızca talebi başlatan
terminal onu sorgular.

### Terminal izleme (heartbeat ve arıza vakası)

Firmware 10 saniyede bir `PING` atar. Köprü bunu cevaplamakla kalmaz, arka planda `/api/heartbeat/` ile sunucuya da iletir
(`HELLO` ve terminalden gelen her API isteği de terminali "görüldü" yapar). Sunucu `Terminal.son_gorulme` alanını tutar:

1. `TERMINAL_CEVRIMDISI_SN` (varsayılan 45 sn, yani 4 kaçırılmış nabız) heartbeat gelmezse terminal **çevrimdışı** sayılır.
2. `izleme.tara()` bir **arıza vakası** (`ArizaVakasi`) açar, en az açık vakası olan aktif Görevli'ye atar ve olayı hash zincirine
   (`terminal_cevrimdisi`) yazar. Terminal başına tek açık vaka olabilir (veritabanı kısıtı): tarama tekrarlansa da çift vaka açılmaz.
3. Command Center'da ATM kartında "Çevrimdışı · N sn" rozeti ve İnceleme masasında "Bağlantı arızaları" listesi görünür.
4. Heartbeat geri gelince vaka **otomatik çözülür**, kesinti süresi kaydedilir (`terminal_baglanti_geri`).

![Command Center: çevrimdışı ATM ve arıza vakası](docs/command-center-ariza.png)

Firmware Laboratuvarı'nda **Köprü kesintisi** senaryosu bunu uçtan uca oynatır (köprüyü keser, eşik dolunca vakanın açıldığını, köprü dönünce
çözüldüğünü gösterir). Eşik gerçek saniyedir; denemeyi kısaltmak için `TERMINAL_CEVRIMDISI_SN=10` ile sunucuyu başlat.

![Firmware Laboratuvarı: köprü kesintisi ve arıza vakası](docs/firmware-lab-baglanti.png)

Sunucuda zamanlayıcı yoktur: tarama panel ve laboratuvar sayfası açıldığında, bir de `python manage.py terminal_izle` ile çalışır
(`--surekli --aralik 10` ile döngüde; üretimde servis olarak çalıştır). Hiç heartbeat göndermemiş terminal "bağlantı bilinmiyor" sayılır ve vaka açılmaz.
**Sınırlar:** heartbeat "köprü terminali duyuyor" demektir; röle, okuyucu ya da LCD'nin sağlam olduğunu kanıtlamaz. Ayrı bir teknik servis rolü
yoktur, atama şimdilik Görevli'ye yapılır; vaka çözümü de insan onayı değil, bağlantının geri gelmesidir.

## Kuruş

Klavyede tutar girerken `C` tuşu ondalık noktasıdır (en fazla 2 hane): `1 0 0 C 5` → `100.5` → `100,50 TL`.
Sunucu nokta ve virgülü kabul eder, 3. ondalık haneyi **reddeder** (sessizce yuvarlamaz) ve `1,000.50` gibi
belirsiz binlik ayraçlarını da reddeder. Defter kuruşla dengeli kalır. **Nakit çekmede kuruş yoktur**: ATM yalnızca
banknot verir, çekilen tutar banknotlarla oluşmalıdır (örn. 10 TL'nin katı); kuruş yatırma ve havalede geçerlidir.

## Çevrimdışı davranış

Terminal sunucuya ulaşamazsa (çevrimdışı stand-in modu kapalıyken, varsayılan) **para işlemi yapılmaz** ("Sunucu kapali"). Bu bilinçli bir sınırdır: PIN doğrulayıcıları
ve bakiyeler yalnızca sunucuda durur. Terminale koymak, "PIN'i Arduino'da hash'lemiyoruz" kararıyla çelişirdi ve
çevrimdışı bir çekimi kimse denetleyemezdi.

Bunun yerine köprü **store-and-forward günlük** tutar (`bridge/cevrimdisi_kuyruk.jsonl`):

```mermaid
sequenceDiagram
    participant A as Arduino
    participant K as Köprü
    participant S as Django
    A->>K: KART veya ISLEM
    K-x S: istek (sunucu kapalı)
    K-->>A: HATA, Sunucu kapali
    K->>K: günlüğe yaz: çevrimdışı başladı, istek (PIN, token, tutar yok)
    Note over K,S: sunucu geri gelir
    A->>K: KART
    K->>S: istek
    S-->>K: cevap
    K->>S: günlüğü yükle (benzersiz kimlikli satırlar)
    S->>S: yeni satırları kaydet ve hash zincirine ekle
```

- Köprü sunucuya bağlanamayınca 5 sn boyunca hiç denemeden "kapalı" der (devre kesici), Arduino beklemez.
- Günlüğe yalnızca olay türü, komut adı ve kart UID'si yazılır. **PIN, token ve tutar yazılmaz.**
- Her satırın benzersiz kimliği vardır; yükleme cevabı kaybolup yeniden gönderilse bile sunucuda bir kez kaydedilir.
- Satırdaki zaman **terminalin beyanıdır**: 7 günden eskiyse ya da gelecekteyse `zaman_guvenilir=false` olarak işaretlenir.
- Cevap gecikirse (bağlantı var, yanıt yok) terminal çevrimdışı sayılmaz: istek uygulanmış olabilir, Arduino aynı
  idempotency anahtarıyla tekrar dener.
- Dosya 1000 satırı geçmez (en eskiler atılır).

### Çevrimdışı (stand-in) mod

Gerçek bankalardaki "stand-in processing": ATM sunucuya ulaşamazken, sunucunun **önceden verdiği** küçük bir yetkiyle nakit çeker.
Risk, baştan kabul edilmiş tavanlarla çevrilir. **Varsayılan kapalıdır** (`STANDIN_ACIK=false`); açmak için sunucuda
`STANDIN_ACIK=true`, köprüde `--standin` (ya da `KOPRU_STANDIN=1`) gerekir. İkisinden biri kapalıysa yukarıdaki davranış aynen geçerlidir.

```mermaid
sequenceDiagram
    participant K as Köprü
    participant S as Django
    K->>S: çevrimiçi: belge iste
    S-->>K: belge (süre, limitler, kartlar + imza doğrulayıcıları)
    Note over S: her kart için hesapta limit kadar provizyon (hold) ayrılır
    Note over K: sunucu kesilir
    K->>K: imzalı kart + limit içinde çekme, günlüğe yaz
    Note over K,S: sunucu geri gelir
    K->>S: günlüğü yükle (standin_islem, standin_teslim)
    S->>S: MAC, sayaç ve limitler yeniden doğrulanır, deftere işlenir, müşteriye SMS
```

| Konu | Nasıl |
|---|---|
| Negatif liste | Bloke, iptal (kayıp/çalıntı/yenilenmiş) ve süresi dolmuş kartlar belgeye hiç girmez; ayrıca `/api/standin/negatif/` ile köprü listeyi çevrimiçiyken en az 30 sn'de bir tazeler. Listedeki kart, elindeki belgede olsa bile **çevrimdışı reddedilir** ("Kart yaşam döngüsü" bölümü) |
| Belge | `/api/standin/belge/`; köprü çevrimiçiyken ve günlüğü boşken, ömrünün yarısı geçince yeniler. Varsayılan: 60 dk, işlem başına 500 TL, kart başına 1.000 TL, terminal başına 3.000 TL (`STANDIN_*`) |
| Para güvencesi | Belge verilirken her kartın hesabında limit kadar **provizyon** (`STANDIN` türü) ayrılır; çevrimdışı çekme bu tutardan düşülür, kalan belge bitince serbest kalır. Böylece başka yerde harcanmış paranın çevrimdışı çekilmesi bakiyeyle sınırlanır |
| Kart doğrulama | Belgede kart anahtarı **yoktur**; her kart için bir sonraki 6 sayacın SHA-256 doğrulayıcısı vardır. Sayaç tek kullanımlıktır (bir imza = bir çekme). Çalınan belge/dosya doğrulayıcıdan imza üretemez |
| PIN | Çevrimdışıyken **doğrulanamaz** (doğrulayıcı yalnızca sunucuda); girilir ama denetlenmez. Bu yüzden yalnızca imzalı (klonlanamaz) kart ve düşük limit geçerlidir. Gerçek çözüm EMV'deki çevrimdışı PIN (çipli kart) |
| Yapılabilenler | Yalnızca nakit çekme, 10 TL'nin katı. Bakiye sorgusu, havale, PIN değiştirme, onay ve kasa açma çevrimdışı yoktur |
| Günlük | `standin_islem` (belge, kart, tutar, sayaç, MAC) ve `standin_teslim`; PIN ve token yazılmaz. Sunucu dönünce günlük boşalır, köprü sunucudaki sayacın geride kalmaması için önce yükler |
| Yüklemede doğrulama | Sunucu MAC'i ve sayacı yeniden doğrular, belge/terminal eşleşmesine bakar. **Geçersiz imza ya da tekrarlanan sayaç: `REDDEDILDI`, borçlandırılmaz**, güvenlik olayı olarak zincire yazılır |
| Limit aşımı, süre dışı, iptal | Para zaten verildiği için borçlandırılır ama `uyarilar` alır ve müdür yardımcısı ve üstüne bildirilir |
| Bakiye/banknot yetmezse | `RISK_USTLENILDI`: para verildi ama borçlandırılamadı; hesap eksiye düşmez, kayıp zarar hesabına yazılır ("Ücret (komisyon) ve zarar hesabı"), yöneticilere bildirilir (`python manage.py standin liste --risk`) |
| Teslim | Normal teslim akışı işler: para alınmadıysa ters kayıt, eksik verildiyse fark iadesi. Teslim sonucu hiç gelmezse çekme `BELIRSIZ` olur ve operatör sayımına (`nakit_coz`) kalır |

```powershell
python manage.py standin liste [--risk]
python manage.py standin iptal 3fa9c2b1 --yapan "Ayse Gorevli" --neden "Terminal calindi"
python bridge/serial_bridge.py --port COM3 --standin
```

`iptal`, çalıntı bir terminalin belgesini kapatır ve ayrılan limitleri serbest bırakır. Belge ve sayaç durumu `bridge/standin_belge.json`
dosyasındadır (git'e girmez).

**Dürüst sınırlar:**
- Çevrimdışı bir çekmede PIN denetlenmediği için, **imzalı kartı çalan biri** belge süresince en fazla kart limiti (varsayılan 1.000 TL)
  kadar çekebilir. Kart iptal edildikten sonra negatif listeyi **hiç alamamış** (sunucuya iptalden beri ulaşamamış) bir terminal bunu
  bilemez; bu çekme yüklenince `iptal_edilmis_kart`/`bloke_sonrasi_islem` uyarısıyla yöneticilere bildirilir, risk o tavanla sınırlıdır.
- İki terminal aynı kartla çevrimdışı harcayabilir: her belge kendi provizyonunu ayırdığı için toplam yine de hesabın bakiyesini aşamaz,
  ama ikinci belge verilirken kullanılabilir tutar düştüğü için ikinci terminal daha küçük limit alır.
- Terminalin saati güvenilmez: belge süresi dışında yapıldığı görünen işlem `sure_disi` uyarısı alır.
- Gerçek donanımda denenmedi; firmware değişmez (köprü aynı protokolle `TAMAM|Cevrimdisi|yerelNo|` döner, ekranda "Bak: Cevrimdisi" görünür).
  Simülatörde "sunucuyu kes" düğmesi yoktur; uçtan uca davranış testlerle doğrulanır.
- Provizyon sayısı kartla orantılıdır (`STANDIN_AZAMI_KART`, varsayılan 25 kart): gerçek bir bankada bu, pozitif/negatif liste mantığıyla yapılırdı.
  Negatif liste yalnızca imzalı okutma yapmış kartları kapsar (stand-in'e girebilecek olanlar).

## Bildirimler

| Olay | Kime | Kanal |
|---|---|---|
| Onay talebi açıldı (çekme/havale ya da kasa açma) | Aktif yetkililer, **talebi başlatan hariç** | e-posta + SMS |
| Kasa dairesi açıldı | Müdür yardımcısı ve üstü | e-posta + SMS |
| Yüksek ciddiyetli anomali (`anomali_tara --bildir`) | Müdür yardımcısı ve üstü, aynı bulgu 6 saatte bir | e-posta + SMS |

- E-posta Django'nun e-posta altyapısıyla gider; varsayılan olarak **konsola yazar**. Gerçek SMTP için
  `DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` ve `EMAIL_HOST` gibi ayarları ver.
- **SMS gerçek değildir**: kayıt `SMS (simülasyon)` olarak tutulur ve loga yazılır; gerçek bir sağlayıcı bağlı değil.
- Yetkililerin e-posta ve telefonu admin panelinde (`Personel`) girilir. Demo adresleri `.example` uzantılıdır, gerçek değildir.
- Bildirim hatası **işlemi bozmaz**: hata `Bildirim` tablosuna `BASARISIZ` olarak yazılır. Bildirimler işlem
  commit edildikten sonra gönderilir. Panelde "Son bildirimler" bölümü var.
- Bloke ya da pasif yetkililere bildirim gitmez.
- **Müşteri işlem SMS'i:** uygulanan çekme, yatırma ve havale için hesap sahibinin kendi telefonuna (havalede alıcıya da)
  SMS gider: maskeli hesap no (`10**01`), tutar ve **kullanılabilir bakiye**. Onay bekleyen işlem onaylanınca gider; reddedilen
  ya da başarısız işlemde gitmez. PIN ve kart UID'si asla yazılmaz. `ISLEM_SMS_ACIK=false` kapatır, `ISLEM_SMS_ESIGI=500`
  yalnızca 500 TL ve üstünü bildirir. Telefonu olmayan müşteriye ya da sağlayıcı hatasında işlem yine tamamlanır.

## Politika değişikliği: maker-checker

Onay politikası (hangi tutarda kaç onay) sistemin en kritik ayarıdır; tek kişi "50.000 TL'ye kadar onaysız" yazarsa
bütün N-of-M düzeni boşa gider. Bu yüzden **Politika tablosu admin panelinde salt okunurdur** (ekleme, değiştirme ve
silme kapalı). Değişiklik yalnızca "Politika değişikliği talepleri" ile yapılır:

```mermaid
sequenceDiagram
    actor M as Talep eden (maker)
    participant S as Sistem
    actor C1 as Onaylayan 1
    actor C2 as Onaylayan 2
    M->>S: Talep aç (gerekçe zorunlu)
    S->>S: Korkulukları kontrol et
    S-->>C1: E-posta bildirimi
    C1->>S: Onayla
    C2->>S: Onayla
    S->>S: Değişikliği uygula, yeni politika görüntüsünü hash zincirine yaz
```

- Talep eden kendi talebini **onaylayamaz**, aynı kullanıcı iki kez sayılmaz, herhangi bir onaylayan reddedebilir,
  talep 24 saat içinde onaylanmazsa düşer. Aynı politika için aynı anda tek bekleyen talep olabilir.
- Yetki Django izinleriyle verilir: `politika_talep_et` (maker) ve `politika_onayla` (checker). `seed_demo` iki grup
  ve üç demo kullanıcı kurar (1 talep eden + 2 onaylayan). Gereken onay sayısı `POLITIKA_DEGISIKLIK_ONAY` (varsayılan 2).
- Aralıkta yalnızca **alt limit** girilir; üst limit bir sonraki aralığın alt limitinden türetilir, böylece boşluk ve
  çakışma olamaz. Yeni eşik eklemek bir aralığı böler, silmek öncekini uzatır.

**Korkuluklar (onaylansa bile aşılamaz, panelden değişmez, `settings.py`'dedir):**

| Kural | Neden |
|---|---|
| Onaysız (0 onay) aralık en fazla `POLITIKA_ONAYSIZ_AZAMI_TUTAR` (10.000 TL) olabilir | Büyük işlemi onaysız bırakmak engellenir |
| Tutar arttıkça gereken onay sayısı ve rol azalamaz | "Daha büyük tutar, daha az kontrol" olamaz |
| En üst aralık en az `POLITIKA_EN_UST_ARALIK_MIN_ONAY` (2) onay ister | En büyük işlem tek imzayla geçemez |
| İlk aralık 0'dan başlar, alt limitler tekil, onay ≤ `POLITIKA_MAKS_ONAY` | Kapsama ve tutarlılık |

**Onaysız değişikliği yakalamak (bütünlük):** Her onaylı değişiklikte politika tablosunun özeti (SHA-256) hash zincirine
yazılır. Tablo bu "onaylı görüntü"den farklıysa (ör. veritabanına doğrudan müdahale) sistem **kapalı kalır**: her
çekme/havale en sıkı kuralla (3 onay, müdür) istenir, `politika_butunluk_ihlali` loga yazılır (saatte bir) ve
`gun_sonu_mutabakat` hata verir. Tablo onaysız değiştirilmişken yeni bir politika talebi de uygulanmaz.
`politika_goruntu_al` ilk kurulumda başlangıç görüntüsünü yazar; tablo farklıyken meşrulaştırmayı reddeder, bilerek
yapılacaksa `--zorla` ister ve denetim kaydına işlenir.

Dürüst sınırlar: Maker-checker, kullanıcı yönetimi kadar güvenlidir. Bir superuser ek kullanıcı oluşturup kendi talebini
başka hesapla onaylayabilir; gerçek sistemde kullanıcı ve yetki yönetimi de aynı şekilde onaya bağlı olurdu. Tek talep,
geçerli bir politika kümesi bırakmak zorundadır (ara geçersiz durum yok). Kasa açma kuralı (`KASA_ACMA_*`) ve
korkuluk eşikleri ayarlardadır, yani değişiklikleri kod incelemesinden geçer.

## Ters kayıt ve para teslimi

Nakit çekmede "UYGULANDI" paranın müşteriye ulaştığı anlamına gelmez. Bu yüzden her çekme `teslim=BEKLIYOR` ile başlar ve
**teslim bildirimi** bekler:

```mermaid
sequenceDiagram
    participant T as Terminal
    participant S as Django
    S-->>T: UYGULANDI (nakit çekme)
    T->>T: LED yanar, 8 sn içinde A tuşu bekler
    alt A basıldı
        T->>S: TESLIM islemId A
        S->>S: teslim = ALINDI
    else basılmadı ya da dağıtıcı arızası
        T->>S: TESLIM islemId H
        S->>S: ters kayıt: müşteri alacak, kasa borç
        S-->>T: GERI (işlem iptal)
    end
```

- **Orijinal defter satırlarına dokunulmaz.** Geri alma, yeni bir `TERS_KAYIT` işleminin ters borç/alacak satırlarıdır
  (çekmede: müşteri **alacak**, kasa **borç**). Bir çekme en fazla bir kez ters kaydedilir (veritabanı kısıtı).
- Teslimi yalnızca **işlemi başlatan terminal**, işlemden sonra `TESLIM_PENCERESI_SN` (120 sn) içinde bildirebilir.
  Aynı bildirim tekrarlanırsa aynı sonuç döner (ağ kopması güvenli). Bildirilen sonuçla çelişen ikinci bildirim reddedilir.
- Otomatik ters kayıt yalnızca **nakit çekme** içindir (teslim edilmedi). Havale ve yatırma kendiliğinden geri alınmaz;
  yanlış havale ya da müşteri itirazı için **elle ters kayıt** vardır (aşağıda, dört göz onayıyla).
- Ters kaydedilen çekme günlük limiti tüketmez; aynı idempotency anahtarıyla yeniden gelen istek "başarılı" döndürmez.
- Ters kayıtlar müdür yardımcısı ve üstüne bildirilir. `gun_sonu_mutabakat` her ters kaydın uygulanmış bir çekmeyi
  (aynı hesap, aynı tutar) geri aldığını ve geri alınmış her çekmenin tam bir ters kaydı olduğunu doğrular; teslimi
  10 dk'dan uzun süredir bildirilmeyen çekmeleri uyarı olarak listeler. Anomali tarayıcı da bunları (`teslim_belirsiz`,
  `cok_ters_kayit`) işaretler.
- **Simülasyon notu:** Gerçek ATM'de "para alındı" bilgisini dağıtıcının sensörü verir. Burada A tuşu o sensörü taklit
  eder; bu yüzden bir müşteri parayı alıp tuşa basmayarak iade alabilirdi. Gerçek bir sensörde bu mümkün olmaz.
- Terminal hiç bildirmediyse (bağlantı koptu) teslim **otomatik iade edilmez**; `BELIRSIZ` olur ve yalnızca operatör
  sayımıyla (`nakit_coz`, yapan ve gerekçe hash zincirine yazılır) sonuçlanır. Ayrıntılar: "Banknot stoğu ve para dağıtımı".

## Elle ters kayıt (dört göz)

Gerçek bankalarda yanlış hesaba giden havale ya da müşterinin itiraz ettiği işlem, kayıt silinerek değil **ters kayıtla**
düzeltilir. Burada da öyle: `ELLE_TERS_KAYIT` yönetim talebi, uygulanmış bir **havale veya yatırmayı** ters kaydeder.

```powershell
python manage.py ters_kayit_talep 123 --neden HATALI_ISLEM --talep-eden yonetim_talep --gerekce "Müşteri yanlış hesaba gönderdiğini bildirdi"
```

- Komut yalnızca talep açar, hiçbir bakiyeyi değiştirmez. Nedenler: `HATALI_ISLEM`, `MUSTERI_ITIRAZI`, `CIFT_ISLEM`.
- Onay: 2 kişi; tutar `ELLE_TERS_KAYIT_BUYUK_TUTAR` (50.000 TL) ve üstündeyse 3. Talep eden kendi talebini onaylayamaz.
- Son onayda yeni bir `TERS_KAYIT` işlemi ve ters defter satırları yazılır; **orijinal satırlara dokunulmaz**. Bakiye
  orijinal yönün tersine döner: havalede alıcıdan göndericiye, yatırmada hesaptan kasaya.
- Para çıkacak hesapta yeterli bakiye yoksa (alıcı parayı harcamış) ters kayıt **uygulanmaz**, bakiye negatife düşmez;
  talep başarısız olur ve sebep hash zincirine yazılır. Böyle durumda iade, banka dışı bir süreçtir.
- Nakit çekme bu yolla geri alınmaz; onun yolu teslim akışıdır (`teslim_bildir`, `nakit_coz`).
- Zincir olayı `ters_kayit` `manuel: true`, yapanı, gerekçeyi ve onaylayanları taşır. Mutabakat, elle ters kaydı yalnızca
  aynı hesap + aynı tutar + tanınan neden varsa geçerli sayar. Dekont (`dekont ID`) ters kayıt için de çalışır ve
  müşteriye "dört göz onayıyla elle ters kaydedildi" bildirimi gider.

## İtiraz (dispute) vakası

Mevcut parçaları (elle ters kayıt, nakit çözümü, kart blokajı, SMS) tek bir iş akışına bağlar. Vaka **defter satırı yazmaz**; para yalnızca
ilgili dört göz talebi uygulanınca oynar.

```mermaid
stateDiagram-v2
    [*] --> ACIK: itiraz ac
    ACIK --> INCELEMEDE: incele
    ACIK --> IPTAL: müşteri vazgeçti
    INCELEMEDE --> IPTAL: müşteri vazgeçti
    INCELEMEDE --> RED: karar RED (gerekçe + SMS)
    INCELEMEDE --> TERS_BEKLIYOR: karar KABUL (dört göz iade talebi açılır)
    TERS_BEKLIYOR --> KABUL: talep uygulandı (iade yazıldı, SMS)
    TERS_BEKLIYOR --> INCELEMEDE: talep reddedildi, düştü ya da uygulanamadı
```

```powershell
python manage.py itiraz ac 123 --neden YETKISIZ --acan "Ali (telefon)" --aciklama "Bu havaleyi ben yapmadim" --karti-blokele
python manage.py itiraz incele 4 --analist "Deniz Analist" --notu "Terminal kaydi ve kart imzasi incelendi"
python manage.py itiraz karar 4 --sonuc KABUL --analist "Deniz Analist" --gerekce "Kayitlar musteriyi dogruluyor" --talep-eden yonetim_talep
python manage.py itiraz karar 4 --sonuc RED --analist "Deniz Analist" --gerekce "Islem musterinin kendi kartiyla yapilmis"
python manage.py itiraz iptal 4 --yapan "Ayse Gorevli" --neden "Musteri vazgecti"
python manage.py itiraz liste
python manage.py itiraz gecikenler
```

- **Açma:** yalnızca uygulanmış çekme/yatırma/havale, işlemden en çok `ITIRAZ_GUN` (varsayılan 120) gün sonra, zaten ters kaydedilmemiş olmalı;
  bir işlem için aynı anda tek açık vaka olabilir (veritabanı kısıtı da engeller). Nedenler: `YETKISIZ`, `HATALI_TUTAR`, `CIFT_ISLEM`,
  `PARA_VERILMEDI`, `DIGER`. Vaka no `IT-000012`; müşterinin telefonuna vaka no ve hedef sonuç tarihi (`ITIRAZ_SLA_GUN`, varsayılan 30 gün)
  gider, yetkililere bilgi düşer. `--karti-blokele`, **yetkisiz işlem** itirazında işlemi yapan kartı geçici bloke eder ("Kart yaşam döngüsü").
- **İnceleme ve karar:** analist vakayı üstlenir (notlar zaman damgalı birikir); karar için önce incelemeye alınmalıdır. **RED** gerekçe ister
  (en az 10 karakter); gerekçe ve iç notlar müşteriye SMS'le gitmez.
- **KABUL para vermez, iade talebi açar:** havale/yatırma için `ELLE_TERS_KAYIT` (neden `MUSTERI_ITIRAZI`, 2 onay; büyük tutarda 3), teslimi
  belirsiz nakit çekme için `NAKIT_COZ` (`VERILMEDI`, 2 onay). Talebi açan yönetim kullanıcısı `--talep-eden`'dir; onaylayanlar başkalarıdır.
  Talep uygulanınca vaka `KABUL` olur ve iade işlemine bağlanır. Talep reddedilir, süresi dolar, geri çekilir ya da uygulanamazsa (örn. alıcı
  parayı harcadı: bakiye negatife düşmez) vaka **incelemeye döner**, yönetime bilgi gider ve analist yeniden karar verir.
- **Nakit çekme sınırı:** teslimi sonuçlanmış (`ALINDI`) çekmenin nakdi ATM'den fiilen çıkmıştır; ledger'dan geri yazılamaz. Böyle bir itiraz
  **kabul edilemez**, yalnızca reddedilebilir (ATM kaset sayımı ve teslim kaydı gerekir).
- Her adım (`itiraz_acildi`, `itiraz_incelemede`, `itiraz_reddedildi`, `itiraz_kabul_edildi`, `itiraz_kapandi`, `itiraz_iade_sonuclanmadi`,
  `itiraz_iptal`) hash zincirine yazılır. Admin'de vakalar salt okunurdur; `itiraz gecikenler` hedef tarihi aşanları gösterir.

## Ön provizyon (hold) ve kullanılabilir bakiye

Gerçek sistemlerde "bakiye" ile "harcanabilir tutar" aynı şey değildir: otel, akaryakıt ya da bekleyen işlemler parayı
**bakiyeden düşmeden** ayırır. Burada da öyle:

    kullanılabilir bakiye = bakiye − aktif provizyonlar

Provizyon defterde satır üretmez, bakiye ve mutabakat **değişmez**; yalnızca çekme/havale kontrolleri (`bakiye_sorgula`
dahil) kullanılabilir tutara bakar. İki türü vardır:

- **Onay bekleyen işlem (otomatik):** 60.000 TL'lik bir çekme onay beklerken, müşteri aynı parayı başka bir havalede
  harcayamaz (aksi halde onaylandığı anda bakiye yetmezdi). Onayda işlem uygulanırken provizyon `TAHSIL` olur (para iki kez
  düşmez), red ya da süre aşımında `SERBEST`/`SURESI_DOLDU` olur. Elle kapatılamaz.
- **Elle açılan:** açıklamalı ve süreli (varsayılan `PROVIZYON_GUN=7`, en çok 90 gün). Tahsil edilirken ayrılan tutarı
  aşmayan bir **havale** yazılır, kalan serbest kalır; ya da serbest bırakılır, ya da süresi dolar.

```powershell
python manage.py provizyon ac 100001 2500 --yapan "Ayse Gorevli" --aciklama "Otel on provizyonu" --gun 3
python manage.py provizyon tahsil 1 --hedef 100002 --tutar 2100 --yapan "Ayse Gorevli"
python manage.py provizyon serbest 1 --yapan "Ayse Gorevli" --neden "Rezervasyon iptal"
python manage.py provizyon liste --hesap 100001
```

- Her adım hash zincirine yazılır (`provizyon_acildi`, `provizyon_tahsil`, `provizyon_serbest`, `provizyon_suresi_doldu`,
  `provizyon_islem_uygulandi`); kullanılabilirden fazla ayrılamaz, reddi de zincire yazılır.
- Süresi dolan provizyonlar, süresi dolan onay talepleriyle aynı periyodik işte (`suresi_dolanlari_kapat`) kapanır.
- Yatırma provizyondan etkilenmez. Yönetimin elle ters kaydı (`ELLE_TERS_KAYIT`) ham bakiyeye bakar; provizyon sahibini
  korumak değil, bankanın düzeltme yetkisidir.
- Müşteriye provizyon açılınca da SMS gider ("Bildirimler" bölümü). Panelde "Provizyonlar" salt okunurdur.

## Banknot stoğu ve para dağıtımı

Para çekerken tutarın bakiyeye yetmesi yetmez, **eldeki banknotlarla verilebilmesi** gerekir. Her terminalin kasetleri
(`Kaset`: 200 / 100 / 50 / 20 TL, ayar `BANKNOT_NOMINALLERI`) ayrı tutulur:

| Alan | Anlamı |
|---|---|
| `adet` | kasette duran banknot (rezerve edilenler dahil) |
| `rezerve` | planlanmış ama teslim sonucu henüz gelmemiş banknot; **kullanılabilir = adet − rezerve** |
| `iade_kutusu` | geri çekilen ya da sıkışan banknot; kasete geri konmaz, teknik servis sayar |

**Çekim akışı** (2.000 TL örneği):

1. Tutar 10 TL'nin katı olmalı (ayarlardaki banknotların ortak böleni) ve bu banknotlarla oluşmalı (10 ve 30 TL verilemez).
2. Tutar, kasetlerdeki **gerçek stokla en az banknotla** bölünür: bol stokta `200x10`; 200'lükler az ise `200x5+100x10`.
   Stok yetmezse çekim reddedilir (`ATM'de bu tutar için banknot yok`), para hiç hareket etmez.
3. Plan **rezerve edilir** (iki eşzamanlı çekim aynı banknotu sayamaz). Onay isteyen çekimde stok önce kontrol edilir,
   asıl rezervasyon onay anında yapılır; bu arada stok bitmişse işlem `BASARISIZ` olur ve defter hiç değişmez.
4. Dağıtım planı işleme yazılır (`Islem.dagitim_plani`) ve terminale `TAMAM|bakiye|islemId|200x10` ile gider.
5. Terminal sonucu bildirir; stok buna göre kapanır:

| Olay | Terminal bildirimi | Bakiye | Banknotlar | Dağıtıcı |
|---|---|---|---|---|
| Para alındı | `TESLIM\|id\|A` | düşük kalır | kasetten düşer | açık |
| Müşteri almadı (geri çekildi) | `H` | tam iade (ters kayıt) | iade kutusuna | açık |
| **Para sıkıştı** (hiç verilmedi) | `S` | tam iade | iade kutusuna | **kapanır** |
| **Eksik verildi** (örn. 9/10 banknot) | `K\|200x9` | **yalnızca fark** iade | verilenler düşer, kalan iade kutusuna | **kapanır** |
| **Bağlantı koptu** (sonuç gelmedi) | yok | **dokunulmaz** | rezerve kalır | açık |

**Sıkışma ve eksik verme:** Dağıtıcı kapanır (başka müşteri aynı arızaya uğramasın), müdür yardımcısı ve üstüne bildirim
gider, anomali tarayıcı `dagitici_arizasi` bulgusu üretir. Eksik vermede yalnızca fark ters kaydedilir (`iade_tutari`),
günlük limite de yalnızca fiilen verilen kısım sayılır. Teknik servis kasetleri sayar ve açar:

```bat
python manage.py nakit_durumu
python manage.py kaset_doldur --terminal ATM-01 --nominal 200 --adet 3000 --yapan "Ali Teknisyen" --iade-kutusunu-bosalt
python manage.py dagitici_ac --terminal ATM-01 --yapan "Ali Teknisyen" --neden "Rulo degistirildi"
```

**Bağlantı koparsa üç farklı an vardır:**

- *İstek sunucuya ulaşmadan ya da cevap dönmeden:* terminal **aynı idempotency anahtarıyla** yeniden dener; sunucu aynı
  sonucu (aynı plan dahil) verir, para ve banknot bir kez düşer.
- *Para verildi ama sonuç bildirilemedi:* `TESLIM_PENCERESI_SN` (120 sn) içinde bildirim gelmezse teslim **`BELIRSIZ`** olur.
  Para **otomatik iade edilmez**: müşteri parayı almış olabilir, iade çift ödeme olurdu. Banknotlar rezerve kalır, anomali
  uyarısı çıkar. Geç gelen **"para alındı"** bildirimi güvenle kabul edilir (hiçbir parayı geri vermez); iade gerektiren
  geç bildirimler reddedilir.
- *Operatör çözümü (dört göz):* Teknisyen kasetleri sayar ve bir **`NAKIT_COZ` yönetim talebi** açar; başka bir yönetim
  kullanıcısı onaylayınca sonuç uygulanır. Talep açmak hiçbir şeyi değiştirmez, kimse kendi talebini onaylayamaz. Para
  müşteriye geri yazılan sonuçlar daha ağır sayılır: `VERILDI` 1 onay, `VERILMEDI`/`KISMI` (iade) 2 onay
  (`YONETIM_ONAY_SAYILARI`). Talepten sonra çekmenin durumu değişirse (ör. geç gelen "para alındı") talep **uygulanmaz**
  (`BASARISIZ`), böylece çifte işlem olmaz. Hash zincirine talep eden, onaylayanlar ve gerekçe yazılır:

```bat
python manage.py nakit_coz --islem 12 --sonuc VERILMEDI --talep-eden yonetim_talep --gerekce "Kaset sayimi: banknotlar yerinde"
python manage.py nakit_coz --islem 14 --sonuc KISMI --verilen 200x8 --talep-eden yonetim_talep --gerekce "2 banknot eksik"
```

  Talepler admin → Yönetim talepleri ekranından da açılır (tür "Belirsiz nakit teslimini sonuçlandır"; hedef = işlem no,
  yeni değer = `VERILDI`/`VERILMEDI`/`KISMI`). Tek kişilik yol (`nakit_coz --dogrudan --yapan ... --neden ...`) yalnızca
  `NAKIT_COZ_TEK_KISI` açıkken çalışır (varsayılan `DEBUG`); simülatörün operatör düğmeleri de bu geliştirme yolunu kullanır.

**Defter ve denetim:** `gun_sonu_mutabakat` artık eksik vermedeki kısmi ters kaydı da doğrular ve **kaset rezervlerini**
açık dağıtımların toplamıyla karşılaştırır (sızan ya da iki kez kapatılan rezervasyon fark olarak çıkar).
Anomali tarayıcı ayrıca düşük banknot stoğunu (`dusuk_banknot_stogu`, eşik `KASET_UYARI_ESIGI`) ve kapanan dağıtıcıyı bildirir.

**Simülatörde deneme:** Sol tarafta **Para dağıtıcı** paneli kasetleri ve son planı gösterir. "Arıza" seçicisi bir sonraki çekim
için sıkışma, eksik verme, bağlantı kopması ya da yanıt kaybını (işlem sunucuda yapılır ama cevap kaybolur, terminal aynı
anahtarla yeniden dener) oynatır. Belirsiz teslimler şeritte görünür ve oradan operatör çözümü verilir (Verildi / Verilmedi / Kısmi; kısmide fiilen verilen banknotlar `200x3` biçiminde sorulur).

**Sınırlar (dürüstçe):** Gerçek dağıtıcının sayaç/sensör bilgisi simüle edilir; sunucu eksik verme bildirimine güvenir ve
bunu denetim kaydına ve kaset sayımına (mutabakat) bırakır. Operatör çözümü dört gözlüdür (`NAKIT_COZ` yönetim talebi);
yalnızca simülatör ve `NAKIT_COZ_TEK_KISI` açıkken tek kişilik yol vardır. Arduino donanımında dağıtıcı olmadığı için firmware yalnızca
`A`/`H` bildirir (para sıkışması ve eksik verme simülatörde oynatılır).

## RBAC: roller ve yetkiler

İki düzlem var ve ikisinde de "kim neyi yapabilir" tek yerde, kodda yazılıdır (`rbac.py`).

**1. Terminal (kart) düzlemi: yetkililerin rolleri**

| Yetki | Görevli | Müdür yrd. | Müdür |
|---|:---:|:---:|:---:|
| Çekme/havale talebini onaylama (`ISLEM_ONAYLA`) | ✓ | ✓ | ✓ |
| Kasa açma talebini onaylama (`KASA_AC_ONAYLA`) | ✓ | ✓ | ✓ |
| Kasa açma talebi **başlatma** (`KASA_AC_BASLAT`) | | ✓ | ✓ |

Rol seviyesi hâlâ onay politikasında ("en az biri müdür") kullanılır; yetki matrisi ise eylemlere bakar. Yetkisi olmayan
rolün isteği `rol_yetersiz` ile reddedilir ve `rbac_reddi` olarak loga yazılır.

**2. Yönetim (admin) düzlemi: Django grupları**

| Grup | Ne yapabilir |
|---|---|
| Politika Talep Eden / Politika Onaylayan | Onay politikasında değişiklik talep eder / onaylar |
| Yönetim Talep Eden / Yönetim Onaylayan | Hassas yönetim işlemlerini (aşağıda) talep eder / onaylar |
| Denetçi | Her şeyi **okur**, hiçbir şeyi değiştiremez |

- Gruplar ve izinleri **koddadır** (`YONETIM_GRUPLARI`); `python manage.py rbac_kur` bunları admin'e uygular (idempotent,
  bilinmeyen izin kodunda hata verir). Elle yapılan grup değişiklikleri `rbac_denetimi` ile yakalanır.
- **Görev ayrımı (SoD):** Aynı kişi hem talep eden hem onaylayan olamaz (`politika_talep_et` ↔ `politika_onayla`,
  `yonetim_talep_et` ↔ `yonetim_onayla`), denetçi hiçbir yazma iznine sahip olamaz.
  `python manage.py rbac_denetimi` bunları denetler, ihlalde çıkış kodu 1 verir; superuser sayısını da uyarı olarak yazar
  (superuser her izne sahiptir, günlük işlerde kullanma).

## Web girişi (Panel, Yönetim, simülatör)

Django'nun hazır admin girişi parola tahminine sınır koymaz; bu yüzden kendi giriş sayfamız vardır (`/giris/`,
`banka/webgiris.py`). `/admin/login/` da buraya yönlendirilir, yani kilidi aşan bir yan kapı yoktur.

- **Hatalı deneme sınırı:** kullanıcı adı başına `GIRIS_MAKS_HATA` (5) ve IP başına `GIRIS_MAKS_HATA_IP` (20) hata,
  `GIRIS_KILIT_SN` (10 dk) içinde. Sınır aşılınca **doğru parola bile reddedilir** (HTTP 429). Başarılı giriş o kullanıcının
  sayacını sıfırlar. IP sınırı, farklı adlarla yapılan taramayı keser.
- **Sayaç hash zincirinden okunur:** hatalı/başarılı giriş, çıkış ve parola değişikliği zincire yazılır (parola asla
  yazılmaz). Sayaç süreçler arasında ortaktır, yeniden başlatmayla sıfırlanmaz ve silinemez. Kilitliyken gelen istekler
  zincire **yazılmaz**, saldırgan logu şişiremez.
- **Kullanıcı adı sızmaz:** olmayan kullanıcı ve yanlış parola aynı mesajı verir.
- **Oturum:** boşta `OTURUM_ZAMAN_ASIMI_SN` (30 dk) sonra kapanır, tarayıcı kapanınca düşer. Çıkış yalnızca POST.
  Girişten sonra oturum anahtarı yenilenir. `next` yalnızca bu siteye yönlendirir (açık yönlendirme yok). Yetkisi olmayan
  kullanıcı yönlendirme döngüsüne girmez, 403 alır.
- **Parola değiştirme** (`/sifre-degistir/`): en az 10 karakter, yalnızca rakam olmaz, yaygın parola olmaz, kullanıcı
  adına benzemez. Değişince bu oturum açık kalır, diğerleri düşer.
- **Dürüst sınırlar:** IP olarak yalnızca `REMOTE_ADDR` kullanılır; ters vekilin arkasında bu vekilin adresi olur ve IP
  sınırı herkesi birden etkiler (vekil kullanılacaksa uyarlanmalı). Kilit, kullanıcı adını bilen birinin o kullanıcıyı
  10 dakikalığına dışarıda bırakmasına izin verir (klasik takas). İkinci faktör yoktur.

## Hassas yönetim işlemleri (maker-checker)

N-of-M onayın güvencesi, onaylayanların kim olduğuna bağlıdır. Yönetici tek başına sahte bir yetkili ekleyebilir, PIN'ini
sıfırlayıp onay verebilir, bloke kartı açabilir ya da limiti yükseltebilirse bütün düzen boşa gider. Bu yüzden aşağıdaki
işlemler admin'den **doğrudan yapılamaz** (ilgili alanlar salt okunur, ekleme/silme kapalı); "Yönetim talepleri" ile
yapılır: bir kullanıcı talep açar, işlemin ağırlığına göre BAŞKA kullanıcılar onaylar, son onayda uygulanır.

| İşlem | Onay sayısı | Korkuluk |
|---|---|---|
| Yetkili ekle | 2 (müdür ise 3) | Kart UID tekil, telefon zorunlu (ilk PIN oraya gider) |
| Yetkili rolünü değiştir | yükseltme 2 (müdür yapma 3), düşürme 1 | En az 4 aktif yetkili ve en az 1 aktif müdür kalmalı |
| Yetkiliyi aktif/pasif yap | aktif etme 2, pasif etme 1 | Aynı asgari küme kuralı |
| Yetkili PIN'ini sıfırla | 2 | Telefon kayıtlı olmalı |
| Bloke kaldır | yetkili 2, müşteri kartı 1 | Hedef gerçekten bloke olmalı |
| Günlük limit değiştir | artırma 2, azaltma 1 | 0 < limit ≤ `HESAP_GUNLUK_LIMIT_AZAMI` (5.000.000 TL) |
| Terminal aç/kapat | açma 2, kapatma 1 | — |
| Müşteriye kart tanımla | 2 | Kart UID tekil, hesap başına en fazla 3 kart, müşterinin telefonu kayıtlı olmalı |
| Müşteri kartının PIN'ini sıfırla | 2 | Müşterinin telefonu kayıtlı olmalı |
| Müşteri telefonunu değiştir | 2 | Onaylayıcı yeni numarayı tam, eskisini maskeli görür |
| Belirsiz nakit teslimini sonuçlandır | verildi 1, iade (verilmedi/kısmi) 2 | Teslim gerçekten belirsiz olmalı; onay anında yeniden doğrulanır, durum değiştiyse uygulanmaz |
| Havale/yatırmayı elle ters kaydet | 2 (`ELLE_TERS_KAYIT_BUYUK_TUTAR` ve üstü 3) | Yalnızca uygulanmış havale/yatırma, bir kez; para çıkacak hesapta bakiye yoksa uygulanmaz |

Koruyucu yönler (rol düşürme, pasif yapma, limit azaltma, terminal kapatma) az onay, genişletici yönler çok onay ister.
Onay sayıları `YONETIM_ONAY_SAYILARI` ayarındadır.

- Politika değişikliğindeki kuralların aynısı geçerlidir: talep eden kendi talebini onaylayamaz, aynı kullanıcı iki kez
  sayılmaz, herhangi bir onaylayan reddedebilir, talep 24 saatte düşer, aynı hedef için tek bekleyen talep olur
  (ör. aynı yetkili için hem rol hem PIN talebi aynı anda açılamaz), gerekçe zorunludur. Her adım hash zincirine yazılır.
- **PIN'ler asla talebe yazılmaz ve hiçbir kullanıcıya gösterilmez:** uygulama anında rastgele üretilir (aynı rakamlı ve
  ardışık PIN'ler hariç) ve yetkilinin **kendi telefonuna** SMS ile iletilir. Simülasyonda SMS içeriği yalnızca
  `sms_kutusu` komutuyla okunan ayrı bir dosyada ("telefon") görünür; log'da, bildirim kaydında ve panelde görünmez.
- **Müşteri kartı ve PIN'i de bu mekanizmanın içindedir** (aşağıda "Müşteri kartları ve PIN'leri").

## Müşteri kartları ve PIN'leri

Yetkililer korunuyordu ama bir yönetici admin'den müşteriye bilinen PIN'li bir kart tanımlayıp parayı çekebilirdi. Bu açık
şöyle kapatıldı:

- **Admin'de Kart salt okunurdur** (ekleme, değiştirme, silme kapalı; PIN hash'i bile görünmez). Müşterinin telefonu da
  salt okunurdur. Dört talep türü vardır: **Müşteriye kart tanımla**, **Müşteri kartının PIN'ini sıfırla**, **Müşteri
  telefonunu değiştir**, **Müşteri kartını yenile** (hepsi 2 onay; yenileme için "Kart yaşam döngüsü"). Bloke kaldırma zaten talep ile yapılıyordu.
- **PIN kimse tarafından bilinmez ve gösterilmez:** uygulama anında rastgele üretilir ve **müşterinin kayıtlı
  telefonuna** SMS ile gider (simülasyon; gerçek bankada PIN mailer/HSM). Talep, bildirim kaydı, panel ve log PIN içermez.
- **Telefon, hesap ele geçirmenin kapısıdır, o yüzden kendisi de maker-checker'dadır:** yeni numara onaylayıcıya
  **tam**, eski numara maskeli gösterilir (müşteriyle doğrulansın diye). PIN talebi açıldıktan sonra numara
  değişirse talep **uygulanmaz** (talepte telefonun özeti saklanır), yani PIN yeni numaraya sızdırılamaz.
- **Müşteri kendi PIN'ini değiştirebilir** (terminalde menüde `#`): açık oturum yetmez, **eski PIN yeniden sorulur** (açık
  bırakılmış terminalden PIN çalınamasın); yeni PIN iki kez girilir, eskisinden farklı ve `0000`/`1234` gibi kolay
  tahmin edilir olmamalıdır. Yanlış eski PIN normal sayaca işler (3'te bloke). Değişiklik **onaylı sayılır**: mühür ve
  kart özeti yenilenir; kart kayıtları zaten tutarsızsa reddedilir (onaysız müdahale bu yolla meşrulaşmasın).
  Müşterinin telefonuna "PIN'iniz değiştirildi" SMS'i gider (kendisi yapmadıysa fark etsin; SMS PIN içermez). PIN hiçbir
  yere yazılmaz. Dürüst sınır: kart ve eski PIN'i bilen biri PIN'i değiştirebilir; bu, gerçek ATM'lerdeki durumla aynıdır.
- **Kart bütünlüğü (kart başına, ölçeklenebilir):** Her kartın satırında bir **mühür** vardır:
  `HMAC(KART_MAC_ANAHTARI, uid | hesap no | PIN hash özeti)`. Mührü yalnızca onaylı işlemler (kart tanımlama, PIN sıfırlama) ve
  ilk kurulum üretir; anahtar **veritabanında değildir** (`KART_MAC_ANAHTARI` ortam değişkeni, `LOG_HMAC_ANAHTARI` gibi).
  Terminalde kart okutulunca ya da giriş yapılınca yalnızca **o kartın** mührü kontrol edilir (O(1)). Veritabanına doğrudan
  eklenmiş, PIN'i değiştirilmiş ya da başka hesaba taşınmış kartın mührü tutmaz: kart **doğrulanamaz** ve "bloke" gibi
  davranır (`kart_butunluk_ihlali` loga yazılır, anomali taraması `butunluk_ihlali` olarak işaretler). **Diğer müşteriler
  etkilenmez.** Başka bir kartın PIN ve mührünü kopyalamak da işe yaramaz, çünkü mühür kartın UID'sine bağlıdır.
- **Log büyümez:** Her onaylı kart değişikliğinde hash zincirine yalnızca küçük bir özet yazılır (tüm mühürlerin özeti ve kart
  sayısı, satır listesi yok). Mutabakat bu özeti yeniden hesaplayıp karşılaştırır (silinen kart, geri alma). Kart sayısı
  100 de olsa 1.000.000 da olsa log kaydı aynı boyuttadır.
- Kartlarla ilgili yeni talepler, **onaylı başlangıç yokken ya da kayıtlar tutarsızken uygulanmaz** (aksi halde mevcut
  mühürsüz kartlar sessizce meşrulaşırdı). `kart_goruntu_al` ilk kurulum içindir: tüm kartları mühürler ve başlangıcı yazar;
  tutarsızken meşrulaştırmayı reddeder, `--zorla` ister ve denetim kaydına işler.
- **Yükseltme:** Eski (satır listeli) görüntü başlangıç sayılmaz; `seed_demo` ya da `kart_goruntu_al` çalışana kadar kartlar
  zorlanmaz, yani yükseltme müşterileri kilitlemez.

## Kart yaşam döngüsü

Gerçek bankalardaki gibi **koruyucu işlem (bloke) anında ve tek kişiyle, geri alma ağır**:

| Durum | Nasıl olur | Blokesi |
|---|---|---|
| `AKTIF` | kart tanımlanınca | |
| `GECICI_BLOKE` | müşteri istedi (`kart_yasam bildir --neden GECICI`) | mevcut `BLOKE_KALDIR` talebiyle açılır, durum `AKTIF`'e döner |
| `KAYIP` / `CALINTI` | `kart_yasam bildir --neden KAYIP` ya da `CALINTI` | **hiçbir yolla açılmaz**; müşteri yeni kart alır |
| `YENILENDI` | `KART_YENILE` talebi onaylanınca | kalıcı iptal |

```powershell
python manage.py kart_yasam bildir a0a0a001 --neden KAYIP --yapan "Ayse Gorevli" --aciklama "Musteri aradi, cuzdan kayip"
python manage.py kart_yasam yenile 1 a0a0a0ff --talep-eden yonetim_talep --gerekce "Kayip kart yerine yenisi"
python manage.py kart_yasam liste --yaklasan 60
python manage.py kart_yasam negatif
```

- **Blokaj:** `bloke` alanı true olur, durum yazılır ve hash zincirine `kart_yasam_bloke` (`bloke: true`) düşer. `bloke_butunlugu` beklenen
  durumu logdan türettiği için veritabanından sessizce kaldırılan blokaj işe yaramaz (kart kapalı kalır, sapma mutabakatta görünür).
  Açık oturum (token) da anında düşer. Müşterinin kendi telefonuna SMS gider (kart yalnızca son 4 karakterle anılır). Karta ayrılmış
  çevrimdışı (stand-in) limitler serbest kalır.
- **Yenileme (`KART_YENILE`, 2 onay, yönetim paneli ya da `kart_yasam yenile`):** talep hiçbir şeyi değiştirmez; onaylanınca yeni kart aynı
  hesaba tanımlanır, yeni PIN yalnızca müşterinin telefonuna SMS ile gider, eski kart kalıcı iptal olur (`yenileyen_kart` ile bağlanır). Aynı
  kart iki kez yenilenemez. İptal kartlar hesap başına kart sınırına (`MAKS_KART_SAYISI`) sayılmaz.
- **Son kullanma:** yeni ve yenilenen kartlar `KART_GECERLILIK_YIL` (varsayılan 3) yıl geçerlidir. Tarih boşsa kart süresizdir (eski kartlar bozulmaz);
  son günü dahil geçerlidir. Süresi dolan kart girişte ("Kartın süresi dolmuş", PIN sayacına dokunulmaz), açık oturumda ve terminalde reddedilir;
  terminalde protokol değişmesin diye "bloke" gibi görünür. `liste --yaklasan N` süresi dolacak kartları gösterir.
- **Negatif liste (stand-in):** çevrimdışı terminal, belgede olsa bile bloke/iptal/süresi dolmuş kartı reddeder ("Çevrimdışı (stand-in) mod"). Listeyi
  alamamış terminalin blokajdan sonra kabul ettiği çekme yüklenince borçlandırılır (para verildi) ama `bloke_sonrasi_islem`,
  `iptal_edilmis_kart` ya da `kart_suresi_dolmus` uyarısı alır ve yöneticilere bildirilir.
- Dürüst sınır: `son_kullanma` alanı kart mührüne girmez; veritabanına doğrudan erişen biri tarihi uzatabilir (blokaj ise logdan türetildiği için
  korunur). Mührü ve özeti genişletmek, mevcut kartların yeniden mühürlenmesini gerektirir.

## İmzalı kart (klonlanamayan kimlik, simülasyon)

**Sorun:** RC522 + MIFARE Classic kartta yalnızca UID okunur ve UID kopyalanabilir. UID'yi kopyalayan biri kartın "kendisi" gibi
davranır; PIN'i de bilirse (omuz sörfü) parayı çeker, yetkili kartıysa onay verir.

**Çözüm (NTAG 424 DNA'nın "güvenli dinamik mesaj" mantığı):** kartın çipi her okutmada artan bir **sayaç** tutar ve `(UID, sayaç)`
üzerinden çipin içindeki gizli anahtarla bir **MAC** üretir. Anahtar çipten çıkmaz; UID'yi kopyalamak anahtarı kopyalamaz.
Sunucu aynı anahtarı bilir, MAC'i doğrular ve sayacın **öncekinden büyük** olmasını ister.

```
cip_anahtari = HMAC(KART_IMZA_ANAHTARI, "banka.kart-cipi|" + uid)     # çipin içindeki anahtar (veritabanında YOK)
mac          = HMAC(cip_anahtari, uid + "|" + sayac)[:16 hex]
```

Sunucu yalnızca `imza_sayaci` ve `imza_zamani` tutar (`Kart`, `Personel`). Sayaç ilerletme **atomiktir** (karşılaştır-ve-yaz):
aynı imzayı iki istek aynı anda sunarsa yalnızca biri kazanır. İmza; müşteri girişinde (`KART`, `PIN`) ve yetkili adımlarında
(`KART`, `ONAY`, `KASAAC`) doğrulanır ve **PIN denemesinden önce** bakılır, yani klon bir kart PIN deneme sayacını kurcalayamaz.

| Durum | Sonuç |
|---|---|
| Geçerli MAC, sayaç ilerledi | kabul |
| Aynı okutma (aynı sayaç) `KART_IMZA_GECERLILIK_SN` (90 sn) içinde yeniden sunuldu | kabul (aynı akışın KART → PIN → ONAY adımları) |
| MAC yanlış (klon, başka kartın MAC'i) | ret, `kart_imza_gecersiz` |
| Eski sayaç ya da pencere dışında aynı sayaç (dinlenmiş okutmanın tekrarı) | ret, `kart_tekrar_oynatma` |
| İmza yok, `KART_IMZA_ZORUNLU=1` | ret, `kart_imzasiz` |
| İmza yok, `KART_IMZA_ZORUNLU` kapalı (varsayılan) | kabul (RC522 imza üretemez) |

Her ihlal hash zincirine yazılır (aynı karttan aynı ihlal 10 dakikada bir) ve anomali taraması **`kart_klon_suphesi`** (yüksek)
bulgusu üretir. İmza GÖNDERİLMİŞ ve geçersizse mod ne olursa olsun reddedilir.

**Simülatörde deneme:** sol paneldeki **"Kart okutma türü"** seçicisi çipi oynatır:

- *Gerçek kart:* çip sayacı artırır ve imza üretir (`SimulatorKartCipi`, yalnızca simülasyon).
- *Klon (yalnız UID):* UID kopyalanmış, anahtar yok, imza gönderilmez. `KART_IMZA_ZORUNLU=1` iken **Kart reddedildi / Klon suphesi**.
- *Tekrar oynatma:* çipin bir önceki okutmasının imzası yeniden gönderilir (önce aynı kartı gerçek kartla iki kez okut).

```bat
set KART_IMZA_ZORUNLU=1
python manage.py runserver
```

Şeritte "Kart imzası: zorunlu/kapalı" rozeti görünür.

**Dürüst sınırlar:**

- RC522, NTAG 424 DNA'nın AES kimlik doğrulamasını yapamaz; gerçek donanım için **PN532** gibi bir okuyucu gerekir. Arduino
  firmware'i imza üretmez ya da okumaz, yalnızca `TIP|IMZASIZ` cevabını gösterir. İmza simülatörde oynatılır, köprü `sayac|mac`
  alanlarını geçirir.
- Aynı okutmanın imzası 90 sn pencere içinde yeniden kabul edilir; bu sürede ele geçirilmiş imza PIN olmadan işe yaramaz ama
  tek başına PIN şartını kaldırmaz.
- Ana anahtar (`KART_IMZA_ANAHTARI`) sızarsa tüm çip anahtarları türetilebilir; gerçek sistemde anahtarlar HSM'de tutulur ve
  kartlara kişiselleştirme sırasında yazılır.
- Admin panelinde sayaçlar salt okunurdur; sayacı geri almak tekrar oynatma korumasını kaldırır.

## Bloke durumunun bütünlüğü

Bloke kaldırma yalnızca onaylı talep ile yapılıyor, ama `bloke` alanı veritabanından doğrudan sıfırlanabilirdi. Artık bu alana
**güvenilmez**: beklenen durum, hash zincirli log'dan türetilir. 3. yanlış PIN'de sistemin yazdığı `pin_hatali (bloke: true)`
olayı kimliği bloke eder; onaylı `BLOKE_KALDIR` talebi (`yonetim_talebi` + `yonetim_talebi_uygulandi` olayları) blokeyi kaldırır.
Kimliğin beklenen durumu bu olaylardan **sonuncusunun** sonucudur.

- Log "bloke" derken veritabanı "bloke değil" diyorsa kimlik **yine bloke sayılır** (kapalı kal), `bloke_butunluk_ihlali` loga
  yazılır ve anomali olarak işaretlenir. Terminal bu durumda doğru PIN'i bile kabul etmez.
- `gun_sonu_mutabakat` her iki yöndeki sapmayı (onaysız kaldırma ve veritabanından onaysız bloke) listeler.
- Kilitlenme olmaz: onaysız kaldırılmış bir kimlik için de "Bloke kaldır" talebi açılabilir; onaylanınca log'a işlenir.
- Mutabakattaki bu kontrol kimlik başına log sorgular (toplu işlem içindir); terminalde yalnızca okutulan kimlik için çalışır.

## PIN gizliliği (SMS sağlayıcı)

PIN yalnızca **SMS sağlayıcıya** verilir (`sms.py`); sunucu log'una, veritabanına, panele, e-postaya ve denetim zincirine yazılmaz.
Log yalnızca "PIN SMS ile gönderildi (içerik gizli)" ve numarayı yazar. Gerçek sağlayıcı için `sms.SmsSaglayici`'dan türeyen bir
sınıf yazıp `SMS_SAGLAYICI` ayarına koymak yeter (Twilio, Netgsm vb.).

Simülasyonda varsayılan sağlayıcı (`DosyaSmsSaglayici`), telefonu temsil eden ayrı bir dosyaya yazar
(`backend/sms_kutusu.jsonl`, git'e girmez, mümkünse yalnızca sahibi okur). Telefonu "açmak" için ayrı bir terminalde:

```bat
python manage.py sms_kutusu                      :: tüm mesajlar
python manage.py sms_kutusu --telefon +905551000001
python manage.py sms_kutusu --temizle            :: gösterdikten sonra siler
```

Dürüst sınırlar: Dosya, bu bilgisayarda yetkili kullanıcılar tarafından okunabilir; bu bir simülasyondur ve gerçek bir telefonun
yerini tutmaz. Eski bir (PIN, mühür) çiftinin veritabanına geri yüklenmesi (rollback) terminalde anlık engellenmez, çünkü o
an mühür geçerlidir; mutabakat özet farkıyla yakalar. Anlık engellemek için kart başına sürüm sayacını veritabanı dışında
tutmak gerekir (HSM/ayrı servis). Kart satırı mührü, mührü üreten anahtarı bilen biri için koruma sağlamaz.

## Yetkili bütünlüğü

Politika tablosunda olduğu gibi yetkili kümesi de veritabanından doğrudan değiştirilebilir. Bu yüzden her ONAYLI
değişiklikte yetkili kümesinin özeti (kart UID, rol, aktiflik, PIN hash'inin özeti) hash zincirine yazılır. Küme bu
görüntüden farklıysa (ör. veritabanına sahte müdür eklendi, bir yetkilinin rolü ya da PIN'i değiştirildi):

- Çekme/havale **onayları ve kasa açma talepleri kapanır** (`butunluk` hatası), `personel_butunluk_ihlali` loga yazılır (saatte bir),
- `gun_sonu_mutabakat` hata verir, panel kırmızı uyarı gösterir,
- yetkili kümesini ilgilendiren yeni talepler uygulanmaz (tamper'ı meşrulaştırmamak için).

Sistemin kendi güncellemeleri (3 yanlış PIN sonrası bloke, hatalı deneme sayacı) ve iletişim bilgileri özete girmez, yani
yanlış alarm üretmez. `personel_goruntu_al` ilk kurulum içindir; küme farklıyken meşrulaştırmayı reddeder, bilerek
yapılacaksa `--zorla` ister ve denetim kaydına işlenir.

Dürüst sınırlar: Maker-checker kullanıcı yönetimi kadar güvenlidir: bir superuser ek kullanıcı oluşturup kendi
talebini başka hesapla onaylatabilir; gerçek sistemde kullanıcı ve yetki yönetimi de aynı şekilde onaya bağlı olurdu.

## Web ATM simülatörü

Arduino olmadan tüm akışı tarayıcıda görmek için: **`http://127.0.0.1:8000/simulator/`** (`runserver` açıkken, **superuser** ile
giriş yapmış olman gerekir). Düz HTML + CSS + vanilla JavaScript'tir; ekstra paket ve derleme adımı yoktur.

Ekranda üç bölüm vardır:

- **Sanal terminal:** 16x2 LCD (firmware'deki metinlerle birebir), 4x4 tuş takımı (ekrandan ya da klavyeden: rakamlar,
  `A`–`D`, `*`, `Enter` = `#`, `Backspace` = `D`, `Esc` = `*`), para LED'i, kasa kilidi göstergesi ve isteğe bağlı buzzer sesi.
  Terminal meşgulken (sunucu cevabı beklerken, mesaj gösterirken) tuş ve kart donanımdaki gibi **yok sayılır**.
- **Kartlar:** Müşteri ve yetkili kartları; bir karta tıklamak "kartı okutmak"tır. Terminal seçicisinden ATM-01/ATM-02'yi seçebilirsin
  (aynı kartı iki terminalde kullanıp imkânsız seyahat alarmını görmek için).
- **Canlı şerit:** Hesap bakiyeleri, bekleyen onaylar (oy çubuğuyla), defter hareketleri, son denetim kaydı olayları ve bütünlük
  rozetleri (politika, yetkili, kart, anomali, zincir). Her 1,5 saniyede yenilenir. Altta **protokol günlüğü** satır satır
  gönderilen ve gelen komutları gösterir (PIN ve token maskeli).

PIN ve tutar girişinde `D` son rakamı siler (PIN satırında `D:sil` ipucu görünür), `*` girişin tamamını iptal eder.

Deneme senaryoları:

1. **Küçük çekim:** müşteri kartı → PIN → `B` → tutar → `#` → `A` ile parayı al. `A`'ya basmazsan 8 sn sonra para geri çekilir ve
   işlem **ters kaydedilir** (şeritte defter hareketlerinde ters satırlar görünür).
2. **Onaylı çekim:** 10.000 TL üstünü çek → ekran "Onay 0/N" der → yetkili kartlarına tıkla → `A` → PIN. Oylar şeritte canlı görünür.
3. **Kasa açma:** müdür yrd./müdür kartı (Cem, Deniz, Elif) → `A` → PIN → diğer yetkililer onaylar → kilit göstergesi 5 sn yanar.
   Görevli kartıyla (Ayşe) denersen "Bu rol kasa acma talebi baslatam..." hatasını görürsün (RBAC).
4. **Kuruş:** tutarda `C` ondalık noktasıdır (`1 0 0 C 5` → `100.5`); yalnızca yatırma ve havalede geçerlidir, nakit çekmede tutar banknotla verilebilmelidir.
5. **Para dağıtıcı arızaları:** sol paneldeki "Arıza" seçicisinden sıkışma, eksik verme, bağlantı kopması ya da yanıt kaybı seç, sonra bir çekim yap.
6. **İmzalı kart:** `KART_IMZA_ZORUNLU=1` ile başla, "Kart okutma türü"nü Klon ya da Tekrar oynatma yap, kartı okut (ayrıntı: "İmzalı kart" bölümü).
7. **📱 Telefonlar:** yeni kart/yetkili PIN'i gibi SMS'lerin geldiği simülasyon gelen kutusu (yalnızca dosya sağlayıcıdayken).

**Nasıl çalışır:** Tarayıcıdaki sanal terminal, firmware'in konuştuğu **aynı satır protokolünü** (`KART|uid`, `PIN|uid|pin`, `ISLEM|...`)
sunucuya yollar; sunucu bunları doğrudan servis katmanına çevirir (`simulator.py`) ve firmware'in beklediği cevap satırlarını döner.
Yani simülatörde yaptığın her şey (defter, onay kuralları, bütünlük kontrolleri, hash zinciri, bildirimler) gerçek akışla birebir aynıdır.
Köprü API anahtarı tarayıcıya **verilmez**; simülatör oturum açmış kullanıcıyla süreç içinde çalışır.

**Güvenlik ve sınırlar:**

- Yalnızca geliştirme içindir: `SIMULATOR_AKTIF` (varsayılan: `DEBUG`) kapalıysa tüm uçlar `404` verir. Yalnızca **superuser** kullanabilir,
  çünkü gerçek para hareketi yaptırır (denetçi gibi salt okunur roller giremez). İstekler CSRF korumalıdır.
- Kartların yanında **demo PIN ipucu** yalnızca `DEBUG` açıkken ve PIN değişmediği sürece gösterilir.
- Simülatör donanımı taklit etmez: RFID okuma süresi, keypad sekmesi, LCD piksel fontu ve gerçek röle yoktur.
- Gerçek bir ATM'deki gibi tek kullanıcı: bir oturum bitmeden başka kart okutulursa kart yok sayılır.

JavaScript ekran akışı (27 senaryo: çekim, kuruş, PIN değiştirme, imzalı kart, onaylı çekim, kasa açma, ters kayıt, sunucu kopması...) Node ile test edilir:

```bat
node backend\js_testleri\simulator_akis.test.js
```

`python manage.py test` Node kuruluysa bunu da çalıştırır, kurulu değilse atlar.

## Banka operasyon simülasyonu (yük ve operasyon analizi)

Yönetim panelinden başlatılan, sanal müşterilerle ATM yükü üreten ayrı bir modül. Amaç, projeyi "tek bir ATM ve yönetim
simülatörü"nden, **iş yükü, performans ve operasyon analizi** yapabilen bir platforma taşımak: 100 sanal müşteri ATM'lerden
para çeker, yatırır, havale yapar ve onay gerektiren (10.000 TL üstü) çekimler başlatır; sistem ATM yoğunluğunu, kuyrukları,
başarısız işlemleri ve onay gecikmelerini ölçer. Sanal müşteriler **gerçek servis katmanını** çağırır (gerçek kilitler, defter,
hash zinciri, risk motoru); yani ölçülen şey taklit değil, sistemin kendisidir.

```
Panel (/operasyon/)  ──POST──▶  SimulasyonKosusu kaydı  ──defer──▶  Procrastinate kuyruğu (PostgreSQL)
                                                                         │  python manage.py operasyon_worker
                                                                         ▼
Tarayıcı ◀── Centrifugo (WebSocket) ◀── yürütücü ◀── JSON satırları ◀── alt süreç: operasyon_calistir
        ◀── /durum/ sorgusu (2 sn, yedek) ──┘                              │
                                                                           ▼
                                                              sandbox veritabanı (kasa_sim)
```

**Neden ayrı sandbox veritabanı?** Simülasyon yüzlerce sahte müşteri, hesap ve işlem yazar; üstelik hash zinciri silinemez ve
mutabakat gerçek kasayı kapsar. Bu yüzden her koşu ayrı bir veritabanında (`kasa_sim`, her koşuda silinip yeniden kurulur) ve
ayrı bir **alt süreçte** çalışır. Ana veritabanında yalnızca koşunun kaydı (parametreler, canlı durum, rapor) tutulur. Alt süreç
sandbox'a ortam değişkenleriyle yönlendirilir, SMS/e-posta sessize alınır; kodda "simülasyon modu" dalı yoktur.
Ana veritabanıyla aynı ad, bozuk ad ve CREATEDB yetkisizliği reddedilir.

**Parametreler** (panelde form, sunucuda doğrulanır): sanal müşteri (1–500), sanal süre, **zaman ölçeği** (1 = gerçek zamanlı,
0 = beklemeden en hızlı), eşzamanlı oturum sayısı, ATM sayısı, müşteri başına işlem, tohum (aynı tohum = aynı plan), hatalı PIN
oranı, onay red oranı, yetkili tepki süresi, para alınmadı oranı, dağıtıcı sıkışma oranı, gerçek PIN hash maliyeti.

**Ölçülenler:** işlem türüne göre başarılı/başarısız ve hata kodları, gecikme p50/p95/p99, ATM kuyruğu (planlanan ile gerçek
başlangıç farkı ve en uzun kuyruk), onay bekleme süreleri ve sonuçları, risk kararları, anomali bulguları, terminal başına yük ve
nakit tüketimi, defter mutabakatı ile hash zincirinin koşu sonunda sağlam kalması.

### Çalıştırma

```powershell
docker compose up -d                       # PostgreSQL + Centrifugo
cd backend
python manage.py migrate
python manage.py operasyon_worker          # AYRI terminal: Procrastinate worker (ilk çalışmada kuyruk şemasını kurar)
python manage.py runserver
```

Superuser ile giriş yap → panelde **Operasyon simülasyonu** → parametreleri seç → **Simülasyonu başlat**. Sayfa canlı
KPI'ları, grafikleri ve işlem akışını gösterir; bitince tam rapor görünür. Sayfaları yönetim kullanıcıları görür, **başlatma ve
iptal yalnızca superuser'dadır**; `OPERASYON_SIM_AKTIF` kapalıyken (varsayılan: yalnızca `DEBUG`) hiçbir uç yoktur (404).
Aynı anda tek koşu çalışır (sandbox tektir; kuyrukta `lock` + `queueing_lock`).

### Procrastinate ve Centrifugo

- **Procrastinate** (PostgreSQL tabanlı görev kuyruğu): koşu `banka.operasyon.simulasyon_calistir` görevidir. Kuyruk tabloları
  ana veritabanındadır (`procrastinate_*`), ek bir aracı (Redis vb.) gerekmez. SQLite ya da testlerde kuyruk bellektedir; görev
  kuyruğa atılır ama işlenmez (worker PostgreSQL ister).
- **Centrifugo** (canlı akış): yürütücü her ölçümde (1 sn) `simulasyon-<id>` kanalına yayın yapar. Tarayıcı API anahtarını
  **görmez**: sunucu kısa ömürlü (5 dk) bir bağlantı JWT'si üretir; jeton kullanıcıyı yalnızca o koşunun kanalına abone eder
  (`subs` iddiası). **Centrifugo kapalı ya da ulaşılamazsa koşu bozulmaz**: yayın devre kesicili ve sessizdir, sayfa her
  2 sn'de bir `/durum/` ucunu sorgulayarak güncellenmeye devam eder.
- Ayarlar ve gizli anahtarlar: `.env.example` ("Banka Operasyon Simülasyonu"). Üretimde `CENTRIFUGO_HMAC_ANAHTARI` ve
  `CENTRIFUGO_API_ANAHTARI` mutlaka değiştirilmelidir.

### Örnek ölçüm (geliştirme ortamı, gerçek PostgreSQL)

30 müşteri, 6 eşzamanlı oturum, 3 ATM, 6 sn gerçek zamanlı: 323 işlem (313 başarılı, 10 başarısız), ~50 işlem/sn, ATM kuyruğu
gecikmesi p50 48 ms / p95 421 ms (en uzun kuyruk 11 işlem), onay bekleme p50 1 sn; defter ve hash zinciri sağlam. Bu bir geliştirme makinesi ölçümüdür, üretim kapasitesi iddiası değildir; kendi makinende `zaman_olcegi=0` ile üst sınırı ölç.

### Bulgular ve sınırlar

- **Hash zinciri darboğazı:** zincir tek ve sıralı olduğundan yazan işlemler PostgreSQL'de bir danışma kilidiyle sıraya girer.
  İşçi sayısını artırmak verimi belli bir noktadan sonra artırmaz, kuyruk gecikmesi büyür. Bu, doğruluk için bilinçli takas
  olarak belgelenmiştir; ölçüm bunu görünür kılar.
- **`zaman_olcegi=0` gerçekçi risk ölçmez:** zaman sıkıştığında "hız" ve "farklı terminalde kısa sürede" pencereleri şişer, risk
  kararları ve anomali sayıları gerçekte olacağından yüksek çıkar. Risk davranışı için 1,0 kullan; 0 yalnızca verim ölçer.
- Müşteri davranışı **sentetiktir** (Poisson varışlar, log-normal yetkili tepki süresi); gerçek müşteri davranışını temsil etmez.
- Hızlı PIN hash'i varsayılandır (mantığı ölçer, hash CPU maliyetini değil); maliyeti görmek için "gerçek PIN hash" seçeneğini aç.
- Koşular sıralıdır (tek sandbox) ve iptal bir sonraki ölçümde alt süreci durdurur.

## PostgreSQL ve eşzamanlılık

SQLite tek yazıcılıdır; iki işlemin aynı anda aynı bakiyeyi okuyup ikisinin de "yeterli" demesi mümkün değildi. PostgreSQL'de
mümkündür, bu yüzden "oku, kontrol et, yaz" adımları kilit altında yapılır. **Kilit sırası her yerde aynıdır**, böylece
kilitler birbirini beklemez (deadlock oluşmaz):

1. **Zincir kilidi:** `pg_advisory_xact_lock`, işlem bitene kadar tutulur. Hash zinciri "sıra = son sıra + 1" olduğu için
   zincire yazan herkes sıraya girer (aynı sıra iki kez üretilemez, zincir çatallanmaz).
2. **Hesap satırları** (`select_for_update`, id sırasıyla), sonra **kaset satırları**.
3. Bakiye, günlük limit, banknot stoğu ve idempotency kontrolleri bu kilitlerin **altında** yapılır.

| Korunan değişmez | Nasıl |
|---|---|
| Bakiye eksiye düşmez | kontrol hesap satırı kilitliyken; ayrıca veritabanı `CHECK (bakiye >= 0)` |
| Günlük limit aşılmaz | toplam, hesap satırı kilitliyken hesaplanır (bekleyen onaylar dahil) |
| Banknot stoğu aşılmaz | kasetler kilitli, plan rezerve edilir; veritabanı `CHECK (adet >= rezerve)` |
| Aynı istek iki kez işlenmez | idempotency anahtarı kilit altında yeniden sorgulanır; benzersiz kısıt son güvence |
| 3 yanlış PIN sınırı paralel isteklerle aşılmaz | sayaç, kilitli **taze** satırdan artırılır (eski nesneden değil) |
| Aynı işlem iki kez uygulanmaz / iade edilmez | onay ve teslim, işlem satırı kilitliyken |

Yine de PostgreSQL bir deadlock ya da serileştirme hatası döndürürse (`40P01`, `40001`) servis fonksiyonları
`kilit.yeniden_dene` ile baştan denenir. Kilit beklemesi ve açık kalan işlem için veritabanı zaman aşımları vardır
(`lock_timeout`, `idle_in_transaction_session_timeout`).

**Testler:** `EszamanliTestleri` gerçek thread'lerle ve ayrı veritabanı bağlantılarıyla çalışır; istekler bir bariyerde
bekleyip **aynı anda** salınır. Örn. bakiyesi 5.000 TL olan hesaptan 8 paralel 2.000 TL çekim: tam 2'si başarılı, 6'sı
`Yetersiz bakiye`, sonuç bakiye 1.000 TL, defter ve zincir sağlam. Bu testler yalnızca PostgreSQL'de çalışır (SQLite'ta atlanır).
Bunlara ek olarak `PinSayaciTestleri` ve `KilitTestleri` SQLite'ta da çalışan belirleyici testlerdir.

## Hash zinciri

Her kayıt: `HMAC-SHA256(anahtar, önceki_hash | sıra | zaman | olay | veri)`.

```mermaid
flowchart LR
    G["GENESIS<br/>000...0"] --> K1["Kayıt 1<br/>hash1 = HMAC(GENESIS + kayıt 1)"]
    K1 --> K2["Kayıt 2<br/>hash2 = HMAC(hash1 + kayıt 2)"]
    K2 --> K3["Kayıt 3<br/>hash3 = HMAC(hash2 + kayıt 3)"]
    K2 -. "kayıt 2 değiştirilirse" .-> X["hash2 tutmaz,<br/>zincir burada kırılır"]
```

Doğrulama:

```bat
python manage.py log_dogrula
python manage.py log_dogrula --demir demir.txt                  :: son hash'i dışarı yaz
python manage.py log_dogrula --beklenen-son-hash <hash>         :: sondan silme var mı?
```

Dürüst sınırlar:
- Zincir, **ortadaki** bir kaydın değiştirilmesini/silinmesini yakalar. **Sondaki** kayıtların silinmesi tek başına
  fark edilmez; bunun için `--demir` ile son hash'i düzenli olarak dışarı (e-posta, ayrı disk) yazıp
  `--beklenen-son-hash` ile karşılaştır.
- `LOG_HMAC_ANAHTARI` ortam değişkenini veritabanının **dışında** tut. Anahtarı bilen biri zinciri baştan hesaplayabilir.
- Hash zinciri veritabanına erişimi engellemez, değişikliği **görünür** kılar.
- Defter hareketleri de eklenir ama değiştirilmez/silinmez (model düzeyinde); veritabanına doğrudan erişim bunu aşabilir,
  mutabakat komutu böyle bir değişikliği bakiye farkı olarak yakalar.

## Gömülü yazılım (firmware v2)

Donanım henüz alınmadığı için firmware'in **PC'de, gerçek Uno derlemesiyle ve gürültülü bir hat altında** doğrulanabilmesi
hedeflendi. Terminalin tek işi yine "kart/tuş gönder, cevaba göre ekrana yaz"dır; v2 bunu sağlam hâle getirir.

**Mimari.** Kod `namespace vx` altında, `Arduino.h`'a bağlı olmayan bir çekirdek ve ince bir donanım katmanıdır (`Donanim`
arayüzü). `atm_terminal.ino` yalnızca RC522, keypad, LCD, röle, seri port ve EEPROM'u bu arayüze bağlar. Aynı çekirdek
hem Uno'da hem PC testlerinde çalışır. Çekirdekte `delay()` ve `String` yoktur; her şey `millis()` ile ilerleyen engellemesiz
bir durum makinesidir ve tamponlar sabit boyutludur.

```mermaid
flowchart LR
    T["Terminal durum makinesi<br/>(bekleme, PIN, menü, onay, kilit)"] --> B["Bağlantı katmanı<br/>tek bekleyen istek,<br/>3 deneme x 2 sn, NAK'ta anında tekrar"]
    B -- "SS:yük*CCCC" --> K["Python köprüsü<br/>cerceve.Oturum<br/>tekrar önbelleği (8 sıra no)"]
    K --> A["Django API"]
```

**Çerçeve.** Her satır `SS:yük*CCCC` biçimindedir: `SS` iki haneli sıra numarası, `CCCC` ise `SS:yük` üzerinden CRC-16/CCITT-FALSE
(`"123456789"` için `0x29B1`). Yük en fazla 118 bayt. Köprü bozuk çerçeveye `--:NAK|CRC` ile cevap verir, terminal hemen yeniden
yollar. **Aynı sıra numarası ve aynı yük** gelirse köprü cevabı önbellekten verir, isteği ikinci kez çalıştırmaz (kaybolan cevap
yüzünden para iki kez çıkmaz). `HELLO|2` ile sürüm el sıkışması yapılır, bekleme ekranında 10 sn'de bir `HELLO`/`PING` gider ve
"Kopru yok!" / "Surum uyumsuz" göstergeleri bununla çalışır. Köprü, ilk geçerli çerçeveye kadar eski (çerçevesiz) satırları yalnızca
**bilinen komutlar** için kabul eder; `--kati` bunu kapatır.

**Güvenlik değişmezleri** (testlerle ve fuzz ile sınanır):

- Röle yalnızca `D_KILIT` durumunda açık olabilir ve bu durum yalnızca, sıra numarası eşleşen geçerli bir
  `DURUM|...|UYGULANDI|...|KASA_ACMA` cevabından girilir; tam 5000 ms açık kalır. Durum her tur denetlenir.
- PIN ve oturum token'ı, iş bitince/iptalde/zaman aşımında bellekten silinir (`bostayken_hassas_veri_bellekte_kalmaz`).
- Bozuk, uzun veya ASCII dışı cevaplar uygulanmaz; terminal `HATA|Yanit gecersiz` gösterir.
- İşlem anahtarı = kalıcı **açılış sayacı** + `millis()` + rastgele. Sayaç, 16 yuvalı bir EEPROM halkasına aşınma dağıtılarak
  yazılır ve yazma sırasında elektrik kesilmesine dayanıklıdır. Bu, yeniden başlatılan terminalin eski bir idempotency
  anahtarını yeniden üretip sunucudan "daha önce yapıldı" cevabı almasını (para çıkmadan TAMAM görünmesini) engeller. Bu hata
  uçtan uca testte yakalandı.
- Uno'da gözetleme zamanlayıcısı (WDT, 2 sn) açıktır; kilitlenirse terminal sıfırlanır ve "Bekci reseti!" gösterir.

**Testler** (hepsi donanımsız):

| Komut | Ne yapar |
|---|---|
| `make -C arduino/test` | 51 firmware testi: akışlar, gürültü, fuzz, çerçeve vektörleri, açılış sayacı |
| `make -C arduino/test sanitize` | Aynı testler ASan + UBSan altında |
| `make -C arduino/test kapsam` | gcov satır kapsamı (terminal %97, bağlantı %98, çerçeve %100, açılış %100, metin %95) |
| `python -m unittest discover -s bridge -p "test_*.py"` | 59 köprü testi; derlenmiş C++ firmware'i **gerçek `Oturum`** ile konuşturur |
| `cd backend && python manage.py test banka.test_gomulu_uctan_uca` | Firmware → köprü → Django → veritabanı; gürültülü hat, kaybolan cevap, yeniden başlatma |

`arduino/araclar/avr_derle.sh` Arduino AVR çekirdeği ve gerçek kütüphanelerle ATmega328P için derler. Ölçüm (avr-gcc 7.3,
Arduino IDE'nin kullandığı sürüm): **flash 23 182 B (%70,7), RAM 1 245 B (%60,8)**; LTO kapalıyken flash 27 596 B (%84,2).
Eski avr-gcc 5.x LTO'da `PSTR` yüzünden çökebilir, o durumda `LTO=0` kullan.

### Wokwi'de çalıştırma (donanımsız, gerçek AVR derlemesi)

[Wokwi](https://wokwi.com) çevrimiçi simülatöründe aynı firmware, derlenmiş ATmega328P ikilisi olarak çalışır: Uno + MFRC522 + 4x4 keypad +
I2C LCD + röle + buzzer + LED. Pin haritası `atm_terminal.ino` ile aynıdır (`arduino/wokwi/diagram.json`).

![VAULTIX terminali Wokwi'de](docs/wokwi-terminal.png)

*Köprü bağlı değilken kart okutma: seri monitörde `KART` çerçevesi 3 kez (sıra no. sabit, CRC'li) yeniden gönderilir, cevap gelmediği için
LCD "Sunucu yanitsiz" gösterir ve hata sesi çalar. Her `HELLO` turunda sıra numarası artar.*

```powershell
python arduino/araclar/wokwi_hazirla.py        # arduino/wokwi/proje/ icinde tek dosyalik sketch.ino + diagram.json uretir
Get-Content -Raw -Encoding UTF8 arduino\wokwi\proje\sketch.ino | Set-Clipboard    # sonra Wokwi'de sketch.ino'ya yapistir
```

Wokwi'de Library Manager'dan `MFRC522`, `Keypad` ve `LiquidCrystal I2C` (Frank de Brabander) eklenir. Kartlar MFRC522 panelinden okutulur
(**Tap**). Yalnızca Blue Card'ın UID'si değiştirilebilir (`diagram.json` → `rfid.attrs.uid`, varsayılan `a0:a0:a0:01` = demo müşteri Ali);
diğer hazır kartların UID'leri sabittir. Onay akışını denemek için `python manage.py wokwi_kartlari` (yalnızca demo; DEBUG kapalıyken `--zorla`)
bu kartları demo yetkili olarak kaydeder:

| Wokwi kartı | UID | Kayıt | PIN |
|---|---|---|---|
| Blue Card | `a0:a0:a0:01` | Müşteri Ali (1234) | — |
| Green Card | `11:22:33:44` | Görevli | 1010 |
| Yellow Card | `55:66:77:88` | Görevli | 2020 |
| Red Card | `AA:BB:CC:DD` | Müdür yardımcısı | 3030 |
| Key Fob | `C0:FF:EE:99` | Müdür | 4040 |
| NFC Tag | `04:11:22:33:44:55:66` | **kayıtsız** (tanınmayan, 7 baytlık UID testi) | — |

Örnek: Blue Card ile giriş yap, 10.000 TL çek (1 onay gerekir), Green Card'ı okutup `A` ve PIN `1010` ile onayla. Bu akış, aynı kartlarla
firmware simülatöründe `banka.test_wokwi_kartlari` testlerinde de çalıştırılır. Komut maker-checker'ı atlar ve onaylı yetkili görüntüsünü yeniler.

**Köprüyü elle oynamak** (VS Code uzantısı gerekmez): backend açıkken `python bridge/serial_bridge.py --konsol` çalıştır, Wokwi seri
monitöründeki `XX:KART|...*CCCC` satırını konsola yapıştır, çıkan cevap çerçevesini Wokwi'nin seri giriş kutusuna yapıştır. `wokwi_hazirla.py`
sketch'i varsayılan olarak 20 sn cevap bekleyecek şekilde üretir (`--gercek-zaman` ile 2 sn); bu ayar yalnızca üretilen dosyadadır, firmware
varsayılanı değişmez. Otomatik köprü için `wokwi.toml` (RFC2217) hazırdır ama denenmedi.

### Firmware Laboratuvarı (tarayıcıda gerçek firmware, gerçek köprü ve sunucu)

`http://127.0.0.1:8000/firmware-lab/` (superuser, `SIMULATOR_AKTIF`): Uno'ya yüklenen **C++ çekirdeğinin kendisi** WebAssembly olarak
tarayıcıda çalışır; sanal LCD, keypad, kartlar, röle ve LED ona bağlıdır. Mevcut ATM Laboratuvarı'ndan farkı: orada ekran akışı
JavaScript ile yeniden yazılmıştır, burada firmware'in kendisi çalışır. Seri hat gerçek köprü koduna (`bridge/cerceve.py` `Oturum`) ve
gerçek servis katmanına (`simulator.isle`: defter, onay kuralları, log, hash zinciri) bağlıdır.

![Firmware Laboratuvarı](docs/firmware-lab.png)

*Cevap kaybı denemesi: köprü 100 TL'lik çekimi işledi, cevap hatta kayboldu; terminal aynı çerçeveyi yeniden yolladı, köprü isteği tekrar
çalıştırmadan önbellekten cevap verdi. Defterde tek hareket var.*

Boşta (sağlıklı hat): açılışta `HELLO|2` el sıkışması, sonra 10 sn'de bir `PING`/`PONG`. Her satırda tarayıcıda bağımsız hesaplanan CRC ✓ görünür.

![Boşta: HELLO ve PING/PONG](docs/firmware-lab-bekleme.png)

Aşırı gürültü (bit bozulması 18‰, bayt kaybı 43‰, sahte bayt 23‰; gerçek bir kablodan çok daha kötü, bilerek zorlanmış): bozuk çerçeveler **CRC ✗**,
çerçeve olmayan artıklar "çerçeve değil" olarak işaretlenir, köprü `NAK|CRC` döner (NAK'ın kendisi de bozulabilir). Firmware yeniden dener,
sonunda zaman aşımına düşer ve LCD'de "Kopru yok!" gösterir; sayaçlarda yeniden iletim, NAK, bozuk cevap ve zaman aşımı birikir.

![Gürültülü hat: CRC hataları, NAK ve zaman aşımı](docs/firmware-lab-gurultu.png)

- **Hat paneli:** her çerçeve, sıra numarası, CRC (tarayıcıda bağımsız hesaplanır), PIN/jeton maskeli. Bozuk satır, NAK, yeniden iletim ve
  "önbellekten" cevaplar rozetle işaretlenir.
- **Hattı bozma:** bit bozulması, bayt kaybı, sahte bayt (binde); **sonraki cevabı kaybet**; **köprüyü kes** ("Kopru yok!" göstergesi);
  hız (1x/3x/10x); **güç kes/ver** (kalıcı açılış sayacı tarayıcıda saklanır, her açılışta işlem anahtarı değişir).
- **Kartlar:** demo müşteriler ve yetkililer; Wokwi kartlarını da eklemek için `python manage.py wokwi_kartlari`.
- **Terminal bağlantısı:** köprüyü kesince sunucunun heartbeat izlemesi (çevrimiçi / çevrimdışı, otomatik arıza vakası) canlı görünür; bkz. "Terminal izleme".
- **Kasa açma ve onay panosu:** hat panelinde onay akışı okunur rozetlerle görünür (talep açıldı, `oy 2/3`, "üst rol gerekli", "uygulandı");
  değişmeyen `DURUM` yoklamaları tek satırda sayılır. "Onay talepleri" kutusu sunucudaki oyları (kim, hangi rol, ne zaman) ve kalan süreyi,
  röle çubuğu ise firmware'in rölesinin ne kadar açık kaldığını gösterir. **Senaryolar** otopilotu gerçek firmware'e kart okutur ve tuşa basar:
  *3 onay + müdür* (müdür onayına kadar röle kapalı, sonra 5000 ms açılır) ve *müdürsüz 3 onay* (açılmaz). Kararı otopilot değil firmware,
  köprü ve sunucu verir. PIN ipuçları kapalıysa otopilot devre dışı kalır; bekleyen bir talep varken yeni senaryo başlatılmaz.

![Kasa açma: 3 onay, üst rol kuralı ve röle](docs/firmware-lab-kasa.png)

- **Güvenlik notu:** simülatörle aynı kapı (yalnızca geliştirme, superuser). Köprü oturumu sekmeye özeldir ve bellektedir.

Firmware çekirdeği `arduino/wasm/derle.sh` ile (Emscripten gerekir) `backend/banka/static/banka/firmware-lab/vx_firmware.js` olarak derlenir; derlenmiş
dosya repoda durur, Windows'ta Emscripten kurmak gerekmez. Testler: `node backend/js_testleri/firmware_wasm.test.js` (wasm çekirdeği, 7 test) ve
`python manage.py test banka.test_firmware_lab banka.test_izleme` (erişim kuralları, CRC'li hat, aynı isteğin iki kez gelmesi, onay panosu, heartbeat ve arıza vakası).

**Dürüst sınırlar.** Bu yazılım gerçek donanımda henüz denenmedi: RC522/keypad/LCD zamanlamaları, röle sürücüsü ve USB seri
davranışı yalnızca arayüz düzeyinde sahtelenmiştir. WDT, eski ve klon Uno bootloader'larında reset sonrası döngüye girebilir
(o durumda `BEKCI_ETKIN` 0 yapılır). Yığın (stack) kullanımı ölçülmedi; derleme 800 B'a yakın boş RAM bırakıyor ama bu bir ölçüm
değil, üst sınır. RC522 imza üretemez (bkz. "İmzalı kart"). Köprü v2 gerekir; eski köprü yalnızca eski satır modunda çalışır.

## Protokol (Arduino ↔ köprü)

Satır satır metin, alanlar `|` ile ayrılır, 9600 baud. Uno'da JSON ayrıştırmak RAM yer; bu yüzden düz metin.
Her satır v2'de CRC'li çerçeveye sarılır (`SS:yük*CCCC`, bkz. "Gömülü yazılım"); aşağıdaki tablo **yükü** gösterir.
Tam liste `atm_terminal.ino` dosyasının başındaki yorumda. Özet:

| Arduino → köprü | Cevap |
|---|---|
| `KART\|uid` ya da `KART\|uid\|sayac\|mac` (imzalı kart) | `TIP\|MUSTERI/PERSONEL/BLOKE/BILINMIYOR/IMZASIZ` |
| `PIN\|uid\|pin` (+ `\|sayac\|mac`) | `GIRIS\|token\|ad` |
| `PINDEGIS\|token\|eskiPin\|yeniPin` | `PINDEGIS\|TAMAM` |
| `BAKIYE\|token` | `BAKIYE\|tutar` |
| `ISLEM\|token\|C/Y/H\|tutar\|hedef\|anahtar` | `TAMAM\|bakiye\|islemId\|plan` (plan: nakit çekmede `200x8+100x2`) ya da `BEKLE\|talepId\|gereken` |
| `TESLIM\|islemId\|A/H/S` ya da `TESLIM\|islemId\|K\|200x8` | `TESLIM\|ALINDI\|0.00`, `TESLIM\|GERI\|iade` (tam iade) ya da `TESLIM\|KISMI\|iade` (eksik verme) |
| `KASAAC\|uid\|pin` (+ `\|sayac\|mac`) | `BEKLE\|talepId\|gereken` |
| `BEKLEYEN` | `BEKLEYEN\|YOK` ya da `BEKLEYEN\|id\|tur\|tutar\|verilen\|gereken` |
| `DURUM\|talepId` | `DURUM\|verilen\|gereken\|durum\|kalanSn\|ustYetkili\|tur\|islemId\|plan` |
| `ONAY\|talepId\|uid\|pin\|E/H` (+ `\|sayac\|mac`) | `ONAY\|verilen\|gereken\|durum` |

Hata her zaman `HATA|mesaj` (ascii, en fazla 32 karakter). `HATA|Sunucu...` ile başlayan hatalarda terminal `ISLEM`i
aynı idempotency anahtarıyla en fazla 2 kez yeniden dener. Tutar kuruş içerebilir (`100.50`).

## Bilinen sınırlar

- UID kopyalanabilir (MIFARE Classic UID'si klonlanır). Bu yüzden kart tek başına yetmez, PIN de isteniyor. Gerçek
  güvenlik için imzalı/şifreli kart (NTAG 424 DNA, DESFire) ve PN532 gerekir. İmzalı kartın sunucu tarafı ve simülatörü
  hazırdır ("İmzalı kart" bölümü), ama RC522'li gerçek donanım imza üretemez.
- Arduino → köprü arası USB'de PIN düz metindir (aynı bilgisayarda). Köprü → API arası için HTTPS kullan.
- Tutar klavyeden tam TL girilir (kuruş yok). Tek terminal hem müşteri hem yetkili modunda çalışır.
- Terminal, idempotency için yalnızca yeniden deneme yapar; ISLEM cevabı hiç gelmezse işlem sunucuda uygulanmış olabilir ve
  ekranda "Sunucu yanit vermedi" görünür. Aynı anahtarla yeniden gönderince sonucu alırsın; kalıcı çözüm çevrimdışı kuyruk olurdu.
- Firmware gerçek donanımda denenmedi; doğrulama PC benzetimi ve gerçek AVR derlemesi (flash/RAM) ile sınırlıdır ("Gömülü yazılım").
- Varsayılan anahtarlar ve veritabanı parolası (`DJANGO_SECRET_KEY`, `KOPRU_API_ANAHTARI`, `LOG_HMAC_ANAHTARI`, `POSTGRES_PASSWORD`) sadece demo içindir.
- Hash zinciri tek bir sıralı zincir olduğu için, yazan işlemler PostgreSQL'de bir danışma kilidiyle **sıraya girer** (aşağıdaki
  "PostgreSQL ve eşzamanlılık"). Bu doğruluk için bilinçli bir takastır; yatay ölçekleme için zincirin bölümlenmesi gerekir.

## Sıradaki fikirler

1. Kullanıcı ve grup yönetimini de onaya bağlamak.
2. İmzalı kartın gerçek donanımda çalışması: PN532 okuyucu + NTAG 424 DNA ve Arduino tarafında SDM okuma.
3. Çevrimdışı stand-in modda PIN: çipli kartta çevrimdışı PIN (EMV) ya da simülatörde "sunucuyu kes" düğmesi.
4. Yeniden eğitim (`ml_risk_egit --kaynak veritabani`) ve eşik raporu (`ml_risk_esik`) araç olarak hazır; yeterli gerçek gölge veri birikince bunları çalıştırıp eşiği seçmek ve ancak ondan sonra (ayrı, onaylı bir adımla) ML'yi karara katmayı değerlendirmek.
5. Provizyon (hold) için müşteri panelinde/ekstrede "kullanılabilir bakiye" satırı.
