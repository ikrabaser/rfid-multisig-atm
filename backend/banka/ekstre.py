"""Hesap ekstresi: bir hesabın tarih aralığındaki defter hareketleri, açılış/kapanış bakiyesi ve tutarlılık denetimiyle.

Kaynak çift taraflı defterdir (HesapHareketi); `Hesap.bakiye` önbelleğine güvenilmez. Ekstre kendi kendini denetler:
açılış bakiyesi + hareketlerin net etkisi = kapanış bakiyesi olmalı (`tutarli`). Salt okunurdur, hiçbir şey yazmaz.
Tarih aralığı yerel saate göre gün sınırlarıyla (başlangıç 00:00 dahil, bitiş gününün sonu dahil) alınır.
"""
import csv
import datetime
import io
from decimal import Decimal

from django.utils import timezone

from . import ledger
from .dekont import maske
from .models import Hesap, HesapHareketi, Islem

EN_UZUN_ARALIK_GUN = 366
CSV_BASLIK = ["tarih", "referans", "islem", "aciklama", "borc", "alacak", "bakiye"]


class EkstreHatasi(Exception):
    def __init__(self, mesaj):
        super().__init__(mesaj)
        self.mesaj = mesaj


def _para(d):
    return f"{Decimal(d):.2f}"


def _gun_siniri(gun):
    return timezone.make_aware(datetime.datetime.combine(gun, datetime.time.min))


def aciklama(hareket):
    """Hareketi hesabın bakışından anlatan kısa Türkçe metin."""
    i = hareket.islem
    hedef_bu_hesap = i.hedef_hesap_id == hareket.hesap_id
    if i.tur == Islem.Tur.CEKME:
        return "Nakit çekme" + (f" ({i.terminal})" if i.terminal else "")
    if i.tur == Islem.Tur.YATIRMA:
        return "Nakit yatırma" + (f" ({i.terminal})" if i.terminal else "")
    if i.tur == Islem.Tur.HAVALE:
        if hedef_bu_hesap:
            return f"Gelen havale ({maske(i.hesap.hesap_no)})"
        return f"Giden havale ({maske(i.hedef_hesap.hesap_no)})" if i.hedef_hesap_id else "Giden havale"
    if i.tur == Islem.Tur.UCRET:
        return f"İşlem ücreti: işlem #{i.kaynak_islem_id}"
    if i.tur == Islem.Tur.UCRET_IADE:
        return f"Ücret iadesi: işlem #{i.kaynak_islem.kaynak_islem_id}"
    if i.tur == Islem.Tur.TERS_KAYIT:
        return f"Ters kayıt: işlem #{i.ters_islem_id}" + (f" ({i.ters_neden})" if i.ters_neden else "")
    return i.get_tur_display()


def olustur(hesap, baslangic, bitis):
    """Ekstre sözlüğü. baslangic/bitis: datetime.date (bitis günü dahil)."""
    if bitis < baslangic:
        raise EkstreHatasi("Bitiş tarihi başlangıçtan önce olamaz")
    if (bitis - baslangic).days + 1 > EN_UZUN_ARALIK_GUN:
        raise EkstreHatasi(f"Tarih aralığı en fazla {EN_UZUN_ARALIK_GUN} gün olabilir")
    bas, son = _gun_siniri(baslangic), _gun_siniri(bitis + datetime.timedelta(days=1))

    onceki = HesapHareketi.objects.filter(hesap=hesap, zaman__lt=bas).order_by("-id").first()
    acilis = onceki.bakiye_sonrasi if onceki else hesap.acilis_bakiyesi
    hareketler = (HesapHareketi.objects.filter(hesap=hesap, zaman__gte=bas, zaman__lt=son)
                  .select_related("islem", "islem__hesap", "islem__hedef_hesap").order_by("id"))
    satirlar, net, borc_toplam, alacak_toplam = [], Decimal("0"), Decimal("0"), Decimal("0")
    kapanis = acilis
    for h in hareketler:
        borc = h.tutar if h.yon == HesapHareketi.Yon.BORC else Decimal("0")
        alacak = h.tutar if h.yon == HesapHareketi.Yon.ALACAK else Decimal("0")
        borc_toplam, alacak_toplam = borc_toplam + borc, alacak_toplam + alacak
        net += ledger.etki(hesap, h.yon) * h.tutar
        kapanis = h.bakiye_sonrasi
        satirlar.append({
            "tarih": timezone.localtime(h.zaman).strftime("%Y-%m-%d %H:%M:%S"),
            "islem_id": h.islem_id, "referans": f"VX-{h.islem_id:08d}", "islem": h.islem.tur,
            "aciklama": aciklama(h), "borc": _para(borc), "alacak": _para(alacak), "bakiye": _para(h.bakiye_sonrasi),
        })
    return {
        "hesap": maske(hesap.hesap_no), "hesap_turu": hesap.tur, "musteri": hesap.musteri.ad,
        "baslangic": baslangic.isoformat(), "bitis": bitis.isoformat(),
        "acilis_bakiyesi": _para(acilis), "kapanis_bakiyesi": _para(kapanis),
        "toplam_borc": _para(borc_toplam), "toplam_alacak": _para(alacak_toplam), "hareket_sayisi": len(satirlar),
        "tutarli": acilis + net == kapanis,
        "satirlar": satirlar,
    }


def _guvenli(hucre):
    """CSV'yi Excel'de açınca formül olarak çalışmasın: = + - @ ile başlayan metinlerin başına ' konur."""
    return "'" + hucre if hucre[:1] in ("=", "+", "-", "@", "\t", "\r") else hucre


def csv_yaz(ekstre):
    """CSV metni (UTF-8; dosyaya yazarken 'utf-8-sig' kullanılırsa Excel Türkçe karakterleri doğru açar)."""
    cikti = io.StringIO()
    w = csv.writer(cikti, lineterminator="\n")
    w.writerow(CSV_BASLIK)
    for s in ekstre["satirlar"]:
        w.writerow([s["tarih"], s["referans"], s["islem"], _guvenli(s["aciklama"]), s["borc"], s["alacak"], s["bakiye"]])
    return cikti.getvalue()


def metin_yaz(ekstre):
    """Terminalde okunur düz metin ekstre."""
    s = [f"Hesap {ekstre['hesap']} ({ekstre['musteri']})  {ekstre['baslangic']} – {ekstre['bitis']}",
         f"Açılış bakiyesi: {ekstre['acilis_bakiyesi']}", ""]
    s.append(f"{'Tarih':<20}{'Referans':<13}{'Açıklama':<34}{'Borç':>12}{'Alacak':>12}{'Bakiye':>14}")
    for x in ekstre["satirlar"]:
        s.append(f"{x['tarih']:<20}{x['referans']:<13}{x['aciklama'][:32]:<34}{x['borc']:>12}{x['alacak']:>12}{x['bakiye']:>14}")
    if not ekstre["satirlar"]:
        s.append("(bu aralıkta hareket yok)")
    s += ["", f"Toplam borç: {ekstre['toplam_borc']}   Toplam alacak: {ekstre['toplam_alacak']}   "
              f"Kapanış bakiyesi: {ekstre['kapanis_bakiyesi']}",
          "Defter tutarlı: açılış + hareketler = kapanış" if ekstre["tutarli"] else "UYARI: defter tutarsız (açılış + hareketler ≠ kapanış)"]
    return "\n".join(s)


def hesap_bul(hesap_no):
    hesap = Hesap.objects.select_related("musteri").filter(hesap_no=str(hesap_no)).first()
    if hesap is None:
        raise EkstreHatasi(f"Hesap bulunamadı: {hesap_no}")
    return hesap
