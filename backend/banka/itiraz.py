"""İtiraz (dispute) vakası: müşteri bir işleme itiraz eder, analist inceler, sonuç dört göz ve SMS ile kapanır.

  ACIK -> INCELEMEDE -> RED                                   (gerekçeli ret, müşteriye SMS)
                     -> TERS_BEKLIYOR -> KABUL                (kabul: iade, mevcut dört göz akışıyla)
                                      -> INCELEMEDE           (talep reddedildi/süresi doldu/uygulanamadı: analist yeniden karar verir)
  ACIK | INCELEMEDE -> IPTAL                                  (müşteri vazgeçti)

Vaka defter satırı YAZMAZ; yeni bir para yolu da açmaz. Kabul edilince mevcut parçalar kullanılır:
  * havale/yatırma: `ELLE_TERS_KAYIT` talebi (neden MUSTERI_ITIRAZI; 2 onay, büyük tutarda 3). Karşı hesapta para harcanmışsa talep
    uygulanamaz (bakiye negatife düşmez); vaka INCELEMEDE'ye döner.
  * nakit çekme: yalnızca teslimi belirsiz çekme, `NAKIT_COZ` (VERILMEDI) talebiyle iade edilir. Teslimi sonuçlanmış çekmenin nakdi ATM'den
    fiilen çıkmıştır; ledger'dan "geri yazılamaz", kabul edilemez (ATM sayımı gerekir), yalnızca reddedilebilir.
  * Vaka ancak talep UYGULANDIĞINDA KABUL olur ve iade işlemine bağlanır; para hareketi onaysız olmaz.
Her adım hash zincirine yazılır; açılışta ve kapanışta müşterinin kendi telefonuna SMS gider.
"""
import datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import bildirim, kart_yasam, services, yonetim_talepleri
from .hashlog import kayit_ekle
from .kilit import zincir_kilidi
from .models import Islem, Itiraz, YonetimTalebi
from .yonetim_talepleri import YonetimHatasi

ITIRAZ_EDILEBILIR = (Islem.Tur.CEKME, Islem.Tur.YATIRMA, Islem.Tur.HAVALE)
TALEP_TURLERI = ("ELLE_TERS_KAYIT", "NAKIT_COZ")


class ItirazHatasi(Exception):
    def __init__(self, mesaj, kod="hata"):
        super().__init__(mesaj)
        self.mesaj = mesaj
        self.kod = kod


def _gerekli(deger, ad, en_az=1):
    deger = (deger or "").strip()
    if len(deger) < en_az:
        raise ItirazHatasi(f"{ad} en az {en_az} karakter olmalı" if en_az > 1 else f"{ad} zorunlu", "alan")
    return deger


def _getir(itiraz_id):
    itiraz = Itiraz.objects.select_for_update().select_related("islem", "hesap__musteri").filter(id=itiraz_id).first()
    if itiraz is None:
        raise ItirazHatasi("İtiraz vakası bulunamadı", "yok")
    return itiraz


def _olay(ad, itiraz, **ek):
    kayit_ekle(ad, {"itiraz_id": itiraz.id, "no": itiraz.no, "islem_id": itiraz.islem_id, "durum": itiraz.durum, **ek})


def ac(islem_id, neden, aciklama, acan, karti_blokele=False):
    """Vaka açar. `karti_blokele`: yetkisiz işlem itirazında işlemi yapan kart geçici olarak bloke edilir (kart_yasam). Döner: Itiraz."""
    neden = str(neden or "").upper()
    if neden not in Itiraz.Neden.values:
        raise ItirazHatasi("Neden " + ", ".join(Itiraz.Neden.values) + " olmalı", "neden")
    aciklama, acan = _gerekli(aciklama, "Açıklama", 10), _gerekli(acan, "Vakayı açan")
    if karti_blokele and neden != Itiraz.Neden.YETKISIZ:
        raise ItirazHatasi("Kart blokajı yalnızca yetkisiz işlem itirazında istenebilir", "kart")
    with transaction.atomic():
        zincir_kilidi()
        try:
            islem = Islem.objects.select_for_update().select_related("hesap__musteri").get(id=int(islem_id))
        except (Islem.DoesNotExist, TypeError, ValueError):
            raise ItirazHatasi("İşlem bulunamadı", "islem")
        if islem.tur not in ITIRAZ_EDILEBILIR or islem.durum != Islem.Durum.UYGULANDI:
            raise ItirazHatasi("Yalnızca uygulanmış çekme, yatırma ve havaleye itiraz edilebilir", "islem")
        if Islem.objects.filter(ters_islem=islem).exists() or islem.teslim == Islem.Teslim.GERI_ALINDI:
            raise ItirazHatasi("İşlem zaten ters kaydedilmiş", "ters")
        zaman = islem.tamamlanma or islem.olusturma
        if timezone.now() - zaman > datetime.timedelta(days=settings.ITIRAZ_GUN):
            raise ItirazHatasi(f"İtiraz süresi ({settings.ITIRAZ_GUN} gün) geçmiş", "sure")
        if Itiraz.objects.filter(islem=islem, durum__in=Itiraz.ACIK_DURUMLAR).exists():
            raise ItirazHatasi("Bu işlem için açık bir itiraz vakası var", "acik_vaka")
        try:
            with transaction.atomic():
                itiraz = Itiraz.objects.create(
                    islem=islem, hesap=islem.hesap, neden=neden, aciklama=aciklama, acan=acan[:60],
                    son_tarih=timezone.now() + datetime.timedelta(days=settings.ITIRAZ_SLA_GUN))
        except IntegrityError:
            raise ItirazHatasi("Bu işlem için açık bir itiraz vakası var", "acik_vaka")
        _olay("itiraz_acildi", itiraz, neden=neden, tutar=f"{islem.tutar:.2f}", hesap_no=islem.hesap.hesap_no, acan=acan[:60])
    if karti_blokele:
        _karti_blokele(itiraz)
    bildirim.itiraz_sms(itiraz, "acildi")
    bildirim.itiraz_acildi(itiraz)
    return itiraz


def _karti_blokele(itiraz):
    """Yetkisiz işlem itirazında, işlemi yapan kart geçici bloke edilir (soruşturma sürerken yeni işlem olmasın)."""
    try:
        kart_yasam.bloke_et(itiraz.islem.baslatan_uid, "GECICI", itiraz.acan, f"İtiraz {itiraz.no}: yetkisiz işlem şüphesi")
    except kart_yasam.KartYasamHatasi as e:
        if e.kod != "zaten":
            raise ItirazHatasi(f"Vaka açıldı ama kart bloke edilemedi: {e.mesaj}", "kart")


def incele(itiraz_id, analist, notu):
    """Analist vakayı üstlenir (ACIK -> INCELEMEDE) ya da incelemedeki vakaya not ekler."""
    analist, notu = _gerekli(analist, "Analist"), _gerekli(notu, "İnceleme notu", 5)
    with transaction.atomic():
        zincir_kilidi()
        itiraz = _getir(itiraz_id)
        if itiraz.durum not in (Itiraz.Durum.ACIK, Itiraz.Durum.INCELEMEDE):
            raise ItirazHatasi(f"Vaka {itiraz.get_durum_display().lower()}; incelenemez", "durum")
        ilk = itiraz.durum == Itiraz.Durum.ACIK
        if ilk:
            itiraz.durum, itiraz.analist, itiraz.inceleme_zamani = Itiraz.Durum.INCELEMEDE, analist[:60], timezone.now()
        zaman = timezone.localtime().strftime("%Y-%m-%d %H:%M")
        itiraz.inceleme_notu = (itiraz.inceleme_notu + "\n" if itiraz.inceleme_notu else "") + f"[{zaman}] {analist}: {notu}"
        itiraz.save(update_fields=["durum", "analist", "inceleme_zamani", "inceleme_notu"])
        _olay("itiraz_incelemede" if ilk else "itiraz_notu", itiraz, analist=analist[:60])
    return itiraz


def karar(itiraz_id, analist, sonuc, gerekce, kullanici=None):
    """INCELEMEDE'deki vakaya sonuç verir. sonuc: KABUL | RED. KABUL, dört göz iade talebi açar (`kullanici`: talebi açan yönetim
    kullanıcısı, yonetim_talep_et izni); vaka talep uygulanana dek TERS_BEKLIYOR kalır. Döner: (Itiraz, talep ya da None)."""
    sonuc = str(sonuc or "").upper()
    if sonuc not in ("KABUL", "RED"):
        raise ItirazHatasi("Sonuç KABUL ya da RED olmalı", "sonuc")
    analist, gerekce = _gerekli(analist, "Analist"), _gerekli(gerekce, "Karar gerekçesi", 10)
    talep = None
    with transaction.atomic():
        zincir_kilidi()
        itiraz = _getir(itiraz_id)
        if itiraz.durum != Itiraz.Durum.INCELEMEDE:
            raise ItirazHatasi("Karar için vaka önce incelemeye alınmalı" if itiraz.durum == Itiraz.Durum.ACIK
                               else f"Vaka {itiraz.get_durum_display().lower()}; karar verilemez", "durum")
        itiraz.karar_veren, itiraz.karar_gerekcesi = analist[:60], gerekce
        if sonuc == "RED":
            itiraz.durum, itiraz.kapanma = Itiraz.Durum.RED, timezone.now()
            itiraz.save(update_fields=["durum", "kapanma", "karar_veren", "karar_gerekcesi"])
            _olay("itiraz_reddedildi", itiraz, analist=analist[:60], gerekce=gerekce[:200])
        else:
            talep = _iade_talebi_ac(itiraz, kullanici, analist, gerekce)
            itiraz.durum, itiraz.talep = Itiraz.Durum.TERS_BEKLIYOR, talep
            itiraz.save(update_fields=["durum", "talep", "karar_veren", "karar_gerekcesi"])
            _olay("itiraz_kabul_edildi", itiraz, analist=analist[:60], talep_id=talep.id, gerekce=gerekce[:200])
    if sonuc == "RED":
        bildirim.itiraz_sms(itiraz, "reddedildi")
    return itiraz, talep


def _iade_talebi_ac(itiraz, kullanici, analist, gerekce):
    if kullanici is None:
        raise ItirazHatasi("Kabul için iade talebini açacak yönetim kullanıcısı gerekli (dört göz akışı)", "kullanici")
    islem = itiraz.islem
    metin = f"İtiraz {itiraz.no} kabul: {gerekce}"
    try:
        if islem.tur in (Islem.Tur.HAVALE, Islem.Tur.YATIRMA):
            return yonetim_talepleri.talep_olustur(kullanici, "ELLE_TERS_KAYIT", {"islem_id": islem.id, "neden": "MUSTERI_ITIRAZI"}, metin)
        if services.belirsiz_mi(islem):
            return yonetim_talepleri.talep_olustur(kullanici, "NAKIT_COZ", {"islem_id": islem.id, "sonuc": "VERILMEDI"}, metin)
    except YonetimHatasi as e:
        raise ItirazHatasi(f"İade talebi açılamadı: {e.mesaj}", "talep")
    raise ItirazHatasi("Teslimi sonuçlanmış nakit çekme bu yoldan iade edilemez (nakit ATM'den çıkmıştır; kaset sayımı gerekir). "
                       "İtiraz reddedilebilir ya da işlem belirsiz işaretliyse iade açılır", "nakit")


def iptal(itiraz_id, yapan, neden):
    """Müşteri itirazdan vazgeçti."""
    yapan, neden = _gerekli(yapan, "Yapan"), _gerekli(neden, "Neden", 5)
    with transaction.atomic():
        zincir_kilidi()
        itiraz = _getir(itiraz_id)
        if itiraz.durum not in (Itiraz.Durum.ACIK, Itiraz.Durum.INCELEMEDE):
            raise ItirazHatasi(f"Vaka {itiraz.get_durum_display().lower()}; iptal edilemez", "durum")
        itiraz.durum, itiraz.kapanma, itiraz.karar_veren, itiraz.karar_gerekcesi = Itiraz.Durum.IPTAL, timezone.now(), yapan[:60], neden
        itiraz.save(update_fields=["durum", "kapanma", "karar_veren", "karar_gerekcesi"])
        _olay("itiraz_iptal", itiraz, yapan=yapan[:60], neden=neden[:120])
    bildirim.itiraz_sms(itiraz, "iptal")
    return itiraz


def talep_sonucu(talep):
    """Bağlı iade talebi kapanınca çağrılır (oy_ver / iptal / süre dolumu sonrası, commit edilmiş). Uygulandıysa vaka KABUL olur ve iadeye
    bağlanır; reddedilen/düşen/uygulanamayan talepte vaka INCELEMEDE'ye döner. Döner: Itiraz ya da None (ilgili vaka yok)."""
    if talep.tur not in TALEP_TURLERI or talep.durum == YonetimTalebi.Durum.BEKLIYOR:
        return None
    with transaction.atomic():
        zincir_kilidi()
        itiraz = Itiraz.objects.select_for_update().select_related("islem", "hesap__musteri").filter(
            talep=talep, durum=Itiraz.Durum.TERS_BEKLIYOR).first()
        if itiraz is None:
            return None
        if talep.durum == YonetimTalebi.Durum.UYGULANDI:
            ters = Islem.objects.filter(ters_islem=itiraz.islem, tur=Islem.Tur.TERS_KAYIT, durum=Islem.Durum.UYGULANDI).first()
            itiraz.durum, itiraz.ters_islem, itiraz.kapanma = Itiraz.Durum.KABUL, ters, timezone.now()
            itiraz.save(update_fields=["durum", "ters_islem", "kapanma"])
            _olay("itiraz_kapandi", itiraz, sonuc="KABUL", ters_islem_id=ters.id if ters else None, tutar=f"{itiraz.islem.tutar:.2f}")
            sonuc = "kabul"
        else:
            not_ = f"Talep #{talep.id} {talep.get_durum_display().lower()}; vaka yeniden incelemede"
            itiraz.durum, itiraz.talep = Itiraz.Durum.INCELEMEDE, None
            itiraz.inceleme_notu = (itiraz.inceleme_notu + "\n" if itiraz.inceleme_notu else "") + not_
            itiraz.save(update_fields=["durum", "talep", "inceleme_notu"])
            _olay("itiraz_iade_sonuclanmadi", itiraz, talep_id=talep.id, talep_durumu=talep.durum)
            sonuc = None
    if sonuc:
        bildirim.itiraz_sms(itiraz, sonuc)
    else:
        bildirim.itiraz_iade_sorunu(itiraz, talep)
    return itiraz


def gecikenler(simdi=None):
    """Sonuçlandırma hedefini (ITIRAZ_SLA_GUN) aşmış açık vakalar."""
    simdi = simdi or timezone.now()
    return Itiraz.objects.select_related("hesap__musteri", "islem").filter(durum__in=Itiraz.ACIK_DURUMLAR, son_tarih__lt=simdi).order_by("son_tarih")
