"""Kart yaşam döngüsü: kayıp/çalıntı bildirimi, geçici blokaj, son kullanma, yenileme ve çevrimdışı terminaller için negatif liste.

Gerçek bankalardaki gibi: koruyucu işlem (bloke) ANINDA ve tek kişiyle yapılır, geri alma ağırdır.
  * `bloke_et`: kayıp/çalıntı/geçici. `bloke` alanı true olur, durum yazılır, hash zincirine `kart_yasam_bloke` (bloke: true) düşer;
    böylece bloke_butunlugu.py beklenen durumu logdan türetir (veritabanından sessizce kaldırılamaz). Müşteriye SMS gider, karta ayrılmış
    çevrimdışı (stand-in) limitleri serbest kalır.
  * Geçici blokaj, mevcut BLOKE_KALDIR talebiyle açılır. KAYIP, CALINTI ve YENILENDI kartların blokesi HİÇBİR yolla açılmaz; müşteri
    yeni kart alır (KART_YENILE talebi: yeni kart + yeni PIN, eski kart kalıcı iptal).
  * Son kullanma tarihi (`Kart.son_kullanma`) geçen kart terminalde, girişte ve stand-in belgesinde kabul edilmez. Boşsa süresiz.
  * Negatif liste: çevrimdışı çalışabilen terminale (köprü) bloke/iptal/süresi dolmuş kartlar bildirilir (`negatif_liste`); terminal
    bu kartı belge içinde olsa bile çevrimdışı reddeder. Listeyi alamamış terminalin kabul ettiği işlem yüklemede `iptal_edilmis_kart`
    uyarısıyla yöneticilere bildirilir (risk bankada kalır).
"""
import datetime

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import bildirim, kilit, provizyon
from .hashlog import kayit_ekle
from .models import Kart, StandInKart, uid_duzelt

KALICI = (Kart.Durum.KAYIP, Kart.Durum.CALINTI, Kart.Durum.YENILENDI)
NEDENLER = {"KAYIP": Kart.Durum.KAYIP, "CALINTI": Kart.Durum.CALINTI, "GECICI": Kart.Durum.GECICI_BLOKE}


class KartYasamHatasi(Exception):
    def __init__(self, mesaj, kod="hata"):
        super().__init__(mesaj)
        self.mesaj = mesaj
        self.kod = kod


def bugun():
    return timezone.localdate()


def yeni_son_kullanma(baslangic=None):
    """Bugünden KART_GECERLILIK_YIL yıl sonrasının aynı günü (29 Şubat'ta 28 Şubat)."""
    b = baslangic or bugun()
    try:
        return b.replace(year=b.year + settings.KART_GECERLILIK_YIL)
    except ValueError:
        return b.replace(year=b.year + settings.KART_GECERLILIK_YIL, day=28)


def suresi_doldu_mu(kart):
    """Son kullanma tarihi geçmişse True (tarihin kendisi geçerlidir). Tarih boşsa süresiz."""
    return bool(kart.son_kullanma and kart.son_kullanma < bugun())


def kalici_iptal_mi(kart):
    return kart.durum in KALICI


def _standin_limitlerini_serbest_birak(kart):
    for sk in StandInKart.objects.select_for_update().filter(kart=kart, provizyon__isnull=False, belge__durum="AKTIF"):
        provizyon.standin_serbest(sk.provizyon_id)


def bloke_et(uid, neden, yapan, aciklama):
    """Kartı hemen bloke eder. neden: KAYIP | CALINTI | GECICI. Döner: güncel Kart. Hata: KartYasamHatasi."""
    neden = str(neden or "").upper()
    yapan, aciklama = (yapan or "").strip(), (aciklama or "").strip()
    if neden not in NEDENLER:
        raise KartYasamHatasi("Neden KAYIP, CALINTI ya da GECICI olmalı", "neden")
    if not yapan or len(aciklama) < 5:
        raise KartYasamHatasi("Yapan ve en az 5 karakterlik açıklama zorunlu", "aciklama")
    with transaction.atomic():
        kilit.zincir_kilidi()
        kart = Kart.objects.select_for_update().select_related("hesap__musteri").filter(uid=uid_duzelt(uid)).first()
        if kart is None:
            raise KartYasamHatasi("Kart bulunamadı", "yok")
        if kart.durum == Kart.Durum.YENILENDI:
            raise KartYasamHatasi("Kart zaten yenilenmiş (iptal); yerine verilen kart bloke edilebilir", "kalici")
        yeni = NEDENLER[neden]
        if kart.durum == yeni and kart.bloke:
            raise KartYasamHatasi(f"Kart zaten {kart.get_durum_display().lower()} olarak bloke", "zaten")
        if kart.durum in (Kart.Durum.KAYIP, Kart.Durum.CALINTI) and yeni == Kart.Durum.GECICI_BLOKE:
            raise KartYasamHatasi("Kayıp/çalıntı bildirilen kart geçici blokaja çevrilemez", "kalici")
        kart.bloke, kart.durum, kart.durum_zamani = True, yeni, timezone.now()
        kart.save(update_fields=["bloke", "durum", "durum_zamani"])
        _standin_limitlerini_serbest_birak(kart)
        kayit_ekle("kart_yasam_bloke", {"kimlik": kart.uid, "bloke": True, "neden": neden, "kart_id": kart.id,
                                        "hesap_no": kart.hesap.hesap_no, "yapan": yapan[:60], "aciklama": aciklama[:120]})
    bildirim.kart_yasam_sms(kart, neden)
    return kart


def iptal_et_yenilenen(eski, yeni):
    """KART_YENILE uygulanırken (zincir kilidi ve transaction altında): eski kartı kalıcı iptal eder, yerine verilen kartı bağlar."""
    eski.bloke, eski.durum, eski.durum_zamani, eski.yenileyen_kart = True, Kart.Durum.YENILENDI, timezone.now(), yeni
    eski.save(update_fields=["bloke", "durum", "durum_zamani", "yenileyen_kart"])
    _standin_limitlerini_serbest_birak(eski)
    kayit_ekle("kart_yasam_bloke", {"kimlik": eski.uid, "bloke": True, "neden": "YENILENDI", "kart_id": eski.id,
                                    "hesap_no": eski.hesap.hesap_no, "yeni_kart_id": yeni.id})


def negatif_liste():
    """Çevrimdışı terminalin reddedeceği kartların UID'leri: bloke, iptal ya da süresi dolmuş; yalnızca imzalı okutma yapmış
    (stand-in'e girebilecek) kartlar. Sıralı ve tekrarsız."""
    bugun_ = bugun()
    uidler = set()
    for k in Kart.objects.filter(imza_sayaci__gt=0).only("uid", "bloke", "durum", "son_kullanma"):
        if k.bloke or k.durum != Kart.Durum.AKTIF or (k.son_kullanma and k.son_kullanma < bugun_):
            uidler.add(k.uid)
    return sorted(uidler)


def yaklasan_sure_dolumu(gun=60):
    """Son kullanma tarihi bugünden `gun` gün içinde dolacak (ya da dolmuş) aktif kartlar."""
    sinir = bugun() + datetime.timedelta(days=int(gun))
    return Kart.objects.select_related("hesap__musteri").filter(
        durum=Kart.Durum.AKTIF, son_kullanma__isnull=False, son_kullanma__lte=sinir).order_by("son_kullanma", "id")
