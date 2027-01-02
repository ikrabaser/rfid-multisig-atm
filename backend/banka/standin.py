"""Çevrimdışı (stand-in) işlem: sunucuya ulaşamayan terminalin, önceden verilmiş küçük bir yetkiyle nakit çekmesi.

Gerçek bankalardaki "stand-in processing" mantığı; risk baştan kabul edilmiş tavanlarla çevrilir:

  1. Sunucu çevrimiçiyken terminale (köprüye) bir BELGE verir (`belge_uret`): süre, işlem/kart/terminal limitleri ve
     uygun kartlar. Her kart için hesapta o limit kadar STANDIN provizyonu ayrılır (para çevrimdışıyken başka yerde
     harcanamaz; çift harcama riski bu tutarla sınırlanır).
  2. Köprü çevrimdışıyken yalnızca İMZALI kartla ve belgedeki limitler içinde nakit çekmeye izin verir. Kartın imzası
     çevrimdışı doğrulanabilsin diye belgeye kart anahtarı KONMAZ; her kart için bir sonraki birkaç sayacın imza
     DOĞRULAYICISI (SHA-256) konur. Çalınan belge doğrulayıcıdan imza üretemez, kullanılan sayaç bir daha geçmez.
  3. Sunucu dönünce köprü günlüğü yükler (`terminal.gunluk_yukle` → `gunluk_olayi`). Her çevrimdışı çekme SUNUCUDA yeniden
     doğrulanır (MAC, sayaç ilerlemesi, limitler, süre); geçerliyse defterde normal bir çekme olarak işlenir (provizyondan
     düşülür, müşteriye SMS gider). Borçlandırılamayan (bakiye/banknot) işlem RISK_USTLENILDI olarak kalır ve yöneticilere
     bildirilir; imzası geçersiz ya da sayacı tekrarlanan işlem REDDEDILDI (borçlandırılmaz, güvenlik olayı).

Dürüst sınırlar: çevrimdışıyken PIN doğrulanamaz (doğrulayıcı yalnızca sunucuda); bu yüzden yalnızca imzalı (klonlanamaz) kart
ve düşük limit kullanılır. PIN'i terminale koymak, PIN'in çevrimdışı kaba kuvvetle bulunmasına yol açardı. Gerçek çözüm
EMV'deki çipli kartın çevrimdışı PIN'idir. Çevrimdışı bakiye sorgusu ve havale yoktur.
"""
import datetime
import hashlib
import logging
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import baglam, bildirim, kart_imzasi, kart_yasam, kilit, provizyon, services, ucret
from .hashlog import kayit_ekle
from .models import (Hesap, Islem, Kart, StandInBelgesi, StandInIslemi, StandInKart, Terminal, uid_duzelt)

log = logging.getLogger("banka.standin")

SAYAC_PENCERESI = 6          # belgeye konan ileri sayaç sayısı (kartın okutma sayısı bu kadar ilerleyebilir)
TAHSIL_GUN = 2               # belge bittikten sonra provizyon bu kadar gün daha tutulur (geç yükleme için)
TUTAR_KATI = 10              # çevrimdışı çekme 10 TL'nin katı (banknot planı çevrimiçi hesaplanır)
ZAMAN_PAYI = timedelta(minutes=5)


class StandInHatasi(Exception):
    def __init__(self, mesaj, kod="hata"):
        super().__init__(mesaj)
        self.mesaj, self.kod = mesaj, kod


def dogrulayici(belge_id, uid, sayac, mac):
    """Bir (sayaç, MAC) çiftinin çevrimdışı doğrulayıcısı. Köprü (bridge/standin.py) aynı formülü kullanır."""
    return hashlib.sha256(f"{belge_id}|{uid}|{int(sayac)}|{mac}".encode("utf-8")).hexdigest()


def _para(d):
    return f"{Decimal(d):.2f}"


def _iso(an):
    return an.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def _uygun_kartlar():
    """İmzalı okutma yapmış (imza sayacı > 0), bloke olmayan müşteri kartları; en son okutulanlar önce, en çok AZAMI_KART."""
    bugun = kart_yasam.bugun()
    return list(Kart.objects.select_related("hesap").filter(bloke=False, durum=Kart.Durum.AKTIF, hesap__tur=Hesap.Tur.MUSTERI, imza_sayaci__gt=0)
                .filter(Q(son_kullanma__isnull=True) | Q(son_kullanma__gte=bugun))
                .order_by("-imza_zamani", "id")[:settings.STANDIN_AZAMI_KART])


def _onceki_belgeleri_kapat(terminal, durum):
    for b in StandInBelgesi.objects.select_for_update().filter(terminal=terminal, durum=StandInBelgesi.Durum.AKTIF):
        for sk in b.kartlar.select_related("provizyon").all():
            if sk.provizyon_id:
                provizyon.standin_serbest(sk.provizyon_id)
        b.durum = durum
        b.save(update_fields=["durum"])


def belge_uret(terminal_kodu):
    """Terminal için yeni belge üretir (öncekini geçersiz kılar, ayrılmış limitleri serbest bırakır). Döner: köprüye gidecek sözlük."""
    if not settings.STANDIN_ACIK:
        raise StandInHatasi("Stand-in kapalı", "standin_kapali")
    simdi = timezone.now()
    bitis = simdi + timedelta(minutes=settings.STANDIN_BELGE_DK)
    belge_id = uuid.uuid4().hex
    kartlar = {}
    with transaction.atomic():
        kilit.zincir_kilidi()
        terminal = Terminal.objects.select_for_update().filter(kod=terminal_kodu, aktif=True).first()
        if terminal is None:
            raise StandInHatasi("Terminal tanımsız", "terminal")
        _onceki_belgeleri_kapat(terminal, StandInBelgesi.Durum.YERINE_GECTI)
        belge = StandInBelgesi.objects.create(
            belge_id=belge_id, terminal=terminal, baslangic=simdi, bitis=bitis, islem_limiti=settings.STANDIN_ISLEM_LIMITI,
            kart_limiti=settings.STANDIN_KART_LIMITI, terminal_limiti=settings.STANDIN_TERMINAL_LIMITI)
        for kart in _uygun_kartlar():
            hesap = Hesap.objects.select_for_update().get(id=kart.hesap_id)
            p = provizyon.standin_ac(hesap, settings.STANDIN_KART_LIMITI, belge_id, terminal.kod,
                                     bitis + timedelta(days=TAHSIL_GUN))
            if p is None:
                continue                                      # kullanılabilir bakiye yok: bu kart stand-in'e alınmaz
            StandInKart.objects.create(belge=belge, kart=kart, limit=p.tutar, provizyon=p)
            kartlar[kart.uid] = {
                "limit": _para(p.tutar),
                "sayaclar": {str(n): dogrulayici(belge_id, kart.uid, n, kart_imzasi.mac_hesapla(kart.uid, n))
                             for n in range(kart.imza_sayaci + 1, kart.imza_sayaci + 1 + SAYAC_PENCERESI)},
            }
        kayit_ekle("standin_belgesi_verildi", {"belge": belge_id[:8], "terminal": terminal.kod, "kart_sayisi": len(kartlar),
                                               "bitis": _iso(bitis)})
    return {
        "belge_id": belge_id, "terminal": terminal_kodu, "baslangic": _iso(simdi), "bitis": _iso(bitis),
        "islem_limiti": _para(settings.STANDIN_ISLEM_LIMITI), "kart_limiti": _para(settings.STANDIN_KART_LIMITI),
        "terminal_limiti": _para(settings.STANDIN_TERMINAL_LIMITI), "tutar_kati": TUTAR_KATI, "kartlar": kartlar,
        "negatif": kart_yasam.negatif_liste(),
    }


def negatif():
    """Köprüye negatif liste (bloke/iptal/süresi dolmuş kartlar): çevrimiçiyken sık sık alınır, çevrimdışıyken reddetmekte kullanılır."""
    if not settings.STANDIN_ACIK:
        raise StandInHatasi("Stand-in kapalı", "standin_kapali")
    return {"negatif": kart_yasam.negatif_liste()}


def iptal(belge_id, yapan, neden):
    """Belgeyi iptal eder (çalıntı terminal/köprü): ayrılmış limitler serbest kalır. Yüklenecek işlemler yine işlenir, ama
    iptal sonrası yapıldığı anlaşılırsa (belge süresi dışı) uyarı alır."""
    yapan, neden = (yapan or "").strip(), (neden or "").strip()
    if not yapan or len(neden) < 5:
        raise StandInHatasi("Yapan ve en az 5 karakterlik neden zorunlu", "neden")
    with transaction.atomic():
        kilit.zincir_kilidi()
        b = StandInBelgesi.objects.select_for_update().select_related("terminal").filter(belge_id__startswith=belge_id).first()
        if b is None:
            raise StandInHatasi("Belge bulunamadı", "yok")
        if b.durum == StandInBelgesi.Durum.IPTAL:
            raise StandInHatasi("Belge zaten iptal edilmiş", "kapali")
        for sk in b.kartlar.all():
            if sk.provizyon_id:
                provizyon.standin_serbest(sk.provizyon_id)
        b.durum = StandInBelgesi.Durum.IPTAL
        b.save(update_fields=["durum"])
        kayit_ekle("standin_belgesi_iptal", {"belge": b.belge_id[:8], "terminal": b.terminal.kod, "yapan": yapan, "neden": neden[:80]})
    return b


# ------------------------------------------------------------------ yükleme (günlük olayları)

def gunluk_olayi(olay, kayit_id, zaman, veri, terminal_kodu):
    """Köprü günlüğünden gelen yeni bir stand-in satırını işler. Asla istisna fırlatmaz (yükleme grubu bozulmasın)."""
    try:
        if olay == "standin_islem":
            return _islem_isle(kayit_id, zaman, veri, terminal_kodu)
        if olay == "standin_teslim":
            return _teslim_isle(veri, terminal_kodu)
    except Exception:
        log.exception("Stand-in satiri islenemedi (%s)", olay)
        try:
            kayit_ekle("standin_isleme_hatasi", {"olay": olay, "kayit": kayit_id[:8], "terminal": terminal_kodu})
        except Exception:
            pass
    return None


def _kayit(kayit_id, zaman, durum, neden, belge=None, uid="", hesap=None, tutar=Decimal("0.00"), uyarilar="", islem=None):
    return StandInIslemi.objects.create(
        kayit_id=kayit_id, belge=belge, kart_uid=uid, hesap=hesap, tutar=tutar, terminal_zamani=zaman, durum=durum,
        neden=neden[:120], uyarilar=uyarilar[:120], islem=islem)


def _islem_isle(kayit_id, zaman, veri, terminal_kodu):
    if StandInIslemi.objects.filter(kayit_id=kayit_id).exists():
        return None                                          # aynı satır ikinci kez
    belge = StandInBelgesi.objects.select_related("terminal").filter(belge_id=str(veri.get("belge", ""))).first()
    uid = uid_duzelt(veri.get("uid", ""))[:20]
    try:
        tutar = Decimal(str(veri.get("tutar", ""))).quantize(Decimal("0.01"))
        sayac = int(str(veri.get("sayac", "")))
        if tutar <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        return _reddet(kayit_id, zaman, "geçersiz tutar/sayaç", belge, uid)
    mac = str(veri.get("mac", "")).lower()

    if belge is None or belge.terminal.kod != terminal_kodu:
        return _reddet(kayit_id, zaman, "belge tanımsız ya da başka terminalin", None, uid, tutar)
    kart = Kart.objects.select_related("hesap__musteri").filter(uid=uid).first()
    if kart is None:
        return _reddet(kayit_id, zaman, "kart tanımsız", belge, uid, tutar)

    with transaction.atomic():
        kilit.zincir_kilidi()
        hesap = Hesap.objects.select_for_update().select_related("musteri").get(id=kart.hesap_id)
        kart = Kart.objects.select_for_update().get(id=kart.id)
        sk = StandInKart.objects.select_for_update().filter(belge=belge, kart=kart).first()
        belge = StandInBelgesi.objects.select_for_update().get(id=belge.id)

        if mac != kart_imzasi.mac_hesapla(uid, sayac):
            kayit_ekle("standin_imza_gecersiz", {"uid": uid, "belge": belge.belge_id[:8], "terminal": terminal_kodu})
            return _reddet(kayit_id, zaman, "imza geçersiz", belge, uid, tutar, hesap)
        if sayac <= kart.imza_sayaci:
            kayit_ekle("standin_sayac_tekrar", {"uid": uid, "sayac": sayac, "belge": belge.belge_id[:8]})
            return _reddet(kayit_id, zaman, "sayaç tekrarı (tekrar oynatma)", belge, uid, tutar, hesap)

        uyarilar = []
        if tutar > belge.islem_limiti:
            uyarilar.append("islem_limiti_asildi")
        kart_toplam = (sk.kullanilan if sk else Decimal("0.00")) + tutar
        if sk is None:
            uyarilar.append("kart_belgede_yok")
        elif kart_toplam > min(sk.limit, belge.kart_limiti):
            uyarilar.append("kart_limiti_asildi")
        toplam = sum((i.tutar for i in belge.islemler.filter(durum__in=("UYGULANDI", "RISK_USTLENILDI"))), Decimal("0.00")) + tutar
        if toplam > belge.terminal_limiti:
            uyarilar.append("terminal_limiti_asildi")
        if not (belge.baslangic - ZAMAN_PAYI <= zaman <= belge.bitis + ZAMAN_PAYI):
            uyarilar.append("sure_disi")
        if belge.durum == StandInBelgesi.Durum.IPTAL:
            uyarilar.append("belge_iptal")
        if kart.bloke:
            uyarilar.append("bloke_kart")
            if kart.durum_zamani and zaman > kart.durum_zamani:
                uyarilar.append("bloke_sonrasi_islem")        # terminal negatif listeyi alamamıştı
        if kart.durum in kart_yasam.KALICI:
            uyarilar.append("iptal_edilmis_kart")
        if kart_yasam.suresi_doldu_mu(kart):
            uyarilar.append("kart_suresi_dolmus")

        Kart.objects.filter(id=kart.id).update(imza_sayaci=sayac, imza_zamani=timezone.now())   # sayaç ilerler: eski okutma tekrar geçmez
        islem = Islem.objects.create(hesap=hesap, tur=Islem.Tur.CEKME, tutar=tutar, baslatan_uid=uid, anahtar=f"SI{kayit_id[:30]}",
                                     terminal=terminal_kodu)
        if sk is not None and sk.provizyon_id:
            provizyon.kismi_tahsil(sk.provizyon_id, tutar)   # ayrılan limit önce düşülür (çekme kendi provizyonuna takılmasın)
        basarili = services._uygula(islem)
        if not basarili:
            ucret.zarar_yaz(islem, "standin")   # para verildi ama borçlanamadı: kayıp defterde gerçek bir kayıt olur
        if sk is not None:
            StandInKart.objects.filter(id=sk.id).update(kullanilan=sk.kullanilan + tutar)
        durum = StandInIslemi.Durum.UYGULANDI if basarili else StandInIslemi.Durum.RISK_USTLENILDI
        neden = "" if basarili else "para verildi ama borçlandırılamadı (bakiye/banknot)"
        kayit = _kayit(kayit_id, zaman, durum, neden, belge, uid, hesap, tutar, ",".join(uyarilar), islem)
        kayit_ekle("standin_islem_isle", {"kayit": kayit_id[:8], "islem_id": islem.id, "durum": durum, "tutar": _para(tutar),
                                          "hesap_no": hesap.hesap_no, "uyarilar": ",".join(uyarilar)})
    if basarili:
        services.islem_bildirimleri(islem)
    if uyarilar or not basarili:
        bildirim.standin_uyarisi(kayit)
    return kayit


def _reddet(kayit_id, zaman, neden, belge, uid, tutar=Decimal("0.00"), hesap=None):
    kayit = _kayit(kayit_id, zaman, StandInIslemi.Durum.REDDEDILDI, neden, belge, uid, hesap, tutar)
    kayit_ekle("standin_islem_reddedildi", {"kayit": kayit_id[:8], "uid": uid, "neden": neden})
    bildirim.standin_uyarisi(kayit)
    return kayit


def _teslim_isle(veri, terminal_kodu):
    """Çevrimdışı çekmenin teslim sonucu (para alındı/alınmadı/sıkıştı/eksik): normal teslim akışına verilir."""
    kayit = StandInIslemi.objects.select_related("islem").filter(kayit_id=str(veri.get("kayit", ""))).first()
    if kayit is None or kayit.islem_id is None:
        return None
    try:
        with baglam.terminal_baglami(terminal_kodu):
            services.teslim_bildir(kayit.islem_id, str(veri.get("durum", "")).upper(), veri.get("verilen") or None)
    except services.IslemHatasi as e:
        kayit_ekle("standin_teslim_hatasi", {"islem_id": kayit.islem_id, "neden": e.mesaj[:60]})
    return kayit
