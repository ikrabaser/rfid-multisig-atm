"""Ön provizyon (hold): paranın bakiyeden düşmeden ayrılması.

  kullanilabilir = bakiye - aktif provizyonlar

Bakiye ve defter DEĞİŞMEZ (mutabakat bozulmaz); yalnızca harcanabilir tutar azalır. İki yerde kullanılır:
  1. Otomatik: onay bekleyen çekme/havale, onaylar toplanırken parayı tutar (aksi halde müşteri aynı parayı o sırada
     başka yerde harcayabilirdi). Onayda işlem uygulanırken, red ya da süre aşımında serbest kalır.
  2. Elle (`provizyon` komutu): açıklamalı, süreli ayırma. Tahsil edilirken (<= ayrılan tutar) havale olarak yazılır,
     kalan serbest kalır; ya da serbest bırakılır / süresi dolar.
Her adım hash zincirine yazılır. Çağıranlar, hesap satırı kilitliyken (transaction.atomic içinde) çağırmalıdır.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from .hashlog import kayit_ekle
from .models import Hesap, Islem, Provizyon

SIFIR = Decimal("0.00")


class ProvizyonHatasi(Exception):
    def __init__(self, mesaj, kod="hata"):
        super().__init__(mesaj)
        self.mesaj, self.kod = mesaj, kod


def _para(d):
    return f"{Decimal(d):.2f}"


def _simdi():
    return timezone.now()


def aktif_toplam(hesap, haric_islem=None):
    """Hesaptaki aktif provizyonların toplamı. `haric_islem`: o işlemin kendi provizyonu sayılmaz."""
    q = Provizyon.objects.filter(hesap=hesap, durum=Provizyon.Durum.AKTIF)
    if haric_islem is not None:
        q = q.exclude(islem=haric_islem)
    return q.aggregate(t=Sum(F("tutar") - F("tahsil_tutari")))["t"] or SIFIR   # kismi tahsil edilen (stand-in) dusulur


def kullanilabilir(hesap, haric_islem=None):
    """Harcanabilir tutar. Eksiye düşmez (bakiye sonradan azaldıysa 0)."""
    return max(SIFIR, hesap.bakiye - aktif_toplam(hesap, haric_islem))


def kalan(p):
    """Provizyonda hâlâ tutulan tutar (kısmen tahsil edilmişse fark)."""
    return p.tutar - p.tahsil_tutari


def kismi_tahsil(provizyon_id, tutar):
    """Stand-in provizyonundan `tutar` kadarını (en çok kalan kadar) tahsil sayar; kalan 0 olursa provizyon kapanır.
    Hesap satırı kilitliyken (atomic içinde) çağrılır. Tahsil edilen tutarı döndürür (provizyon yoksa/kapalıysa 0)."""
    p = Provizyon.objects.select_for_update().filter(id=provizyon_id, durum=Provizyon.Durum.AKTIF,
                                                     tur=Provizyon.Tur.STANDIN).first()
    if p is None:
        return SIFIR
    alinan = min(Decimal(tutar), kalan(p))
    p.tahsil_tutari += alinan
    if kalan(p) <= 0:
        _kapat(p, Provizyon.Durum.TAHSIL)
    else:
        p.save(update_fields=["tahsil_tutari"])
    kayit_ekle("provizyon_kismi_tahsil", {"provizyon_id": p.id, "hesap_no": p.hesap.hesap_no, "tahsil": _para(alinan),
                                           "kalan": _para(kalan(p))})
    return alinan


def standin_ac(hesap, tutar, belge_id, terminal_kodu, son_tarih):
    """Stand-in belgesi için kart hesabında `tutar` ayırır (hesap kilitliyken çağrılır). Kullanılabilir yetmiyorsa, ayrılabilen
    en büyük 10 TL'nin katını ayırır; 10 TL'den azsa None döner."""
    uygun = (kullanilabilir(hesap) // 10) * 10
    tutar = min(Decimal(tutar), uygun)
    if tutar < 10:
        return None
    p = Provizyon.objects.create(hesap=hesap, tutar=tutar, tur=Provizyon.Tur.STANDIN, aciklama=f"StandIn {terminal_kodu} {belge_id[:8]}",
                                 yapan="sistem", son_tarih=son_tarih)
    kayit_ekle("provizyon_acildi", {"provizyon_id": p.id, "hesap_no": hesap.hesap_no, "tutar": _para(tutar),
                                    "tur": p.tur, "belge": belge_id[:8], "terminal": terminal_kodu})
    return p


def standin_serbest(provizyon_id, olay="provizyon_serbest"):
    """Belge yenilenince/iptal edilince kalan tutarı serbest bırakır."""
    p = Provizyon.objects.select_for_update().select_related("hesap").filter(
        id=provizyon_id, durum=Provizyon.Durum.AKTIF, tur=Provizyon.Tur.STANDIN).first()
    if p is None:
        return
    _kapat(p, Provizyon.Durum.SERBEST)
    kayit_ekle(olay, {"provizyon_id": p.id, "hesap_no": p.hesap.hesap_no, "tutar": _para(kalan(p)), "tur": p.tur})


def _kapat(p, durum, **ek):
    p.durum = durum
    p.kapanma = _simdi()
    for k, v in ek.items():
        setattr(p, k, v)
    p.save()


def onay_icin_ac(islem):
    """Onay bekleyen çekme/havale için otomatik provizyon (hesap kilitliyken çağrılır). Tutar zaten kullanılabilirden
    kontrol edilmiştir."""
    p = Provizyon.objects.create(hesap_id=islem.hesap_id, tutar=islem.tutar, tur=Provizyon.Tur.ONAY_BEKLEYEN,
                                 islem=islem, aciklama=f"Onay bekleyen {islem.tur} #{islem.id}", yapan="sistem")
    kayit_ekle("provizyon_acildi", {"provizyon_id": p.id, "hesap_no": islem.hesap.hesap_no, "tutar": _para(p.tutar),
                                    "tur": p.tur, "islem_id": islem.id})
    return p


def islem_icin_kapat(islem, durum, olay):
    """İşlemin onay provizyonunu kapatır (yoksa sessizce geçer). durum: TAHSIL (uygulandı) / SERBEST (red) /
    SURESI_DOLDU. Kapatılan provizyon varsa döner."""
    p = Provizyon.objects.select_for_update().filter(
        islem=islem, tur=Provizyon.Tur.ONAY_BEKLEYEN, durum=Provizyon.Durum.AKTIF).first()
    if p is None:
        return None
    _kapat(p, durum, tahsil_tutari=p.tutar if durum == Provizyon.Durum.TAHSIL else SIFIR)
    kayit_ekle(olay, {"provizyon_id": p.id, "hesap_no": p.hesap.hesap_no, "tutar": _para(p.tutar), "islem_id": islem.id})
    return p


def ac(hesap_no, tutar, yapan, aciklama, gun=None):
    """Elle provizyon. Döner: Provizyon."""
    yapan, aciklama = (yapan or "").strip(), (aciklama or "").strip()
    if not yapan:
        raise ProvizyonHatasi("Yapan kişi zorunlu", "yapan")
    if len(aciklama) < 5:
        raise ProvizyonHatasi("Açıklama en az 5 karakter olmalı", "aciklama")
    tutar = Decimal(str(tutar)).quantize(Decimal("0.01"))
    if tutar <= 0:
        raise ProvizyonHatasi("Tutar sıfırdan büyük olmalı", "tutar")
    gun = settings.PROVIZYON_GUN if gun is None else int(gun)
    if not 1 <= gun <= settings.PROVIZYON_GUN_AZAMI:
        raise ProvizyonHatasi(f"Süre 1-{settings.PROVIZYON_GUN_AZAMI} gün olmalı", "sure")
    with transaction.atomic():
        from . import kilit
        kilit.zincir_kilidi()
        hesap = Hesap.objects.select_for_update().filter(hesap_no=str(hesap_no).strip(), tur=Hesap.Tur.MUSTERI).first()
        if hesap is None:
            raise ProvizyonHatasi("Hesap bulunamadı", "hesap")
        if kullanilabilir(hesap) < tutar:
            kayit_ekle("provizyon_reddi_bakiye", {"hesap_no": hesap.hesap_no, "tutar": _para(tutar)})
            hata = True
        else:
            hata = False
            p = Provizyon.objects.create(
                hesap=hesap, tutar=tutar, tur=Provizyon.Tur.MANUEL, aciklama=aciklama[:80], yapan=yapan[:40],
                son_tarih=_simdi() + timedelta(days=gun))
            kayit_ekle("provizyon_acildi", {"provizyon_id": p.id, "hesap_no": hesap.hesap_no, "tutar": _para(tutar),
                                            "tur": p.tur, "yapan": yapan, "aciklama": aciklama[:80], "gun": gun})
    if hata:   # log geri alinmasin diye atomic disinda
        raise ProvizyonHatasi("Kullanılabilir bakiye yetersiz", "bakiye")
    from . import bildirim
    bildirim.provizyon_acildi(p)
    return p


def _manuel_kilitle(provizyon_id):
    p = Provizyon.objects.select_for_update().select_related("hesap").filter(id=provizyon_id).first()
    if p is None:
        raise ProvizyonHatasi("Provizyon bulunamadı", "yok")
    if p.tur != Provizyon.Tur.MANUEL:
        raise ProvizyonHatasi("Onay provizyonu elle kapatılamaz (işlemin sonucuyla kapanır)", "tur")
    if p.durum != Provizyon.Durum.AKTIF:
        raise ProvizyonHatasi(f"Provizyon zaten kapalı ({p.get_durum_display()})", "kapali")
    return p


def serbest_birak(provizyon_id, yapan, neden):
    yapan, neden = (yapan or "").strip(), (neden or "").strip()
    if not yapan or len(neden) < 5:
        raise ProvizyonHatasi("Yapan ve en az 5 karakterlik neden zorunlu", "neden")
    with transaction.atomic():
        from . import kilit
        kilit.zincir_kilidi()
        p = _manuel_kilitle(provizyon_id)
        _kapat(p, Provizyon.Durum.SERBEST)
        kayit_ekle("provizyon_serbest", {"provizyon_id": p.id, "hesap_no": p.hesap.hesap_no, "tutar": _para(p.tutar),
                                         "yapan": yapan, "neden": neden[:80]})
    return p


def tahsil(provizyon_id, hedef_hesap_no, tutar, yapan):
    """Ayrılan tutardan (<= ayrılan) hedef hesaba havale yazar; kalan serbest kalır. Döner: (provizyon, havale işlemi)."""
    from . import kilit, services
    yapan = (yapan or "").strip()
    if not yapan:
        raise ProvizyonHatasi("Yapan kişi zorunlu", "yapan")
    hata = None
    with transaction.atomic():
        kilit.zincir_kilidi()
        p = _manuel_kilitle(provizyon_id)
        tutar = p.tutar if tutar in (None, "") else Decimal(str(tutar)).quantize(Decimal("0.01"))
        hedef = Hesap.objects.filter(hesap_no=str(hedef_hesap_no).strip(), tur=Hesap.Tur.MUSTERI).first()
        if tutar <= 0 or tutar > p.tutar:
            hata = ("Tahsil tutarı 0 ile ayrılan tutar arasında olmalı", "tutar")
        elif hedef is None or hedef.id == p.hesap_id:
            hata = ("Geçerli bir hedef hesap gerekli (kendi hesabı olamaz)", "hedef")
        else:
            kilitli = {h.id: h for h in Hesap.objects.select_for_update().filter(id__in={p.hesap_id, hedef.id}).order_by("id")}
            kaynak = kilitli[p.hesap_id]
            # bu provizyon ayrilan tutari zaten tutuyordu: diger provizyonlar dusulunce tahsil tutari kalmali
            if kaynak.bakiye - (aktif_toplam(kaynak) - p.tutar) < tutar:
                hata = ("Tahsil edilemez: bakiye başka provizyonlar düşülünce yetmiyor", "bakiye")
            else:
                islem = Islem.objects.create(hesap=kaynak, hedef_hesap=hedef, tur=Islem.Tur.HAVALE, tutar=tutar,
                                             baslatan_uid="PROVIZYON", terminal="")
                _kapat(p, Provizyon.Durum.TAHSIL, tahsil_islem=islem, tahsil_tutari=tutar)   # _uygula kullanilabiliri yeniden hesaplar
                services._uygula(islem)
                kayit_ekle("provizyon_tahsil", {"provizyon_id": p.id, "hesap_no": kaynak.hesap_no, "hedef": hedef.hesap_no,
                                                "tutar": _para(tutar), "ayrilan": _para(p.tutar), "islem_id": islem.id,
                                                "yapan": yapan})
    if hata:
        raise ProvizyonHatasi(*hata)
    services.islem_bildirimleri(islem)
    return p, islem


def suresi_dolanlari_kapat():
    """Süresi geçen elle provizyonları kapatır; kapatılan sayısını döner."""
    n = 0
    for pid in Provizyon.objects.filter(durum=Provizyon.Durum.AKTIF, tur__in=(Provizyon.Tur.MANUEL, Provizyon.Tur.STANDIN),
                                        son_tarih__lt=_simdi()).values_list("id", flat=True):
        from . import kilit
        with transaction.atomic():
            kilit.zincir_kilidi()
            p = Provizyon.objects.select_for_update().select_related("hesap").get(id=pid)
            if p.durum != Provizyon.Durum.AKTIF:
                continue
            _kapat(p, Provizyon.Durum.SURESI_DOLDU)
            kayit_ekle("provizyon_suresi_doldu", {"provizyon_id": p.id, "hesap_no": p.hesap.hesap_no, "tutar": _para(p.tutar)})
            n += 1
    return n
