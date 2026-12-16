"""ML risk katmanı: GÖLGE MOD. Skor hesaplanır ve işlemle birlikte kaydedilir; karar ASLA değişmez.

  ML_RISK_MODU=kapali   (varsayılan) hiçbir şey yapmaz
  ML_RISK_MODU=golge    para çekme/havalede `Islem.ml_puan` ve `ml_gerekce` dolar, hash zincirine `ml_risk_golge` yazılır

Güvenlik ve dayanıklılık kuralları:
  * `skorla` hiçbir koşulda istisna fırlatmaz; model yok/bozuk/uyumsuzsa ya da hesap patlarsa None döner ve işlem eskisi gibi sürer.
  * Model dosyası SHA-256 mührü taşır ve eğitim anında mühür hash zincirine (`ml_model_egitildi`) yazılır. Yüklenirken hem dosyanın
    kendi mührü hem de zincirdeki SON eğitim kaydıyla eşleşmesi aranır: dosya (mührüyle birlikte) değiştirilse bile zincir yakalar.
  * Veritabanı sorguları savepoint içindedir; bir hata dıştaki işlem transaction'ını bozmaz.
Dürüst sınır: şimdilik model sentetik veriyle eğitilir (`ml_risk_egit`); gerçek müşteri davranışıyla yeniden eğitim ayrı bir adımdır.
"""
import bisect
import json
import logging
import os
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import baglam
from .hashlog import kayit_ekle
from .ml_risk import aciklama, ozellikler
from .ml_risk.orman import IsolationForest
from .models import HesapHareketi, Islem, LogKaydi

log = logging.getLogger(__name__)

EGITIM_OLAYI = "ml_model_egitildi"
GOLGE_OLAYI = "ml_risk_golge"
GECMIS_GUN = 90                  # risk.py TUTAR_PENCERE_GUN ile aynı
GECMIS_EN_FAZLA = 300
PIN_PENCERE_DK = 30              # risk.py PIN_PENCERE_DK ile aynı

_onbellek = {}                   # yol -> (mtime_ns, model)
_son_uyari = [None]


def aktif():
    return settings.ML_RISK_MODU == "golge"


def _uyar(sebep):
    if _son_uyari[0] != sebep:      # aynı sebebi her işlemde tekrar yazma
        _son_uyari[0] = sebep
        log.warning("ML gölge modu devre dışı kaldı: %s", sebep)


def modeli_yaz(model, yol=None, bilgi=None):
    """Mühürlü modeli dosyaya yazar ve mührü hash zincirine kaydeder. Dönüş: yol.

    `bilgi` (örn. {"kaynak": "veritabani", "olay_sayisi": 1234}) zincire yazılır; modelin neyle eğitildiğinin yetkili kaydı budur.
    """
    yol = str(yol or settings.ML_RISK_MODEL_YOLU)
    bilgi = dict(bilgi or {})
    veri = {"muhur": model.muhur(), "model": model.sozluge(), "bilgi": bilgi}
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, separators=(",", ":"))
    os.replace(gecici, yol)
    kayit_ekle(EGITIM_OLAYI, {"muhur": model.muhur(), "ozellikler": list(model.ozellik_kodlari),
                              "agac": len(model.agaclar), "tohum": model.tohum, **bilgi})
    _onbellek.pop(yol, None)
    return yol


def son_egitim_zamani():
    """Zincirdeki son `ml_model_egitildi` kaydının zamanı (yoksa None). Modelin yaşı için; doğrulama değildir."""
    son = LogKaydi.objects.filter(olay_turu=EGITIM_OLAYI).order_by("-sira").first()
    return son.zaman if son else None


def son_egitim_muhuru():
    """Zincirdeki son eğitim kaydının model mührü (ilk 16 hane; `skorla`nın `muhur`u ve `ml_risk_golge` kaydındaki `model` ile aynı biçim), yoksa None."""
    son = LogKaydi.objects.filter(olay_turu=EGITIM_OLAYI).order_by("-sira").first()
    try:
        return json.loads(son.veri).get("muhur", "")[:16] or None if son else None
    except ValueError:
        return None


def skor_modelleri(islem_idleri, en_erken=None):
    """{islem_id: model mührü (16 hane)}: her skor hash zincirine `ml_risk_golge` olarak o anki modelin mührüyle yazılır.

    Kaydı olmayan işlem sözlükte yoktur (gölge mod kapalıyken skorlanmış ya da kayıt yazılamamış). `en_erken`, taranacak zincir
    kayıtlarını zamana göre daraltır (işlem satırlarının en eski tarihinden biraz öncesi yeter). Yalnızca okur.
    """
    idler = set(islem_idleri)
    if not idler:
        return {}
    kayitlar = LogKaydi.objects.filter(olay_turu=GOLGE_OLAYI)
    if en_erken is not None:
        kayitlar = kayitlar.filter(zaman__gte=en_erken)
    sonuc = {}
    for veri in kayitlar.values_list("veri", flat=True).iterator():
        try:
            kayit = json.loads(veri)
        except ValueError:
            continue
        if kayit.get("islem_id") in idler and kayit.get("model"):
            sonuc[kayit["islem_id"]] = kayit["model"]
    return sonuc


def model_dagilimi(islem_idleri, guncel_muhur, en_erken=None):
    """Skorlanmış işlemleri zincir kaydına göre böler: {"son_model": n, "baska_model": n, "izsiz": n}.

    `guncel_muhur`: şu an yüklü modelin mührü (ilk 16 hane). `izsiz`, zincirde gölge kaydı bulunmayan işlemlerdir
    (hangi modelle skorlandığı bilinemez). Yalnızca okur.
    """
    idler = list(islem_idleri)
    izler = skor_modelleri(idler, en_erken=en_erken)
    son = sum(1 for i in idler if izler.get(i) == guncel_muhur)
    baska = sum(1 for i in idler if i in izler and izler[i] != guncel_muhur)
    return {"son_model": son, "baska_model": baska, "izsiz": len(idler) - son - baska}


def modeli_yukle(yol=None):
    """(model, None) ya da (None, sebep). Dosya mührü ve zincirdeki son eğitim kaydı doğrulanır."""
    yol = str(yol or settings.ML_RISK_MODEL_YOLU)
    try:
        damga = os.stat(yol).st_mtime_ns
    except OSError:
        return None, f"model dosyası yok ({yol})"
    onceki = _onbellek.get(yol)
    if onceki and onceki[0] == damga:
        model = onceki[1]
    else:
        try:
            with open(yol, encoding="utf-8") as f:
                veri = json.load(f)
            model = IsolationForest.sozlukten(veri["model"])
            if model.muhur() != veri["muhur"]:
                return None, "model mührü tutmuyor (dosya değiştirilmiş)"
        except (OSError, ValueError, KeyError, TypeError) as hata:
            return None, f"model okunamadı: {hata}"
        if tuple(model.ozellik_kodlari) != ozellikler.OZELLIK_KODLARI:
            return None, "model özellik listesi koddakiyle uyumsuz; yeniden eğit"
        _onbellek[yol] = (damga, model)
    son = LogKaydi.objects.filter(olay_turu=EGITIM_OLAYI).order_by("-sira").first()
    try:
        kayit = json.loads(son.veri) if son else {}
    except ValueError:
        kayit = {}
    if kayit.get("muhur") != model.muhur():
        return None, "model mührü zincirdeki son eğitim kaydıyla eşleşmiyor"
    # eğitim bilgisi dosyadan değil, zincirdeki (yetkili) kayıttan okunur
    model.egitim_bilgisi = {k: kayit[k] for k in ("kaynak", "olay_sayisi") if k in kayit}
    return model, None


def _olay_ve_gecmis(kart, hesap, tur, tutar, hedef, an):
    yerel = timezone.localtime
    kayitlar = list(Islem.objects.filter(
        hesap=hesap, tur__in=[Islem.Tur.CEKME, Islem.Tur.HAVALE], durum=Islem.Durum.UYGULANDI,
        olusturma__gte=an - timedelta(days=GECMIS_GUN), olusturma__lt=an,
    ).select_related("hedef_hesap").order_by("-olusturma")[:GECMIS_EN_FAZLA])
    gecmis = [ozellikler.Olay(yerel(i.olusturma), float(i.tutar), i.tur, i.terminal,
                              i.hedef_hesap.hesap_no if i.hedef_hesap_id else None) for i in reversed(kayitlar)]
    pin = LogKaydi.objects.filter(
        olay_turu="pin_hatali", veri__contains=f'"kimlik":"{kart.uid}"',
        zaman__gte=an - timedelta(minutes=PIN_PENCERE_DK), zaman__lte=an).count()
    olay = ozellikler.Olay(yerel(an), float(tutar), str(tur), baglam.terminal(),
                           hedef.hesap_no if hedef is not None else None, float(hesap.bakiye), pin)
    return olay, gecmis


def veritabanindan_vektorler(gun=None, an=None):
    """Veritabanındaki UYGULANMIŞ çekme/havale geçmişinden eğitim vektörleri üretir (canlı skorlamayla aynı özellikler ve pencereler).

    Her olay, kendisinden ÖNCEKİ aynı hesap olaylarına göre değerlendirilir (son GECMIS_GUN gün, en fazla GECMIS_EN_FAZLA olay). Öncesi bakiye,
    kaynak hesabın borç defter satırından (bakiye_sonrasi + tutar) bulunur; defter satırı olmayan olay atlanır. Hatalı PIN sayısı log'dan gelir.
    `gun` verilirse yalnızca son `gun` günün olayları eğitim örneği olur (geçmiş yine tamamı kullanılır).
    Dönüş: {"X": [vektör], "olay": kullanılan, "hesap": hesap sayısı, "atlanan": defter satırı olmayan}.
    """
    from .services import simdi
    an = an or simdi()
    baslangic = an - timedelta(days=gun) if gun else None
    islemler = list(Islem.objects.filter(
        tur__in=[Islem.Tur.CEKME, Islem.Tur.HAVALE], durum=Islem.Durum.UYGULANDI,
    ).select_related("hedef_hesap").order_by("olusturma", "id"))

    onceki_bakiye = {}
    for islem_id, hesap_id, sonra in HesapHareketi.objects.filter(
            yon=HesapHareketi.Yon.BORC, islem__tur__in=[Islem.Tur.CEKME, Islem.Tur.HAVALE],
            islem__durum=Islem.Durum.UYGULANDI).values_list("islem_id", "hesap_id", "bakiye_sonrasi"):
        onceki_bakiye[(islem_id, hesap_id)] = sonra

    pin = {}
    for zaman, veri in LogKaydi.objects.filter(olay_turu="pin_hatali").order_by("zaman").values_list("zaman", "veri"):
        try:
            uid = json.loads(veri).get("kimlik")
        except ValueError:
            continue
        if uid:
            pin.setdefault(uid, []).append(zaman)

    yerel = timezone.localtime
    pencere = timedelta(days=GECMIS_GUN)
    pin_pencere = timedelta(minutes=PIN_PENCERE_DK)
    olaylar, X, atlanan = {}, [], 0
    for i in islemler:
        sonra = onceki_bakiye.get((i.id, i.hesap_id))
        if sonra is None:
            atlanan += 1
            continue
        zamanlar = pin.get(i.baslatan_uid, [])
        pin_sayi = bisect.bisect_right(zamanlar, i.olusturma) - bisect.bisect_left(zamanlar, i.olusturma - pin_pencere)
        olay = ozellikler.Olay(yerel(i.olusturma), float(i.tutar), i.tur, i.terminal,
                               i.hedef_hesap.hesap_no if i.hedef_hesap_id else None, float(sonra + i.tutar), pin_sayi)
        liste = olaylar.setdefault(i.hesap_id, [])
        if baslangic is None or i.olusturma >= baslangic:
            gecmis = [g for g in liste[-GECMIS_EN_FAZLA:] if olay.zaman - g.zaman <= pencere]
            X.append(ozellikler.ozellik_vektoru(olay, gecmis))
        liste.append(olay)
    return {"X": X, "olay": len(X), "hesap": len(olaylar), "atlanan": atlanan}


def skorla(kart, hesap, tur, tutar, hedef=None, an=None):
    """{"puan": 0-100, "skor": ham, "gerekce": [...], "muhur": ...} ya da None. Veritabanını yalnızca okur, istisna fırlatmaz."""
    if not aktif():
        return None
    try:
        with transaction.atomic():
            model, sebep = modeli_yukle()
            if model is None:
                _uyar(sebep)
                return None
            from .services import simdi  # testlerde simdi() oynatilabilsin
            olay, gecmis = _olay_ve_gecmis(kart, hesap, tur, tutar, hedef, an or simdi())
            x = ozellikler.ozellik_vektoru(olay, gecmis)
            _son_uyari[0] = None
            return {"puan": int(round(model.puan(x))), "skor": round(model.skor(x), 4),
                    "gerekce": aciklama.gerekce(model, x), "muhur": model.muhur()[:16]}
    except Exception:  # gölge mod işlemi asla bozmamalı
        log.exception("ML gölge skoru hesaplanamadı")
        return None


def gerekce_metni(ml):
    return "; ".join(ml["gerekce"])[:200] if ml else ""


def kayit_yaz(islem, ml, risk_sonucu):
    """Gölge skorunu kural kararıyla birlikte hash zincirine yazar. Hata işlemi bozmaz."""
    try:
        with transaction.atomic():
            kayit_ekle(GOLGE_OLAYI, {
                "islem_id": islem.id, "hesap_no": islem.hesap.hesap_no, "tur": islem.tur, "tutar": f"{islem.tutar:.2f}",
                "ml_puan": ml["puan"], "ml_skor": ml["skor"], "ml_gerekce": ml["gerekce"], "model": ml["muhur"],
                "kural_skoru": (risk_sonucu or {}).get("skor", 0), "kural_karari": (risk_sonucu or {}).get("karar", "GEC"),
            })
    except Exception:
        log.exception("ML gölge kaydı yazılamadı")
