"""İşlem ücreti (komisyon), ücret iadesi ve zarar kaydı: bankanın gelir ve zarar hesaplarına yazılan defter satırları.

Ücret ayrı bir `UCRET` işlemidir (ana işlemin satırlarına dokunulmaz): müşteri BORÇ, gelir hesabı ALACAK. Tarife ayardadır
(`UCRET_*`), varsayılan KAPALI; bir tarife değişikliği dağıtım işidir, panelden yapılmaz.

  * Havale: tutarın `UCRET_HAVALE_ORAN`'ı, en az `UCRET_HAVALE_EN_AZ`, en çok `UCRET_HAVALE_EN_COK`.
  * Nakit çekme: takvim ayında ilk `UCRET_UCRETSIZ_CEKME` çekme ücretsiz, sonrakiler `UCRET_CEKME`. Ters kaydedilen çekme sayılmaz.
  * Yatırma ücretsizdir.
  * İşlem tutarı + ücret kullanılabilir bakiyeyi aşamaz. Para teslim edilmeyip çekme TAM ters kaydedilirse ve havale/yatırma elle ters
    kaydedilirse ücret de iade edilir (`UCRET_IADE`); eksik vermede (KISMI) ücret kalır.

Zarar kaydı (`ZARAR`): ATM'den para çıktı ama müşteri borçlandırılamadı (çevrimdışı çekme, bakiye sonradan yetmedi). Nakit kasası
ALACAK, zarar hesabı BORÇ: kayıp, gerçek bir kayıt olarak defterde görünür ve mutabakatta izlenir.
"""
from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.utils import timezone

from . import ledger
from .hashlog import kayit_ekle
from .models import Hesap, HesapHareketi, Islem

SIFIR = Decimal("0.00")
HESAP_NOLARI = {Hesap.Tur.GELIR: "900001", Hesap.Tur.ZARAR: "900002"}


def _para(d):
    return f"{Decimal(d):.2f}"


def _kurus(d):
    return Decimal(d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def banka_hesabi(tur):
    """Gelir/zarar hesabını kilitli döndürür; yoksa kasa hesabının sahibi adına açar (zincir kilidi altında çağrılır)."""
    h = Hesap.objects.select_for_update().filter(tur=tur).first()
    if h is not None:
        return h
    kasa = Hesap.objects.filter(tur=Hesap.Tur.KASA).first()
    if kasa is None:
        return None
    return Hesap.objects.create(musteri=kasa.musteri, hesap_no=HESAP_NOLARI[tur], tur=tur,
                                acilis_bakiyesi=SIFIR, bakiye=SIFIR)


def ay_basi(an=None):
    yerel = timezone.localtime(an or timezone.now())
    return timezone.make_aware(datetime.combine(yerel.date().replace(day=1), time.min))


def aylik_cekme_sayisi(hesap, haric_islem=None):
    q = Islem.objects.filter(hesap=hesap, tur=Islem.Tur.CEKME, durum=Islem.Durum.UYGULANDI, tamamlanma__gte=ay_basi()
                             ).exclude(teslim=Islem.Teslim.GERI_ALINDI)
    if haric_islem is not None:
        q = q.exclude(pk=haric_islem.pk)
    return q.count()


def hesapla(hesap, tur, tutar, haric_islem=None):
    """Bu işlem için alınacak ücret (0.00 olabilir). Salt okunur."""
    if not settings.UCRET_ACIK:
        return SIFIR
    tutar = Decimal(tutar)
    if tur == Islem.Tur.HAVALE:
        ucret = min(max(_kurus(tutar * settings.UCRET_HAVALE_ORAN), settings.UCRET_HAVALE_EN_AZ), settings.UCRET_HAVALE_EN_COK)
        return _kurus(ucret)
    if tur == Islem.Tur.CEKME and aylik_cekme_sayisi(hesap, haric_islem) >= settings.UCRET_UCRETSIZ_CEKME:
        return _kurus(settings.UCRET_CEKME)
    return SIFIR


def yaz(islem, musteri, ucret):
    """Ana işlem uygulanırken ücreti yazar: müşteri BORÇ, gelir ALACAK. `musteri` kilitli hesap nesnesidir; bakiyesi bellekte
    güncellenir, KAYDETMEYİ çağıran yapar. transaction.atomic() içinde çağrılır. Ücret işlemini döner (gelir hesabı yoksa None)."""
    if ucret <= 0:
        return None
    gelir = banka_hesabi(Hesap.Tur.GELIR)
    if gelir is None:
        return None
    u = Islem.objects.create(hesap=islem.hesap, tur=Islem.Tur.UCRET, tutar=ucret, baslatan_uid=islem.baslatan_uid,
                             kaynak_islem=islem, terminal=islem.terminal)
    Y = HesapHareketi.Yon
    ledger.hareket_ekle(u, musteri, Y.BORC, ucret)
    ledger.hareket_ekle(u, gelir, Y.ALACAK, ucret)
    gelir.save(update_fields=["bakiye"])
    u.durum = Islem.Durum.UYGULANDI
    u.tamamlanma = timezone.now()
    u.save(update_fields=["durum", "tamamlanma"])
    kayit_ekle("ucret_alindi", {"ucret_islem_id": u.id, "islem_id": islem.id, "tutar": _para(ucret), "hesap_no": musteri.hesap_no})
    return u


def iade(orijinal, musteri):
    """Tam ters kaydedilen işlemin ücreti varsa iade eder (gelir BORÇ, müşteri ALACAK). `musteri` kilitli hesap nesnesi; kaydedilir.
    Ücret yoksa ya da zaten iade edilmişse None."""
    u = Islem.objects.filter(kaynak_islem=orijinal, tur=Islem.Tur.UCRET, durum=Islem.Durum.UYGULANDI).first()
    if u is None or Islem.objects.filter(kaynak_islem=u, tur=Islem.Tur.UCRET_IADE).exists():
        return None
    gelir = banka_hesabi(Hesap.Tur.GELIR)
    if gelir is None or gelir.bakiye < u.tutar:
        kayit_ekle("ucret_iadesi_yazilamadi", {"ucret_islem_id": u.id, "neden": "gelir hesabı yetersiz"})
        return None
    i = Islem.objects.create(hesap=orijinal.hesap, tur=Islem.Tur.UCRET_IADE, tutar=u.tutar, baslatan_uid=orijinal.baslatan_uid,
                             kaynak_islem=u, terminal=orijinal.terminal)
    Y = HesapHareketi.Yon
    ledger.hareket_ekle(i, gelir, Y.BORC, u.tutar)
    ledger.hareket_ekle(i, musteri, Y.ALACAK, u.tutar)
    gelir.save(update_fields=["bakiye"])
    musteri.save(update_fields=["bakiye"])
    i.durum = Islem.Durum.UYGULANDI
    i.tamamlanma = timezone.now()
    i.save(update_fields=["durum", "tamamlanma"])
    kayit_ekle("ucret_iade_edildi", {"iade_islem_id": i.id, "ucret_islem_id": u.id, "islem_id": orijinal.id, "tutar": _para(u.tutar),
                                     "hesap_no": musteri.hesap_no})
    return i


def zarar_yaz(basarisiz, neden):
    """Borçlandırılamayan (BASARISIZ) ama ATM'den para çıkmış nakit çekme için zarar kaydı: kasa ALACAK, zarar BORÇ.
    transaction.atomic() içinde çağrılır. Kasada yeterli nakit yoksa ya da kayıt zaten varsa yazmaz (None)."""
    if basarisiz.tur != Islem.Tur.CEKME or basarisiz.durum != Islem.Durum.BASARISIZ:
        return None
    if Islem.objects.filter(kaynak_islem=basarisiz, tur=Islem.Tur.ZARAR).exists():
        return None
    kasa = Hesap.objects.select_for_update().filter(tur=Hesap.Tur.KASA).first()
    zarar = banka_hesabi(Hesap.Tur.ZARAR)
    if kasa is None or zarar is None or kasa.bakiye < basarisiz.tutar:
        kayit_ekle("zarar_kaydi_yazilamadi", {"islem_id": basarisiz.id, "tutar": _para(basarisiz.tutar)})
        return None
    z = Islem.objects.create(hesap=basarisiz.hesap, tur=Islem.Tur.ZARAR, tutar=basarisiz.tutar, baslatan_uid=basarisiz.baslatan_uid,
                             kaynak_islem=basarisiz, terminal=basarisiz.terminal, ters_neden=str(neden)[:20])
    Y = HesapHareketi.Yon
    ledger.hareket_ekle(z, kasa, Y.ALACAK, basarisiz.tutar)
    ledger.hareket_ekle(z, zarar, Y.BORC, basarisiz.tutar)
    kasa.save(update_fields=["bakiye"])
    zarar.save(update_fields=["bakiye"])
    z.durum = Islem.Durum.UYGULANDI
    z.tamamlanma = timezone.now()
    z.save(update_fields=["durum", "tamamlanma"])
    kayit_ekle("zarar_kaydi", {"zarar_islem_id": z.id, "islem_id": basarisiz.id, "tutar": _para(basarisiz.tutar),
                               "hesap_no": basarisiz.hesap.hesap_no, "neden": str(neden)[:60]})
    return z
