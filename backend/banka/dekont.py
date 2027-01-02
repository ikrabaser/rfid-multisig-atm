"""İşlem dekontu: uygulanmış bir para işleminin, hash zincirindeki kaydına bağlı ve sonradan doğrulanabilir belgesi.

Gerçek bankalardaki dekont gibi: müşteriye/denetçiye verilir, değiştirilirse ya da sahte üretilirse `dogrula` yakalar.
  * Dekontun `muhur` alanı, içeriğin HMAC-SHA256 değeridir (anahtar LOG_HMAC_ANAHTARI'ndan, "dekont" etiketiyle türetilir;
    zincir hash'iyle karışmaz).
  * `zincir`: işlemin "islem_uygulandi" (ters kayıtta "ters_kayit") denetim kaydının sırası ve hash'i. Doğrulamada zincirdeki kayıt
    yeniden hesaplanır, dekontla ve veritabanındaki işlemle karşılaştırılır.
Salt okunurdur: veritabanına ve zincire hiçbir şey yazmaz. Hesap numaraları maskelenir (10**01).
"""
import hashlib
import hmac
import json
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum

from . import hashlog
from .models import HesapHareketi, Islem, LogKaydi

SURUM = 1
DEKONT_TURLERI = (Islem.Tur.CEKME, Islem.Tur.YATIRMA, Islem.Tur.HAVALE, Islem.Tur.TERS_KAYIT)


class DekontHatasi(Exception):
    def __init__(self, mesaj):
        super().__init__(mesaj)
        self.mesaj = mesaj


def _para(d):
    return f"{Decimal(d):.2f}"


def maske(hesap_no):
    """100001 -> 10**01 (ilk ve son iki hane görünür)."""
    s = str(hesap_no)
    return s if len(s) <= 4 else s[:2] + "*" * (len(s) - 4) + s[-2:]


def _anahtar():
    return hmac.new(settings.LOG_HMAC_ANAHTARI.encode("utf-8"), b"dekont-v1", hashlib.sha256).digest()


def _muhur(icerik):
    govde = hashlog.kanonik_json({k: v for k, v in icerik.items() if k != "muhur"})
    return hmac.new(_anahtar(), govde.encode("utf-8"), hashlib.sha256).hexdigest()


def _zincir_kaydi(islem):
    """İşlemin denetim kaydı: (LogKaydi, olay adı) ya da (None, olay adı)."""
    if islem.tur == Islem.Tur.TERS_KAYIT:
        olay, alan = "ters_kayit", "ters_islem_id"
    else:
        olay, alan = "islem_uygulandi", "islem_id"
    adaylar = LogKaydi.objects.filter(olay_turu=olay, veri__contains=f'"{alan}":{islem.id},').order_by("sira")
    for k in adaylar:
        try:
            if json.loads(k.veri).get(alan) == islem.id:
                return k, olay
        except ValueError:
            continue
    return None, olay


def referans(islem):
    return f"VX-{islem.id:08d}"


def olustur(islem):
    """Uygulanmış para işlemi için dekont sözlüğü. Uygulanmamış/para içermeyen işlemde DekontHatasi."""
    if islem.tur not in DEKONT_TURLERI:
        raise DekontHatasi("Bu işlem türü için dekont yok (para hareketi içermiyor)")
    if islem.durum != Islem.Durum.UYGULANDI:
        raise DekontHatasi(f"Dekont yalnızca uygulanmış işlem için verilir (bu işlem: {islem.get_durum_display()})")
    kayit, olay = _zincir_kaydi(islem)
    hareketler = [
        {"hesap": maske(h.hesap.hesap_no), "yon": h.yon, "tutar": _para(h.tutar), "bakiye_sonrasi": _para(h.bakiye_sonrasi)}
        for h in HesapHareketi.objects.filter(islem=islem).select_related("hesap").order_by("id")
    ]
    ucret = Islem.objects.filter(kaynak_islem=islem, tur=Islem.Tur.UCRET, durum=Islem.Durum.UYGULANDI
                                 ).aggregate(t=Sum("tutar"))["t"] or Decimal("0.00")
    icerik = {
        "surum": SURUM,
        "referans": referans(islem),
        "islem_id": islem.id,
        "tur": islem.tur,
        "tutar": _para(islem.tutar),
        "tarih": (islem.tamamlanma or islem.olusturma).isoformat(),
        "hesap": maske(islem.hesap.hesap_no),
        "hedef_hesap": maske(islem.hedef_hesap.hesap_no) if islem.hedef_hesap_id else None,
        "terminal": islem.terminal,
        "teslim": islem.teslim,
        "ters_edilen_islem_id": islem.ters_islem_id,
        "ucret": _para(ucret),
        "hareketler": hareketler,
        "zincir": {"sira": kayit.sira, "hash": kayit.hash, "olay": olay} if kayit else None,
    }
    icerik["muhur"] = _muhur(icerik)
    return icerik


def dogrula(dekont):
    """{'gecerli': bool, 'sebepler': [...], 'uyarilar': [...]}. Hiçbir şey yazmaz.

    Sebepler belgenin sahte/değişmiş olduğunu gösterir; uyarılar (örn. zincir kaydı yok) belgeyi geçersiz kılmaz ama not edilir.
    """
    sebepler, uyarilar = [], []
    if not isinstance(dekont, dict) or not isinstance(dekont.get("muhur"), str) or dekont.get("surum") != SURUM:
        return {"gecerli": False, "sebepler": ["Dekont biçimi tanınmıyor (mühür ya da sürüm yok)"], "uyarilar": []}
    if not hmac.compare_digest(_muhur(dekont), dekont["muhur"]):
        return {"gecerli": False, "sebepler": ["Mühür uyuşmuyor: dekont değiştirilmiş ya da başka bir sistemde üretilmiş"], "uyarilar": []}

    zincir = dekont.get("zincir")
    if not zincir:
        uyarilar.append("Dekontta zincir kaydı yok: işlemin denetim kaydıyla karşılaştırılamadı")
    else:
        k = LogKaydi.objects.filter(sira=zincir.get("sira")).first()
        if k is None:
            sebepler.append("Zincir kaydı bulunamadı (silinmiş olabilir)")
        elif k.hash != zincir.get("hash"):
            sebepler.append("Zincir kaydının hash'i dekontla uyuşmuyor")
        elif hashlog.hash_hesapla(k.onceki_hash, k.sira, k.zaman, k.olay_turu, k.veri) != k.hash:
            sebepler.append("Zincir kaydı bozuk: içeriği sonradan değiştirilmiş")
        else:
            veri = json.loads(k.veri)
            alan = "ters_islem_id" if zincir.get("olay") == "ters_kayit" else "islem_id"
            if veri.get(alan) != dekont.get("islem_id") or _para(veri.get("tutar", "0")) != dekont.get("tutar"):
                sebepler.append("Zincirdeki işlem/tutar dekontla uyuşmuyor")

    islem = Islem.objects.filter(pk=dekont.get("islem_id")).first()
    if islem is None:
        sebepler.append("İşlem veritabanında yok")
    elif _para(islem.tutar) != dekont.get("tutar") or islem.durum != Islem.Durum.UYGULANDI:
        sebepler.append("Veritabanındaki işlem dekontla uyuşmuyor (tutar ya da durum değişmiş)")
    return {"gecerli": not sebepler, "sebepler": sebepler, "uyarilar": uyarilar}
