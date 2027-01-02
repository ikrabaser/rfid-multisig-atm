#!/usr/bin/env python3
"""Arduino <-> Django kopru programi.

Arduino seri porttan satir satir komut yollar (KART|uid, PIN|uid|pin ...), bu program
bunlari Django API'ye cevirir ve cevabi tekrar seri porttan Arduino'ya yazar.
Protokolun tamami arduino/atm_terminal/atm_terminal.ino basindaki yorumda.

Hat cercevelemesi (protokol v2, bkz. cerceve.py): firmware her satiri "SS:yuk*CRC16" olarak yollar; bozuk cerceve
reddedilir, yeniden gonderilen ayni istek tekrar islenmez (onbellekten cevaplanir). Eski cercevesiz firmware de
cerceve gelene kadar calisir; --kati ile cercevesiz satirlar hic kabul edilmez.

Kullanim:
    python serial_bridge.py --port COM3 --terminal ATM-01     # gercek Arduino
    python serial_bridge.py --konsol                          # Arduino'suz, klavyeden dene

HTTPS (PIN trafigi sifreli gitsin):
    python serial_bridge.py --port COM3 --api https://127.0.0.1:8443 --ca-dosyasi rootCA.pem

Cevrimdisi davranis (store-and-forward):
    Sunucuya ulasilamazsa para islemleri YAPILMAZ ("Sunucu kapali"); cunku PIN dogrulayicilari ve
    bakiyeler yalnizca sunucuda durur. Cevrimdisiyken olanlar (kart okutma denemeleri, cevrimdisi
    kalma suresi) bir gunluk dosyasina yazilir ve baglanti gelince sunucuya yuklenir. Her satirin
    benzersiz bir kimligi vardir; ayni satir iki kez yuklense bile sunucuda bir kez kaydedilir.
    Gunluge PIN, token ya da tutar YAZILMAZ.

Ayarlar ortam degiskeniyle de verilebilir: KOPRU_API, KOPRU_API_ANAHTARI, KOPRU_TERMINAL.
Dikkat: Seri port ayni anda tek programda acik olabilir. Arduino IDE'nin Serial
Monitor'unu kapat.
"""
import argparse
import datetime
import json
import os
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests

try:
    from cerceve import Oturum, eski_komut_mu, cerceve_mi
    from standin import StandIn, YEREL_ID_TABANI
except ImportError:                      # paket olarak (bridge.serial_bridge) ice aktarilirsa
    from .cerceve import Oturum, eski_komut_mu, cerceve_mi
    from .standin import StandIn, YEREL_ID_TABANI

ESLEME = str.maketrans({"ı": "i", "İ": "I", "ß": "ss"})
TUR = {"C": "CEKME", "Y": "YATIRMA", "H": "HAVALE"}
TUR_KISA = {"CEKME": "Cek", "YATIRMA": "Yatir", "HAVALE": "Havale", "KASA_ACMA": "Kasa"}
KOMUTLAR = {"KART", "PIN", "PINDEGIS", "BAKIYE", "ISLEM", "BEKLEYEN", "DURUM", "ONAY", "KASAAC", "TESLIM"}
GIZLI_KOMUTLAR = {"PIN", "PINDEGIS", "ONAY", "BAKIYE", "ISLEM", "KASAAC"}  # konsola yazilirken ayrintilari gizlenir
YEREL_ADRESLER = {"127.0.0.1", "localhost", "::1"}
GELISTIRME_ANAHTARI = "gelistirme-kopru-anahtari"      # backend/kasa/settings.py KOPRU_API_ANAHTARI varsayilaniyla ayni

KUYRUK_VARSAYILAN = Path(__file__).with_name("cevrimdisi_kuyruk.jsonl")
STANDIN_VARSAYILAN = Path(__file__).with_name("standin_belge.json")
KUYRUK_MAKS = 1000            # dosya sismesin: en eski satirlar atilir
CEVRIMDISI_BEKLEME_SN = 5     # sunucuya ulasilamayinca bu sure boyunca hic denemeden "kapali" de
BOSALT_ARALIK_SN = 5
ZAMAN_ASIMI = (2, 3.5)        # (baglanti, okuma) sn. Arduino'nun bekleme suresinden KISA olmali
BELGE_DENEME_ARALIK_SN = 60   # stand-in belgesi yenilenemezse en erken bu sure sonra tekrar dene
NEGATIF_ARALIK_SN = 30         # bloke/iptal kart (negatif) listesi en az bu araliklarla tazelenir (cevrimiciyken)
TESLIM_ADLARI = {"A": "ALINDI", "H": "ALINMADI", "S": "SIKISTI", "K": "EKSIK"}


def ascii_yap(metin):
    """LCD Turkce karakter gostermez: ascii'ye cevir, '|' ve satir sonlarini temizle."""
    metin = str(metin).translate(ESLEME)
    metin = unicodedata.normalize("NFKD", metin).encode("ascii", "ignore").decode("ascii")
    return metin.replace("|", " ").replace("\n", " ").replace("\r", " ").strip()


def hata(mesaj):
    return "HATA|" + ascii_yap(mesaj)[:32]


def imza_alanlari(a, bas):
    """Komutun sonundaki istege bagli |sayac|mac (imzali kart, NTAG 424 DNA mantigi): API'ye aynen iletilir.
    RC522 imza uretemez; imza alani yoksa bos kalir ve sunucu moda gore karar verir (KART_IMZA_ZORUNLU)."""
    return {"sayac": a[bas], "mac": a[bas + 1]} if len(a) > bas + 1 else {}


def tutar_kisa(tutar):
    """'60000.00' -> '60000', '100.50' -> '100.50'"""
    return tutar[:-3] if tutar.endswith(".00") else tutar


def api_guvenli_mi(api):
    """PIN gonderilecek adres HTTPS olmali; duz HTTP yalnizca bu bilgisayarda kabul."""
    u = urlparse(api)
    return u.scheme == "https" or (u.hostname or "") in YEREL_ADRESLER


def anahtar_uyarisi(api, anahtar):
    """Gelistirme anahtariyla bu bilgisayar disindaki bir sunucuya baglanilirsa uyari metni, degilse None.

    Anahtar kodda yazili oldugu icin herkes bilir; yerel denemede sorun degil ama uzak sunucuya giderken kimlik dogrulama anlamsiz kalir.
    Yalnizca uyarir (baglanti engellenmez); anahtarin kendisi asla yazilmaz.
    """
    if not str(anahtar or "").startswith("gelistirme"):
        return None
    if (urlparse(api).hostname or "") in YEREL_ADRESLER:
        return None
    return ("UYARI: bu bilgisayar disindaki bir sunucuya gelistirme varsayilani kopru anahtariyla baglaniliyor. "
            "Anahtar kodda yazili oldugu icin herkes bilir; KOPRU_API_ANAHTARI ortam degiskeniyle (ya da --anahtar) kendi gizli degerini ver.")


class Kuyruk:
    """Gunluk satirlarini bir JSON-lines dosyasinda tutar."""

    def __init__(self, yol):
        self.yol = Path(yol)

    def _oku(self):
        try:
            satirlar = self.yol.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        girdiler = []
        for s in satirlar:
            try:
                girdiler.append(json.loads(s))
            except ValueError:
                continue
        return girdiler

    def _yaz(self, girdiler):
        self.yol.write_text("".join(json.dumps(g, ensure_ascii=False) + "\n" for g in girdiler),
                            encoding="utf-8")

    def ekle(self, girdi):
        girdiler = self._oku()
        girdiler.append(girdi)
        self._yaz(girdiler[-KUYRUK_MAKS:])

    def ilk(self, n):
        return self._oku()[:n]

    def sil_ilk(self, n):
        self._yaz(self._oku()[n:])

    def bos_mu(self):
        return not self._oku()


class Kopru:
    def __init__(self, api, anahtar, ca_dosyasi=None, terminal="ATM-01", kuyruk_yolu=KUYRUK_VARSAYILAN, standin_yolu=None):
        self.api = api.rstrip("/")
        self.standin = StandIn(standin_yolu) if standin_yolu else None   # cevrimdisi (stand-in) mod: yalnizca istenirse
        self._son_negatif_denemesi = float("-inf")                         # negatif liste en son ne zaman istendi
        self._standin_dolu = False                                        # gunlukte yuklenmemis stand-in satiri var mi
        self._son_belge_denemesi = -BELGE_DENEME_ARALIK_SN
        self.oturum = requests.Session()
        self.oturum.headers.update({"X-Kopru-Anahtari": anahtar, "X-Terminal-Id": terminal})
        if ca_dosyasi:
            self.oturum.verify = ca_dosyasi  # ornegin mkcert'in rootCA.pem'i
        self.kuyruk = Kuyruk(kuyruk_yolu)
        self._kuyruk_dolu = not self.kuyruk.bos_mu()   # onceki calismadan kalan satirlar olabilir
        self._standin_dolu = any(str(g.get("olay", "")).startswith("standin_") for g in self.kuyruk._oku())
        self._cevrimdisi = False
        self._cevrimdisi_basi = 0.0
        self._son_hata = 0.0
        self._son_bosaltma = 0.0
        self._son_istek = ("", 0.0)
        self._nabiz_calisiyor = threading.Lock()

    # ------------------------------------------------------------ heartbeat

    def nabiz(self):
        """Terminalin PING/HELLO'sunu sunucuya heartbeat olarak iletir. Arka planda, kuyruga ve cevrimdisi durumuna DOKUNMADAN:
        sunucu yanitsiz olsa bile PONG gecikmesin (aksi halde terminal koprunun da kopuk oldugunu sanir)."""
        if not self._nabiz_calisiyor.acquire(blocking=False):
            return                                   # onceki heartbeat sürüyor
        def is_():
            try:
                self.oturum.post(f"{self.api}/api/heartbeat/", json={}, timeout=ZAMAN_ASIMI)
            except requests.RequestException:
                pass                                 # sunucu yok: izleme zaten sessizligi vaka olarak kaydeder
            finally:
                self._nabiz_calisiyor.release()
        threading.Thread(target=is_, daemon=True).start()

    # ------------------------------------------------------------ cevrimdisi gunluk

    def _gunluk(self, olay, veri=None):
        kimlik = uuid.uuid4().hex
        self.kuyruk.ekle({
            "id": kimlik,
            "zaman": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "olay": olay,
            "veri": veri or {},
        })
        self._kuyruk_dolu = True
        if olay.startswith("standin_"):
            self._standin_dolu = True
        return kimlik

    def _cevrimdisi_basladi(self):
        self._son_hata = time.monotonic()
        if not self._cevrimdisi:
            self._cevrimdisi = True
            self._cevrimdisi_basi = self._son_hata
            self._gunluk("cevrimdisi_basladi")

    def _cevrimdisi_bitti(self):
        if self._cevrimdisi:
            self._cevrimdisi = False
            self._gunluk("cevrimdisi_bitti", {"sure_sn": int(time.monotonic() - self._cevrimdisi_basi)})
        self._kuyrugu_bosalt()

    def _cevrimdisi_istegi_kaydet(self, komut, a):
        """Cevrimdisiyken gelen istegi denetim icin kaydeder (PIN/token/tutar YOK)."""
        simdi = time.monotonic()
        if self._son_istek[0] == komut and simdi - self._son_istek[1] < 3:
            return  # Arduino'nun hizli yeniden denemeleri tek satir sayilir
        self._son_istek = (komut, simdi)
        veri = {"komut": komut}
        if komut == "KART" and a:
            veri["uid"] = a[0][:20]
        self._gunluk("cevrimdisi_istek", veri)

    def _kuyrugu_bosalt(self, zorla=False):
        if not self._kuyruk_dolu:
            return
        simdi = time.monotonic()
        if not zorla and simdi - self._son_bosaltma < BOSALT_ARALIK_SN:
            return
        self._son_bosaltma = simdi
        while True:
            grup = self.kuyruk.ilk(100)
            if not grup:
                self._kuyruk_dolu = False
                self._standin_dolu = False
                return
            try:
                r = self.oturum.post(f"{self.api}/api/terminal-gunlugu/", json={"girdiler": grup},
                                     timeout=ZAMAN_ASIMI)
            except requests.RequestException:
                return
            if r.status_code == 200:
                self.kuyruk.sil_ilk(len(grup))
            elif r.status_code == 400:
                print("[kopru] Sunucu gunluk grubunu reddetti, grup atiliyor", file=sys.stderr)
                self.kuyruk.sil_ilk(len(grup))
            else:
                return  # 401/403/5xx: sunucu hazir olunca tekrar denenir

    # ------------------------------------------------------------ API

    def _post(self, yol, veri):
        if self._cevrimdisi and time.monotonic() - self._son_hata < CEVRIMDISI_BEKLEME_SN:
            return {"ok": False, "hata": "Sunucu kapali", "cevrimdisi": True}
        try:
            r = self.oturum.post(f"{self.api}{yol}", json=veri, timeout=ZAMAN_ASIMI)
        except requests.exceptions.SSLError:
            return {"ok": False, "hata": "TLS sertifikasi gecersiz"}
        except requests.exceptions.ConnectionError:   # baglanti kurulamadi / zaman asimi: sunucu yok
            self._cevrimdisi_basladi()
            return {"ok": False, "hata": "Sunucu kapali", "cevrimdisi": True}
        except requests.exceptions.ReadTimeout:
            # Sunucu ulasilabilir ama gec cevap verdi: istek uygulanmis olabilir. Cevrimdisi sayma,
            # Arduino ayni idempotency anahtariyla tekrar dener ve sonucu alir.
            return {"ok": False, "hata": "Sunucu yanitsiz"}
        except requests.RequestException:
            return {"ok": False, "hata": "Sunucu hatasi"}
        self._cevrimdisi_bitti()
        try:
            return r.json()
        except ValueError:
            return {"ok": False, "hata": f"Sunucu hatasi {r.status_code}"}

    def isle(self, satir):
        """Arduino satirini isler, Arduino'ya yazilacak cevap satirini dondurur."""
        parca = satir.strip().split("|")
        komut = parca[0].upper()
        if not self._cevrimdisi:
            # onceki calismadan kalan satirlar varsa yukle; stand-in satiri varsa hemen (sunucu sayaci, cevrimdisi okutmayi once gormeli)
            self._kuyrugu_bosalt(zorla=self._standin_dolu)
        try:
            yerel = self._standin_yerel(komut, parca[1:])
            if yerel is not None:
                return yerel
            if komut == "KART" and self.standin and not self._cevrimdisi:
                self._belge_yenile()
                self._negatif_yenile()
            cevap = self._isle(komut, parca[1:])
            if cevap.startswith("HATA|Sunucu kapali"):
                self._cevrimdisi_istegi_kaydet(komut, parca[1:])
                ozel = self._standin_cevrimdisi(komut, parca[1:])
                if ozel is not None:
                    return ozel
        except (IndexError, ValueError, KeyError):
            return hata("Gecersiz komut")
        return cevap

    # ------------------------------------------------------------ cevrimdisi (stand-in) mod

    def _belge_yenile(self):
        """Belge yok/bitti/yarisini gecti ise sunucudan yenisini ister (yalnizca cevrimiciyken, gunluk bosken)."""
        if self._kuyruk_dolu or not self.standin.yenilenmeli_mi():
            return
        simdi = time.monotonic()
        if simdi - self._son_belge_denemesi < BELGE_DENEME_ARALIK_SN:
            return
        self._son_belge_denemesi = simdi
        r = self._post("/api/standin/belge/", {})
        if r.get("ok") and isinstance(r.get("belge"), dict):
            self.standin.belge_kaydet(r["belge"])
            self._son_negatif_denemesi = time.monotonic()

    def _negatif_yenile(self):
        """Bloke/iptal kart listesini sunucudan tazeler (çevrimiçiyken, en çok NEGATIF_ARALIK_SN'de bir): çevrimdışı terminal güncel kalır."""
        if not self.standin or self._kuyruk_dolu or self.standin.belge() is None:
            return
        simdi = time.monotonic()
        if simdi - self._son_negatif_denemesi < NEGATIF_ARALIK_SN:
            return
        self._son_negatif_denemesi = simdi
        r = self._post("/api/standin/negatif/", {})
        if r.get("ok"):
            self.standin.negatif_kaydet(r.get("negatif"))

    def _standin_cevrimdisi(self, komut, a):
        """Sunucu kapaliyken KART/PIN: belgedeki imzali kart cevrimdisi kabul edilir (PIN dogrulanamaz, bkz. standin.py)."""
        if not self.standin:
            return None
        if komut == "KART" and len(a) > 2 and self.standin.kart_dogrula(a[0].lower(), a[1], a[2]):
            return "TIP|MUSTERI"
        if komut == "PIN" and len(a) > 3 and self.standin.kart_dogrula(a[0].lower(), a[2], a[3]):
            return f"GIRIS|{self.standin.giris(a[0].lower())}|Musteri"
        return None

    def _standin_yerel(self, komut, a):
        """Yerel token/islem numarasiyla gelen komutlar sunucu geri gelmis olsa bile yerelde biter (sunucu bu kimlikleri tanimaz)."""
        s = self.standin
        if not s or not a:
            return None
        if komut in ("ISLEM", "BAKIYE", "PINDEGIS") and s.yerel_token_mu(a[0]):
            if komut == "BAKIYE":
                return hata("Cevrimdisi bakiye yok")
            if komut == "PINDEGIS":
                return hata("Cevrimdisi PIN degismez")
            if a[1].upper() != "C":
                return hata("Cevrimdisi sadece cekme")
            sonuc, yerel, kayit = s.cekme(a[0], a[2], a[4] if len(a) > 4 else "")
            if sonuc == "hata":
                return hata(yerel)
            if kayit:
                s.kayit_baglandi(yerel, self._gunluk("standin_islem", kayit))
            return f"TAMAM|Cevrimdisi|{yerel}|"
        if komut == "TESLIM" and a[0].isdigit() and int(a[0]) >= YEREL_ID_TABANI:
            durum = a[1].upper() if len(a) > 1 else ""
            verilen = a[2] if len(a) > 2 else ""
            sonuc, kayit_id, cevap = s.teslim(a[0], durum, verilen)
            if sonuc == "hata":
                return hata(kayit_id)
            veri = {"kayit": kayit_id, "durum": TESLIM_ADLARI[durum]}
            if verilen:
                veri["verilen"] = verilen
            self._gunluk("standin_teslim", veri)
            return f"TESLIM|{cevap[0]}|{cevap[1]}"
        return None

    def _isle(self, komut, a):
        if komut == "KART":
            r = self._post("/api/kart/", {"uid": a[0], **imza_alanlari(a, 1)})
            return f"TIP|{r['tip']}" if r.get("ok") else hata(r.get("hata", "Hata"))

        if komut == "PIN":
            r = self._post("/api/giris/", {"uid": a[0], "pin": a[1], **imza_alanlari(a, 2)})
            if not r.get("ok"):
                return hata(r.get("hata", "Hata"))
            return f"GIRIS|{r['token']}|{ascii_yap(r['ad'])[:16]}"

        if komut == "PINDEGIS":
            r = self._post("/api/pin-degistir/", {"token": a[0], "eski": a[1], "yeni": a[2]})
            return "PINDEGIS|TAMAM" if r.get("ok") else hata(r.get("hata", "Hata"))

        if komut == "BAKIYE":
            r = self._post("/api/bakiye/", {"token": a[0]})
            return f"BAKIYE|{r['bakiye']}" if r.get("ok") else hata(r.get("hata", "Hata"))

        if komut == "ISLEM":
            # ISLEM|token|tur|tutar|hedef|anahtar   (hedef ve anahtar bos olabilir; tutar kurus icerebilir)
            token, tur, tutar = a[0], TUR[a[1].upper()], a[2]
            hedef = a[3] if len(a) > 3 else ""
            anahtar = a[4] if len(a) > 4 else ""
            r = self._post("/api/islem/", {"token": token, "tur": tur, "tutar": tutar,
                                           "hedef": hedef, "anahtar": anahtar})
            if not r.get("ok"):
                return hata(r.get("hata", "Hata"))
            if r["durum"] == "onay_bekliyor":
                return f"BEKLE|{r['talep_id']}|{r['gereken']}"
            if not r.get("basarili", True):
                return hata("Islem basarisiz")
            return f"TAMAM|{r['bakiye']}|{r['islem_id']}|{r.get('dagitim', '')}"

        if komut == "KASAAC":
            r = self._post("/api/kasa-ac/", {"uid": a[0], "pin": a[1], **imza_alanlari(a, 2)})
            if not r.get("ok"):
                return hata(r.get("hata", "Hata"))
            return f"BEKLE|{r['talep_id']}|{r['gereken']}"

        if komut == "BEKLEYEN":
            r = self._post("/api/bekleyen/", {})
            if not r.get("ok"):
                return hata(r.get("hata", "Hata"))
            t = r.get("talep")
            if not t:
                return "BEKLEYEN|YOK"
            tutar = "ac" if t["tur"] == "KASA_ACMA" else tutar_kisa(t["tutar"])
            return (f"BEKLEYEN|{t['talep_id']}|{TUR_KISA.get(t['tur'], t['tur'])}|"
                    f"{tutar}|{t['verilen']}|{t['gereken']}")

        if komut == "DURUM":
            r = self._post("/api/talep/", {"talep_id": int(a[0])})
            if not r.get("ok"):
                return hata(r.get("hata", "Hata"))
            ust = 1 if r["ust_yetkili_gerekli"] else 0
            return (f"DURUM|{r['verilen']}|{r['gereken']}|{r['durum']}|{r['kalan_sn']}|{ust}|{r['tur']}|"
                    f"{r['islem_id']}|{r.get('dagitim', '')}")

        if komut == "TESLIM":
            # TESLIM|islemId|A (para alindi) | H (alinmadi: para geri cekildi) | S (sikisti, para verilmedi)
            #                         | K|200x8+100x1 (eksik verildi: fiilen verilen banknotlar)
            durum = {"A": "ALINDI", "H": "ALINMADI", "S": "SIKISTI", "K": "EKSIK"}[a[1].upper()]
            r = self._post("/api/teslim/", {"islem_id": int(a[0]), "durum": durum,
                                            "verilen": a[2] if len(a) > 2 else ""})
            if not r.get("ok"):
                return hata(r.get("hata", "Hata"))
            return f"TESLIM|{r['teslim']}|{r.get('iade', '')}"

        if komut == "ONAY":
            karar = "RED" if a[3].upper() == "H" else "ONAY"
            r = self._post("/api/onay/", {"talep_id": int(a[0]), "uid": a[1], "pin": a[2], "karar": karar,
                                           **imza_alanlari(a, 4)})
            if not r.get("ok"):
                return hata(r.get("hata", "Hata"))
            return f"ONAY|{r['verilen']}|{r['gereken']}|{r['durum']}"

        return hata("Bilinmeyen komut")


def _gorunen(yuk):
    """PIN ve token loga yazilmasin."""
    komut = yuk.split("|")[0].upper()
    return komut + "|..." if komut in GIZLI_KOMUTLAR else yuk


def _yuk_ve_cevap_logu(oturum_isle):
    """Oturum.isle sarmalayici: islenen komutu (gizlenmis) ve cevabin turunu yazar."""
    def sarmal(yuk):
        cevap = oturum_isle(yuk)
        print(f"{_gorunen(yuk)}  ->  {cevap.split('|')[0]}")
        return cevap
    return sarmal


def konsol_dongusu(kopru, kati=False):
    print("Konsol modu: Arduino komutlarını yaz (örn. KART|a0a0a001; çerçeveli de olur). Çıkış: Ctrl+C", file=sys.stderr)
    oturum = Oturum(kopru.isle, kati=kati, nabiz=kopru.nabiz)
    for satir in sys.stdin:
        satir = satir.strip()
        if satir:
            cevap = oturum.satir_isle(satir)
            if cevap is not None:
                print(cevap, flush=True)


def seri_dongusu(kopru, port, baud, kati=False):
    import serial  # pyserial

    oturum = Oturum(_yuk_ve_cevap_logu(kopru.isle), kati=kati, nabiz=kopru.nabiz)
    # serial_for_url: COM3 / /dev/ttyUSB0 gibi adlari da, rfc2217://localhost:4000 (Wokwi) gibi URL'leri de acar
    with serial.serial_for_url(port, baudrate=baud, timeout=1) as sp:
        print(f"{port} açıldı, Arduino'nun açılması bekleniyor...", file=sys.stderr)
        time.sleep(2)  # port acilinca Uno resetlenir
        sp.reset_input_buffer()
        print("Hazır. Çıkış: Ctrl+C", file=sys.stderr)
        while True:
            ham = sp.readline()
            if not ham:
                continue
            satir = ham.decode("ascii", errors="ignore").strip()
            if not satir:
                continue
            if not cerceve_mi(satir) and not eski_komut_mu(satir):
                print(f"[arduino] {satir}")          # firmware'in hata ayiklama yazilari ya da bozuk satir
            cevap = oturum.satir_isle(satir)         # cerceve gibi bozuk satira NAK doner, digerleri yoksayilir
            if cevap is not None:
                sp.write((cevap + "\n").encode("ascii", "ignore"))


def main():
    ap = argparse.ArgumentParser(description="Arduino <-> Django koprusu")
    ap.add_argument("--port", help="Seri port (Windows: COM3, Linux: /dev/ttyUSB0, Wokwi: rfc2217://localhost:4000)")
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--api", default=os.environ.get("KOPRU_API", "http://127.0.0.1:8000"))
    ap.add_argument("--anahtar", default=os.environ.get("KOPRU_API_ANAHTARI", GELISTIRME_ANAHTARI))
    ap.add_argument("--terminal", default=os.environ.get("KOPRU_TERMINAL", "ATM-01"),
                    help="Bu terminalin kodu (sunucuda kayitli olmali, ornegin ATM-01)")
    ap.add_argument("--kuyruk", default=str(KUYRUK_VARSAYILAN), help="Cevrimdisi gunluk dosyasi")
    ap.add_argument("--standin", action="store_true", default=os.environ.get("KOPRU_STANDIN", "") in ("1", "true", "evet"),
                    help="Cevrimdisi (stand-in) mod: sunucu kapaliyken belgedeki limitler icinde imzali kartla kucuk nakit cekme. "
                         "Sunucuda STANDIN_ACIK de acik olmali")
    ap.add_argument("--standin-dosyasi", default=str(STANDIN_VARSAYILAN), help="Stand-in belge/sayac durum dosyasi")
    ap.add_argument("--ca-dosyasi", help="Kendi imzali/mkcert sertifikasi icin kok sertifika (rootCA.pem)")
    ap.add_argument("--guvensiz-http", action="store_true",
                    help="Bu bilgisayar disindaki bir adrese DUZ HTTP ile baglanmaya izin ver (PIN acikta gider!)")
    ap.add_argument("--konsol", action="store_true", help="Seri port yerine klavyeden komut oku")
    ap.add_argument("--kati", action="store_true",
                    help="Yalnizca cerceveli (CRC'li, protokol v2) satirlari kabul et; eski cercevesiz firmware calismaz")
    args = ap.parse_args()

    if not api_guvenli_mi(args.api) and not args.guvensiz_http:
        ap.error("PIN'ler bu adrese duz HTTP ile gonderilirdi. https:// kullan "
                 "(bkz. backend/https_sunucu.py) ya da bilerek --guvensiz-http ver.")

    uyari = anahtar_uyarisi(args.api, args.anahtar)
    if uyari:
        print(uyari, file=sys.stderr)
    kopru = Kopru(args.api, args.anahtar, args.ca_dosyasi, args.terminal, args.kuyruk,
                  standin_yolu=args.standin_dosyasi if args.standin else None)
    try:
        if args.konsol:
            konsol_dongusu(kopru, args.kati)
        elif args.port:
            seri_dongusu(kopru, args.port, args.baud, args.kati)
        else:
            ap.error("--port COMx ya da --konsol ver")
    except KeyboardInterrupt:
        print("\nKapatıldı.", file=sys.stderr)


if __name__ == "__main__":
    main()
