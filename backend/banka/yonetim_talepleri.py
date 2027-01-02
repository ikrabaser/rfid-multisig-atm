"""Hassas yönetim işlemlerinde maker-checker (dört göz).

Neden: N-of-M onayın güvencesi, onaylayanların kim olduğuna bağlıdır. Yönetici tek başına sahte bir yetkili
ekleyebilir, PIN'ini bilip onay verebilir, bloke kartı açabilir ya da günlük limiti yükseltebilirse bütün düzen
boşa gider. Bu yüzden aşağıdaki işlemler doğrudan değiştirilemez; bir kullanıcı talep açar (maker), işlemin
ağırlığına göre 1-3 BAŞKA kullanıcı onaylar (checker), son onayda uygulanır:

    PERSONEL_EKLE, PERSONEL_ROL, PERSONEL_DURUM, PERSONEL_PIN_SIFIRLA, BLOKE_KALDIR, GUNLUK_LIMIT, TERMINAL_DURUM,
    KART_TANIMLA, KART_PIN_SIFIRLA, MUSTERI_TELEFON, NAKIT_COZ, ELLE_TERS_KAYIT

Kurallar (politika değişikliğindekilerle aynı): talep eden kendi talebini onaylayamaz, aynı kullanıcı iki kez
sayılmaz, herhangi bir onaylayan reddedebilir, süresi dolan talep düşer, aynı hedef için tek bekleyen talep olur.
Korkuluklar: en az YONETIM_MIN_AKTIF_YETKILI aktif yetkili ve en az bir aktif müdür kalmalı, günlük limit
HESAP_GUNLUK_LIMIT_AZAMI'yi aşamaz. Koruyucu yönler (rol düşürme, pasif yapma, limit azaltma, terminal kapatma)
daha az onay ister; genişletici yönler daha çok.

PIN'ler asla talebe yazılmaz ve hiçbir kullanıcıya gösterilmez: uygulama anında rastgele üretilir ve yetkilinin ya da
MÜŞTERİNİN KENDİ telefonuna SMS ile iletilir (simülasyon). Müşteri telefonu da yalnızca onaylı taleble değişir;
bekleyen bir PIN talebi sırasında telefon değişmişse (özet farkı) talep uygulanmaz.
"""
import hashlib
import json
import re
import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from . import bildirim, bloke_butunlugu, kart_butunlugu, kart_yasam, ledger, nakit, personel_butunlugu, services
from .hashlog import kayit_ekle
from .kilit import zincir_kilidi
from .models import Hesap, Islem, Kart, Musteri, Personel, Rol, Terminal, YonetimOyu, YonetimTalebi, uid_duzelt

T = YonetimTalebi.Tur
UID_DESENI = re.compile(r"[0-9a-f]{8,20}")
TELEFON_DESENI = re.compile(r"\+?\d{10,15}")
PERSONEL_TURLERI = {T.PERSONEL_EKLE, T.PERSONEL_ROL, T.PERSONEL_DURUM, T.PERSONEL_PIN_SIFIRLA}
KART_TURLERI = {T.KART_TANIMLA, T.KART_PIN_SIFIRLA, T.KART_YENILE}
BAGLAMLI_TURLER = {T.NAKIT_COZ, T.ELLE_TERS_KAYIT}   # uygulayici talebin kendisini de ister (yapan/onaylayanlar logda gorunsun)


class YonetimHatasi(Exception):
    def __init__(self, mesaj, kod="hata"):
        super().__init__(mesaj)
        self.mesaj = mesaj
        self.kod = kod


# ------------------------------------------------------------------ yardimcilar

def _int(deger, ad):
    try:
        return int(str(deger).strip())
    except (TypeError, ValueError):
        raise YonetimHatasi(f"{ad} sayı olmalı", "gecersiz")


def _bool(deger, ad):
    d = str(deger).strip().lower()
    if d in ("1", "true", "evet", "aktif", "e"):
        return True
    if d in ("0", "false", "hayir", "hayır", "pasif", "h"):
        return False
    raise YonetimHatasi(f"{ad}: aktif/pasif (true/false) olmalı", "gecersiz")


def _rol(deger):
    r = _int(deger, "Rol")
    if r not in (1, 2, 3):
        raise YonetimHatasi("Rol 1 (görevli), 2 (müdür yrd.) ya da 3 (müdür) olmalı", "gecersiz")
    return r


def _personel(personel_id):
    p = Personel.objects.filter(id=_int(personel_id, "Personel no")).first()
    if p is None:
        raise YonetimHatasi("Personel bulunamadı", "hedef")
    return p


def _onay(anahtar):
    return int(settings.YONETIM_ONAY_SAYILARI[anahtar])


def _rastgele_pin():
    """Tahmin edilmesi kolay PIN'lerden (aynı rakam, ardışık) kaçınır."""
    while True:
        pin = f"{secrets.randbelow(10000):04d}"
        if not services.pin_zayif_mi(pin):
            return pin


def _telefon_gerekli(telefon, neden):
    telefon = str(telefon or "").strip()
    if not TELEFON_DESENI.fullmatch(telefon):
        raise YonetimHatasi(f"{neden}: geçerli bir telefon gerekli (ör. +905551112233)", "telefon")
    return telefon


def _maske(telefon):
    """+905551000001 -> +905*******01 (onaylayıcı numarayı tam görmez, ama hangi numara olduğunu ayırt eder)."""
    t = str(telefon or "")
    return t[:4] + "*" * max(len(t) - 6, 0) + t[-2:] if len(t) > 6 else t


def _telefon_ozeti(telefon):
    return hashlib.sha256(str(telefon).encode("utf-8")).hexdigest()[:16]


def _ozet_kontrol(ham, telefon):
    """Talepte saklanan telefon özeti, şimdiki telefonla aynı mı? (talep ile uygulama arasında numara değişmemeli)"""
    simdiki = _telefon_ozeti(telefon)
    onceki = ham.get("telefon_ozeti")
    if onceki is not None and onceki != simdiki:
        raise YonetimHatasi("Müşterinin telefonu talepten sonra değişmiş; PIN iletilemez", "durum_degisti")
    return simdiki


def _yetkili_kumesi_dogrula(satirlar):
    """satirlar: [(id, rol, aktif)]. Değişiklik sonrası küme yeterli ve yönetilebilir kalmalı."""
    aktif = [s for s in satirlar if s[2]]
    if len(aktif) < settings.YONETIM_MIN_AKTIF_YETKILI:
        raise YonetimHatasi(f"En az {settings.YONETIM_MIN_AKTIF_YETKILI} aktif yetkili kalmalı", "gecersiz_degisiklik")
    if not any(s[1] == int(Rol.MUDUR) for s in aktif):
        raise YonetimHatasi("En az bir aktif müdür kalmalı", "gecersiz_degisiklik")


def _mevcut_satirlar():
    return [(p.id, int(p.rol), bool(p.aktif)) for p in Personel.objects.all()]


def _degistirilmis(satirlar, personel_id, rol=None, aktif=None):
    return [
        (i, rol if (i == personel_id and rol is not None) else r, aktif if (i == personel_id and aktif is not None) else a)
        for i, r, a in satirlar
    ]


# ------------------------------------------------------------------ islem turleri: hazirla (dogrula) ve uygula

def _hazirla_personel_ekle(ham):
    ad = str(ham.get("ad") or "").strip()
    if not 2 <= len(ad) <= 80:
        raise YonetimHatasi("Ad 2-80 karakter olmalı", "gecersiz")
    uid = uid_duzelt(ham.get("kart_uid"))
    if not UID_DESENI.fullmatch(uid):
        raise YonetimHatasi("Kart UID 8-20 karakterlik onaltılık (hex) olmalı", "gecersiz")
    if Personel.objects.filter(kart_uid=uid).exists() or Kart.objects.filter(uid=uid).exists():
        raise YonetimHatasi("Bu kart UID zaten tanımlı", "cakisma")
    rol = _rol(ham.get("rol"))
    telefon = _telefon_gerekli(ham.get("telefon"), "İlk PIN SMS ile iletilir")
    eposta = str(ham.get("eposta") or "").strip()
    if eposta:
        try:
            validate_email(eposta)
        except ValidationError:
            raise YonetimHatasi("Geçersiz e-posta", "gecersiz")
    return {
        "veri": {"ad": ad, "kart_uid": uid, "rol": rol, "eposta": eposta, "telefon": telefon},
        "ozet": f"Yetkili ekle: {ad} ({Rol(rol).label}), kart {uid}",
        "gereken": _onay("PERSONEL_EKLE_MUDUR" if rol == int(Rol.MUDUR) else "PERSONEL_EKLE"),
        "hedef": f"personel_ekle:{uid}",
    }


def _uygula_personel_ekle(veri):
    if Personel.objects.filter(kart_uid=veri["kart_uid"]).exists() or Kart.objects.filter(uid=veri["kart_uid"]).exists():
        raise YonetimHatasi("Bu kart UID artık kullanımda", "cakisma")
    pin = _rastgele_pin()
    p = Personel(ad=veri["ad"], kart_uid=veri["kart_uid"], rol=veri["rol"], eposta=veri["eposta"],
                 telefon=veri["telefon"], aktif=True)
    p.pin_ayarla(pin)
    p.save()
    return {"personel_id": p.id, "pin_ilet": (p, pin, "Yetkili kaydınız oluşturuldu")}


def _hazirla_personel_rol(ham):
    p = _personel(ham.get("personel_id"))
    yeni = _rol(ham.get("yeni_rol"))
    if yeni == int(p.rol):
        raise YonetimHatasi("Yetkili zaten bu rolde", "gecersiz")
    _yetkili_kumesi_dogrula(_degistirilmis(_mevcut_satirlar(), p.id, rol=yeni))
    yukselis = yeni > int(p.rol)
    anahtar = ("PERSONEL_ROL_YUKSELT_MUDUR" if yeni == int(Rol.MUDUR) else "PERSONEL_ROL_YUKSELT") if yukselis else "PERSONEL_ROL_DUSUR"
    return {
        "veri": {"personel_id": p.id, "yeni_rol": yeni, "eski_rol": int(p.rol)},
        "ozet": f"Rol değiştir: {p.ad}, {Rol(p.rol).label} → {Rol(yeni).label}",
        "gereken": _onay(anahtar),
        "hedef": f"personel:{p.id}",
    }


def _uygula_personel_rol(veri):
    p = Personel.objects.select_for_update().get(id=veri["personel_id"])
    if int(p.rol) != veri["eski_rol"]:
        raise YonetimHatasi("Yetkilinin rolü talepten sonra değişmiş", "durum_degisti")
    p.rol = veri["yeni_rol"]
    p.save(update_fields=["rol"])
    return {}


def _hazirla_personel_durum(ham):
    p = _personel(ham.get("personel_id"))
    aktif = _bool(ham.get("aktif"), "Durum")
    if aktif == bool(p.aktif):
        raise YonetimHatasi("Yetkili zaten bu durumda", "gecersiz")
    _yetkili_kumesi_dogrula(_degistirilmis(_mevcut_satirlar(), p.id, aktif=aktif))
    return {
        "veri": {"personel_id": p.id, "aktif": aktif},
        "ozet": f"Yetkiliyi {'aktif' if aktif else 'pasif'} yap: {p.ad}",
        "gereken": _onay("PERSONEL_AKTIF_ET" if aktif else "PERSONEL_PASIF_ET"),
        "hedef": f"personel:{p.id}",
    }


def _uygula_personel_durum(veri):
    p = Personel.objects.select_for_update().get(id=veri["personel_id"])
    p.aktif = veri["aktif"]
    p.save(update_fields=["aktif"])
    return {}


def _hazirla_pin_sifirla(ham):
    p = _personel(ham.get("personel_id"))
    _telefon_gerekli(p.telefon, "PIN yetkilinin kendi telefonuna iletilir; yetkilinin telefonu kayıtlı değil")
    return {
        "veri": {"personel_id": p.id},
        "ozet": f"PIN sıfırla: {p.ad}",
        "gereken": _onay("PERSONEL_PIN_SIFIRLA"),
        "hedef": f"personel:{p.id}",
    }


def _uygula_pin_sifirla(veri):
    p = Personel.objects.select_for_update().get(id=veri["personel_id"])
    pin = _rastgele_pin()
    p.pin_ayarla(pin)  # hatali deneme sayacini da sifirlar
    p.save(update_fields=["pin_hash", "hatali_deneme"])
    return {"pin_ilet": (p, pin, "PIN'iniz sıfırlandı")}


def _hazirla_bloke_kaldir(ham):
    hedef_turu = str(ham.get("hedef") or "").strip().lower()
    if hedef_turu == "personel":
        nesne = _personel(ham.get("id"))
        uid = nesne.kart_uid
        ad, anahtar = f"yetkili {nesne.ad}", "BLOKE_KALDIR_PERSONEL"
    elif hedef_turu == "kart":
        nesne = Kart.objects.filter(id=_int(ham.get("id"), "Kart no")).first()
        if nesne is None:
            raise YonetimHatasi("Kart bulunamadı", "hedef")
        uid = nesne.uid
        ad, anahtar = f"kart {nesne.uid}", "BLOKE_KALDIR_KART"
        if kart_yasam.kalici_iptal_mi(nesne):
            raise YonetimHatasi("Kayıp/çalıntı bildirilen ya da yenilenen kartın blokesi kaldırılamaz; müşteriye yeni kart verin (KART_YENILE)", "kalici")
    else:
        raise YonetimHatasi("Hedef türü 'personel' ya da 'kart' olmalı", "gecersiz")
    # veritabani "bloke degil" dese bile log "bloke" diyorsa (onaysiz sifirlanmis) talep acilabilmeli, aksi halde kilitlenir
    if not (nesne.bloke or bloke_butunlugu.beklenen_bloke_mu(hedef_turu, nesne.id, uid)):
        raise YonetimHatasi("Hedef zaten bloke değil", "gecersiz")
    return {
        "veri": {"hedef": hedef_turu, "id": nesne.id},
        "ozet": f"Bloke kaldır: {ad}",
        "gereken": _onay(anahtar),
        "hedef": f"bloke:{hedef_turu}:{nesne.id}",
    }


def _uygula_bloke_kaldir(veri):
    model = Personel if veri["hedef"] == "personel" else Kart
    nesne = model.objects.select_for_update().get(id=veri["id"])
    uid = nesne.kart_uid if veri["hedef"] == "personel" else nesne.uid
    if not (nesne.bloke or bloke_butunlugu.beklenen_bloke_mu(veri["hedef"], nesne.id, uid)):
        raise YonetimHatasi("Hedef artık bloke değil", "durum_degisti")
    if veri["hedef"] == "kart" and kart_yasam.kalici_iptal_mi(nesne):
        raise YonetimHatasi("Kart artık kayıp/çalıntı/yenilenmiş; blokesi kaldırılamaz", "kalici")
    nesne.bloke = False
    nesne.hatali_deneme = 0
    if veri["hedef"] == "kart" and nesne.durum == Kart.Durum.GECICI_BLOKE:
        nesne.durum, nesne.durum_zamani = Kart.Durum.AKTIF, timezone.now()
        nesne.save(update_fields=["bloke", "hatali_deneme", "durum", "durum_zamani"])
    else:
        nesne.save(update_fields=["bloke", "hatali_deneme"])
    return {}


def _hazirla_gunluk_limit(ham):
    hesap = Hesap.objects.filter(hesap_no=str(ham.get("hesap_no") or "").strip(), tur=Hesap.Tur.MUSTERI).first()
    if hesap is None:
        raise YonetimHatasi("Müşteri hesabı bulunamadı", "hedef")
    try:
        yeni = Decimal(str(ham.get("yeni_limit")).strip().replace(",", ".")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise YonetimHatasi("Geçersiz limit", "gecersiz")
    azami = Decimal(str(settings.HESAP_GUNLUK_LIMIT_AZAMI))
    if not yeni.is_finite() or yeni <= 0 or yeni > azami:
        raise YonetimHatasi(f"Limit 0 ile {azami:,.2f} TL arasında olmalı", "gecersiz")
    if yeni == hesap.gunluk_limit:
        raise YonetimHatasi("Limit zaten bu değerde", "gecersiz")
    artis = yeni > hesap.gunluk_limit
    return {
        "veri": {"hesap_no": hesap.hesap_no, "yeni_limit": f"{yeni:.2f}", "eski_limit": f"{hesap.gunluk_limit:.2f}"},
        "ozet": f"Günlük limit: hesap {hesap.hesap_no}, {hesap.gunluk_limit:,.2f} → {yeni:,.2f} TL",
        "gereken": _onay("GUNLUK_LIMIT_ARTIR" if artis else "GUNLUK_LIMIT_AZALT"),
        "hedef": f"limit:{hesap.hesap_no}",
    }


def _uygula_gunluk_limit(veri):
    hesap = Hesap.objects.select_for_update().get(hesap_no=veri["hesap_no"])
    if f"{hesap.gunluk_limit:.2f}" != veri["eski_limit"]:
        raise YonetimHatasi("Limit talepten sonra değişmiş", "durum_degisti")
    hesap.gunluk_limit = Decimal(veri["yeni_limit"])
    hesap.save(update_fields=["gunluk_limit"])
    return {}


def _hazirla_terminal_durum(ham):
    t = Terminal.objects.filter(kod=str(ham.get("kod") or "").strip()).first()
    if t is None:
        raise YonetimHatasi("Terminal bulunamadı", "hedef")
    aktif = _bool(ham.get("aktif"), "Durum")
    if aktif == bool(t.aktif):
        raise YonetimHatasi("Terminal zaten bu durumda", "gecersiz")
    return {
        "veri": {"kod": t.kod, "aktif": aktif},
        "ozet": f"Terminali {'aç' if aktif else 'kapat'}: {t.kod}",
        "gereken": _onay("TERMINAL_AKTIF_ET" if aktif else "TERMINAL_PASIF_ET"),
        "hedef": f"terminal:{t.kod}",
    }


def _uygula_terminal_durum(veri):
    t = Terminal.objects.select_for_update().get(kod=veri["kod"])
    t.aktif = veri["aktif"]
    t.save(update_fields=["aktif"])
    return {}


def _hazirla_kart_tanimla(ham):
    hesap = (Hesap.objects.select_related("musteri")
             .filter(hesap_no=str(ham.get("hesap_no") or "").strip(), tur=Hesap.Tur.MUSTERI).first())
    if hesap is None:
        raise YonetimHatasi("Müşteri hesabı bulunamadı", "hedef")
    uid = uid_duzelt(ham.get("kart_uid"))
    if not UID_DESENI.fullmatch(uid):
        raise YonetimHatasi("Kart UID 8-20 karakterlik onaltılık (hex) olmalı", "gecersiz")
    if Kart.objects.filter(uid=uid).exists() or Personel.objects.filter(kart_uid=uid).exists():
        raise YonetimHatasi("Bu kart UID zaten tanımlı", "cakisma")
    if hesap.kartlar.exclude(durum__in=kart_yasam.KALICI).count() >= settings.MAKS_KART_SAYISI:   # iptal kartlar sayılmaz
        raise YonetimHatasi(f"Bir hesaba en fazla {settings.MAKS_KART_SAYISI} kart tanımlanabilir", "limit")
    telefon = _telefon_gerekli(hesap.musteri.telefon, "İlk PIN müşterinin telefonuna iletilir; müşterinin telefonu kayıtlı değil")
    ozeti = _ozet_kontrol(ham, telefon)
    return {
        "veri": {"hesap_no": hesap.hesap_no, "kart_uid": uid, "telefon_ozeti": ozeti},
        "ozet": f"Kart tanımla: {uid} → hesap {hesap.hesap_no} ({hesap.musteri.ad}); ilk PIN {_maske(telefon)} numarasına SMS ile gider",
        "gereken": _onay("KART_TANIMLA"),
        "hedef": f"kart_tanimla:{uid}",
    }


def _uygula_kart_tanimla(veri):
    hesap = Hesap.objects.select_related("musteri").get(hesap_no=veri["hesap_no"])
    if Kart.objects.filter(uid=veri["kart_uid"]).exists() or Personel.objects.filter(kart_uid=veri["kart_uid"]).exists():
        raise YonetimHatasi("Bu kart UID artık kullanımda", "cakisma")
    pin = _rastgele_pin()
    kart = Kart(uid=veri["kart_uid"], hesap=hesap, son_kullanma=kart_yasam.yeni_son_kullanma())
    kart.pin_ayarla(pin)
    kart.save()
    kart_butunlugu.muhurle(kart)
    return {"kart_id": kart.id, "pin_ilet": (hesap.musteri, pin, "Kartınız tanımlandı")}


def _hazirla_kart_yenile(ham):
    eski = Kart.objects.select_related("hesap__musteri").filter(id=_int(ham.get("kart_id"), "Kart no")).first()
    if eski is None:
        raise YonetimHatasi("Kart bulunamadı", "hedef")
    if eski.durum == Kart.Durum.YENILENDI:
        raise YonetimHatasi("Bu kart zaten yenilenmiş", "gecersiz")
    uid = uid_duzelt(ham.get("yeni_uid"))
    if not UID_DESENI.fullmatch(uid):
        raise YonetimHatasi("Yeni kart UID 8-20 karakterlik onaltılık (hex) olmalı", "gecersiz")
    if Kart.objects.filter(uid=uid).exists() or Personel.objects.filter(kart_uid=uid).exists():
        raise YonetimHatasi("Bu kart UID zaten tanımlı", "cakisma")
    hesap = eski.hesap
    if hesap.kartlar.exclude(durum__in=kart_yasam.KALICI).exclude(id=eski.id).count() >= settings.MAKS_KART_SAYISI:
        raise YonetimHatasi(f"Bir hesaba en fazla {settings.MAKS_KART_SAYISI} kart tanımlanabilir", "limit")
    telefon = _telefon_gerekli(hesap.musteri.telefon, "Yeni kartın PIN'i müşterinin telefonuna iletilir; müşterinin telefonu kayıtlı değil")
    ozeti = _ozet_kontrol(ham, telefon)
    return {
        "veri": {"kart_id": eski.id, "yeni_uid": uid, "telefon_ozeti": ozeti},
        "ozet": f"Kart yenile: {eski.uid} iptal, yerine {uid} (hesap {hesap.hesap_no}, {hesap.musteri.ad}); yeni PIN {_maske(telefon)} numarasına SMS ile gider",
        "gereken": _onay("KART_YENILE"),
        "hedef": f"kart_yenile:{eski.id}",
    }


def _uygula_kart_yenile(veri):
    eski = Kart.objects.select_for_update().select_related("hesap__musteri").get(id=veri["kart_id"])
    if eski.durum == Kart.Durum.YENILENDI:
        raise YonetimHatasi("Bu kart artık yenilenmiş", "durum_degisti")
    if Kart.objects.filter(uid=veri["yeni_uid"]).exists() or Personel.objects.filter(kart_uid=veri["yeni_uid"]).exists():
        raise YonetimHatasi("Bu kart UID artık kullanımda", "cakisma")
    pin = _rastgele_pin()
    yeni = Kart(uid=veri["yeni_uid"], hesap=eski.hesap, son_kullanma=kart_yasam.yeni_son_kullanma())
    yeni.pin_ayarla(pin)
    yeni.save()
    kart_butunlugu.muhurle(yeni)
    kart_yasam.iptal_et_yenilenen(eski, yeni)
    return {"kart_id": yeni.id, "pin_ilet": (eski.hesap.musteri, pin, "Yeni kartınız tanımlandı")}


def _hazirla_kart_pin_sifirla(ham):
    kart = Kart.objects.select_related("hesap__musteri").filter(id=_int(ham.get("kart_id"), "Kart no")).first()
    if kart is None:
        raise YonetimHatasi("Kart bulunamadı", "hedef")
    musteri = kart.hesap.musteri
    telefon = _telefon_gerekli(musteri.telefon, "PIN müşterinin telefonuna iletilir; müşterinin telefonu kayıtlı değil")
    ozeti = _ozet_kontrol(ham, telefon)
    return {
        "veri": {"kart_id": kart.id, "telefon_ozeti": ozeti},
        "ozet": f"Müşteri PIN'ini sıfırla: kart {kart.uid} ({musteri.ad}); yeni PIN {_maske(telefon)} numarasına SMS ile gider",
        "gereken": _onay("KART_PIN_SIFIRLA"),
        "hedef": f"kart:{kart.id}",
    }


def _uygula_kart_pin_sifirla(veri):
    kart = Kart.objects.select_for_update().get(id=veri["kart_id"])
    pin = _rastgele_pin()
    kart.pin_ayarla(pin)  # hatali deneme sayacini da sifirlar; bloke durumuna dokunmaz
    kart.save(update_fields=["pin_hash", "hatali_deneme"])
    kart_butunlugu.muhurle(kart)
    return {"pin_ilet": (kart.hesap.musteri, pin, "PIN'iniz sıfırlandı")}


def _hazirla_musteri_telefon(ham):
    musteri = Musteri.objects.filter(id=_int(ham.get("musteri_id"), "Müşteri no")).first()
    if musteri is None:
        raise YonetimHatasi("Müşteri bulunamadı", "hedef")
    yeni = _telefon_gerekli(ham.get("yeni_telefon"), "Yeni telefon")
    if yeni == musteri.telefon:
        raise YonetimHatasi("Telefon zaten bu değerde", "gecersiz")
    eski = _maske(musteri.telefon) if musteri.telefon else "(kayıtlı değil)"
    return {
        "veri": {"musteri_id": musteri.id, "yeni_telefon": yeni, "eski_telefon": musteri.telefon},
        # onaylayici YENI numarayi tam gorur (musteriyle dogrulamak icin), eskisini maskeli
        "ozet": f"Müşteri telefonu: {musteri.ad}, {eski} → {yeni}",
        "gereken": _onay("MUSTERI_TELEFON"),
        "hedef": f"musteri:{musteri.id}",
    }


def _uygula_musteri_telefon(veri):
    musteri = Musteri.objects.select_for_update().get(id=veri["musteri_id"])
    if musteri.telefon != veri["eski_telefon"]:
        raise YonetimHatasi("Müşterinin telefonu talepten sonra değişmiş", "durum_degisti")
    musteri.telefon = veri["yeni_telefon"]
    musteri.save(update_fields=["telefon"])
    return {}


def _hazirla_nakit_coz(ham):
    """Belirsiz teslimi sonuçlandırma talebi. Yalnızca teslimi gerçekten belirsiz olan nakit çekme."""
    islem_id = _int(ham.get("islem_id"), "İşlem no")
    sonuc = str(ham.get("sonuc") or "").strip().upper()
    if sonuc not in services.NAKIT_COZUM_SONUCLARI:
        raise YonetimHatasi("Sonuç VERILDI, VERILMEDI ya da KISMI olmalı", "gecersiz")
    islem = Islem.objects.filter(id=islem_id).first()
    if (islem is None or islem.tur != Islem.Tur.CEKME or islem.durum != Islem.Durum.UYGULANDI
            or not islem.teslim):
        raise YonetimHatasi("Nakit çekme bulunamadı", "hedef")
    if not services.belirsiz_mi(islem):
        raise YonetimHatasi("Bu çekmenin teslimi belirsiz değil (bekleniyor ya da zaten sonuçlanmış)", "durum")
    verilen = ""
    if sonuc == "KISMI":
        try:
            plan = nakit.plan_coz(ham.get("verilen"))
            planlanan = nakit.plan_coz(islem.dagitim_plani)
        except nakit.NakitHatasi as e:
            raise YonetimHatasi(e.mesaj, "gecersiz")
        tutar = nakit.plan_tutari(plan)
        if not plan or not nakit.plan_icinde_mi(plan, planlanan) or not (0 < tutar < islem.tutar):
            raise YonetimHatasi("Fiilen verilen banknotlar planın içinde ve tutardan az olmalı (örn. 200x8)", "gecersiz")
        verilen = nakit.plan_yaz(plan)
    etiket = {"VERILDI": "para müşteriye gitti", "VERILMEDI": "hiç verilmedi (iade)",
              "KISMI": f"eksik verildi: {verilen} (fark iade)"}[sonuc]
    return {
        "veri": {"islem_id": islem.id, "sonuc": sonuc, "verilen": verilen, "tutar": f"{islem.tutar:.2f}"},
        "ozet": f"Nakit çekme #{islem.id} ({islem.tutar:,.2f} TL) sonuçlandır: {etiket}",
        "gereken": _onay("NAKIT_COZ_VERILDI" if sonuc == "VERILDI" else "NAKIT_COZ_IADE"),
        "hedef": f"nakit_coz:{islem.id}",
    }


def _uygula_nakit_coz(veri, talep):
    onaylayanlar = sorted(o.kullanici.get_username()
                          for o in talep.oylar.filter(karar=YonetimOyu.Karar.ONAY).select_related("kullanici"))
    plan = nakit.plan_coz(veri["verilen"]) if veri["sonuc"] == "KISMI" else None
    hata, ters, _ = services._nakit_coz_islemi(
        veri["islem_id"], veri["sonuc"], f"talep#{talep.id}:{talep.talep_eden.get_username()}"[:60], talep.gerekce,
        plan, ek={"talep_id": talep.id, "onaylayanlar": ",".join(onaylayanlar)})
    if hata:
        raise YonetimHatasi(hata[0], hata[1])
    return {"ters_kayit": ters}


def _hazirla_elle_ters_kayit(ham):
    """Uygulanmış havale/yatırmayı elle ters kaydetme talebi (hatalı/çift işlem, müşteri itirazı)."""
    islem_id = _int(ham.get("islem_id"), "İşlem no")
    neden = str(ham.get("neden") or "").strip().upper()
    if neden not in ledger.ELLE_TERS_NEDENLERI:
        raise YonetimHatasi("Neden " + ", ".join(ledger.ELLE_TERS_NEDENLERI) + " olmalı", "gecersiz")
    islem = Islem.objects.select_related("hesap").filter(id=islem_id).first()
    hata = services.elle_ters_kayit_uygun_mu(islem)
    if hata:
        raise YonetimHatasi(*hata)
    buyuk = islem.tutar >= settings.ELLE_TERS_KAYIT_BUYUK_TUTAR
    return {
        "veri": {"islem_id": islem.id, "neden": neden, "tutar": f"{islem.tutar:.2f}"},
        "ozet": f"İşlem #{islem.id} ({islem.get_tur_display()}, {islem.tutar:,.2f} TL) elle ters kaydet: {ledger.ELLE_TERS_NEDENLERI[neden]}",
        "gereken": _onay("ELLE_TERS_KAYIT_BUYUK" if buyuk else "ELLE_TERS_KAYIT"),
        "hedef": f"ters_kayit:{islem.id}",
    }


def _uygula_elle_ters_kayit(veri, talep):
    onaylayanlar = sorted(o.kullanici.get_username()
                          for o in talep.oylar.filter(karar=YonetimOyu.Karar.ONAY).select_related("kullanici"))
    hata, ters = services._elle_ters_kayit_islemi(
        veri["islem_id"], veri["neden"], f"talep#{talep.id}:{talep.talep_eden.get_username()}", talep.gerekce,
        ek={"talep_id": talep.id, "onaylayanlar": ",".join(onaylayanlar)})
    if hata:
        raise YonetimHatasi(*hata)
    return {"ters_kayit": ters}


ISLEYICILER = {
    T.PERSONEL_EKLE: (_hazirla_personel_ekle, _uygula_personel_ekle),
    T.PERSONEL_ROL: (_hazirla_personel_rol, _uygula_personel_rol),
    T.PERSONEL_DURUM: (_hazirla_personel_durum, _uygula_personel_durum),
    T.PERSONEL_PIN_SIFIRLA: (_hazirla_pin_sifirla, _uygula_pin_sifirla),
    T.BLOKE_KALDIR: (_hazirla_bloke_kaldir, _uygula_bloke_kaldir),
    T.GUNLUK_LIMIT: (_hazirla_gunluk_limit, _uygula_gunluk_limit),
    T.TERMINAL_DURUM: (_hazirla_terminal_durum, _uygula_terminal_durum),
    T.KART_TANIMLA: (_hazirla_kart_tanimla, _uygula_kart_tanimla),
    T.KART_YENILE: (_hazirla_kart_yenile, _uygula_kart_yenile),
    T.KART_PIN_SIFIRLA: (_hazirla_kart_pin_sifirla, _uygula_kart_pin_sifirla),
    T.MUSTERI_TELEFON: (_hazirla_musteri_telefon, _uygula_musteri_telefon),
    T.NAKIT_COZ: (_hazirla_nakit_coz, _uygula_nakit_coz),
    T.ELLE_TERS_KAYIT: (_hazirla_elle_ters_kayit, _uygula_elle_ters_kayit),
}


# ------------------------------------------------------------------ talep / onay

def talep_dogrula(tur, ham, gerekce):
    """Talebi doğrular; {veri, ozet, gereken, hedef} döndürür."""
    if tur not in ISLEYICILER:
        raise YonetimHatasi("Geçersiz işlem türü", "tur")
    if len((gerekce or "").strip()) < 10:
        raise YonetimHatasi("Gerekçe en az 10 karakter olmalı", "gerekce")
    hazir = ISLEYICILER[tur][0](ham or {})
    if YonetimTalebi.objects.filter(durum=YonetimTalebi.Durum.BEKLIYOR, hedef=hazir["hedef"]).exists():
        raise YonetimHatasi("Bu hedef için zaten bekleyen bir talep var", "cakisan")
    return hazir


def talep_kaydet(talep, kullanici, ham):
    """Kaydedilmemiş talebi doğrular, sahibini/süresini atar, kaydeder ve loglar."""
    if not kullanici.has_perm("banka.yonetim_talep_et"):
        raise YonetimHatasi("Yönetim işlemi talep etme yetkiniz yok", "yetki")
    hazir = talep_dogrula(talep.tur, ham, talep.gerekce)
    talep.veri = json.dumps(hazir["veri"], ensure_ascii=False, sort_keys=True)
    talep.ozet = hazir["ozet"][:200]
    talep.hedef = hazir["hedef"]
    talep.gereken_onay = hazir["gereken"]
    talep.talep_eden = kullanici
    talep.durum = YonetimTalebi.Durum.BEKLIYOR
    talep.son_tarih = timezone.now() + timedelta(hours=settings.YONETIM_TALEP_SURE_SAAT)
    with transaction.atomic():
        zincir_kilidi()
        talep.save()
        kayit_ekle("yonetim_talebi", {
            "talep_id": talep.id, "tur": talep.tur, "ozet": talep.ozet, "hedef": talep.hedef,
            "gereken_onay": talep.gereken_onay, "talep_eden": kullanici.get_username(),
            "gerekce": talep.gerekce[:300],
        })
    bildirim.yonetim_talebi_acildi(talep)
    return talep


def talep_olustur(kullanici, tur, ham, gerekce):
    return talep_kaydet(YonetimTalebi(tur=tur, gerekce=gerekce), kullanici, ham)


def _kapat(talep, durum):
    talep.durum = durum
    talep.kapanma = timezone.now()
    talep.save(update_fields=["durum", "kapanma"])


def _suresi_dolduysa_kapat(talep):
    if talep.durum == YonetimTalebi.Durum.BEKLIYOR and timezone.now() > talep.son_tarih:
        _kapat(talep, YonetimTalebi.Durum.SURESI_DOLDU)
        kayit_ekle("yonetim_talebi_suresi_doldu", {"talep_id": talep.id})
        return True
    return False


def _itiraz_sonucu(talep):
    """Kapanan talep bir itiraz vakasına bağlıysa vakayı sonuçlandırır (commit sonrası; hata talebi bozmaz)."""
    if talep.durum == YonetimTalebi.Durum.BEKLIYOR:
        return
    from . import itiraz   # döngüsel içe aktarma: itiraz bu modülü kullanır
    try:
        itiraz.talep_sonucu(talep)
    except Exception:
        import logging
        logging.getLogger("banka.yonetim_talepleri").exception("İtiraz vakası talep sonucuna bağlanamadı")


def suresi_dolanlari_kapat():
    for talep_id in YonetimTalebi.objects.filter(
        durum=YonetimTalebi.Durum.BEKLIYOR, son_tarih__lt=timezone.now()
    ).values_list("id", flat=True):
        with transaction.atomic():
            zincir_kilidi()
            talep = YonetimTalebi.objects.select_for_update().get(id=talep_id)
            _suresi_dolduysa_kapat(talep)
        _itiraz_sonucu(YonetimTalebi.objects.get(id=talep_id))


def _uygula(talep):
    """İşlemi uygular (transaction.atomic() içinde). PIN SMS'leri için bekleyen işleri döndürür."""
    personel_ilgili = talep.tur in PERSONEL_TURLERI
    kart_ilgili = talep.tur in KART_TURLERI
    if personel_ilgili and personel_butunlugu.tutarli_mi() is False:
        raise YonetimHatasi(
            "Yetkili kayıtları son onaylı sürümden farklı (onaysız değişiklik). Önce incelenmeli.", "butunluk")
    if kart_ilgili:
        kart_durumu = kart_butunlugu.tutarli_mi()
        if kart_durumu is None:  # baslangic olmadan kart eklemek, mevcut mühürsüz kartları sessizce meşrulaştırırdı
            raise YonetimHatasi(
                "Kart kayıtları için onaylı başlangıç yok (python manage.py kart_goruntu_al). Önce kurulmalı.", "butunluk")
        if kart_durumu is False:
            raise YonetimHatasi(
                "Kart kayıtları son onaylı sürümden farklı (onaysız değişiklik). Önce incelenmeli.", "butunluk")
    veri = json.loads(talep.veri)
    hazirla, uygula = ISLEYICILER[talep.tur]
    hazirla(veri)  # durum talepten sonra degismis olabilir: yeniden dogrula
    sonuc = uygula(veri, talep) if talep.tur in BAGLAMLI_TURLER else uygula(veri)
    if personel_ilgili:
        personel_butunlugu.goruntu_kaydet(f"yonetim_talebi #{talep.id}", talep_id=talep.id)
    if kart_ilgili:
        kart_butunlugu.goruntu_kaydet(f"yonetim_talebi #{talep.id}", talep_id=talep.id)
    return sonuc


def oy_ver(talep_id, kullanici, karar):
    """karar: 'ONAY' ya da 'RED'. Kural ihlali YonetimHatasi; sonuçta güncel talep döner."""
    if not kullanici.has_perm("banka.yonetim_onayla"):
        raise YonetimHatasi("Yönetim işlemini onaylama yetkiniz yok", "yetki")
    karar = YonetimOyu.Karar.RED if str(karar).upper() == "RED" else YonetimOyu.Karar.ONAY
    Durum = YonetimTalebi.Durum
    hata, sonradan, ters_kayitlar = None, [], []
    with transaction.atomic():
        zincir_kilidi()
        talep = YonetimTalebi.objects.select_for_update().filter(id=talep_id).first()
        if talep is None:
            raise YonetimHatasi("Talep bulunamadı", "yok")
        if not _suresi_dolduysa_kapat(talep) and talep.durum == Durum.BEKLIYOR:
            if talep.talep_eden_id == kullanici.id:
                kayit_ekle("yonetim_onay_reddi_kendi_talebi", {"talep_id": talep.id, "kullanici": kullanici.get_username()})
                hata = ("Kendi talebinizi onaylayamazsınız", "kendi_talebi")
            elif YonetimOyu.objects.filter(talep=talep, kullanici=kullanici).exists():
                kayit_ekle("yonetim_onay_reddi_tekrar_oy", {"talep_id": talep.id, "kullanici": kullanici.get_username()})
                hata = ("Bu talep için zaten oy kullandınız", "tekrar")
            elif karar == YonetimOyu.Karar.RED:
                YonetimOyu.objects.create(talep=talep, kullanici=kullanici, karar=karar)
                _kapat(talep, Durum.REDDEDILDI)
                kayit_ekle("yonetim_talebi_reddedildi", {"talep_id": talep.id, "kullanici": kullanici.get_username()})
            else:
                YonetimOyu.objects.create(talep=talep, kullanici=kullanici, karar=karar)
                oy_sayisi = talep.oylar.filter(karar=YonetimOyu.Karar.ONAY).count()
                kayit_ekle("yonetim_onayi", {"talep_id": talep.id, "kullanici": kullanici.get_username(),
                                              "onay": oy_sayisi, "gereken": talep.gereken_onay})
                if oy_sayisi >= talep.gereken_onay:
                    try:
                        with transaction.atomic():
                            sonuc = _uygula(talep)
                        _kapat(talep, Durum.UYGULANDI)
                        kayit_ekle("yonetim_talebi_uygulandi", {"talep_id": talep.id, "tur": talep.tur, "ozet": talep.ozet})
                        if sonuc.get("pin_ilet"):
                            sonradan.append(sonuc["pin_ilet"])
                        if sonuc.get("ters_kayit"):
                            ters_kayitlar.append(sonuc["ters_kayit"])
                    except YonetimHatasi as e:
                        _kapat(talep, Durum.BASARISIZ)
                        kayit_ekle("yonetim_talebi_uygulanamadi", {"talep_id": talep.id, "sebep": e.mesaj})
    for personel, pin, neden in sonradan:
        bildirim.pin_ilet(personel, pin, neden)  # commit sonrasi: PIN yalnizca yetkilinin kendi telefonuna
    for ters in ters_kayitlar:
        bildirim.ters_kayit(ters)  # commit sonrasi: musteriye iade bildirimi
    if hata:
        raise YonetimHatasi(*hata)
    talep.refresh_from_db()
    _itiraz_sonucu(talep)
    return talep


def iptal(talep_id, kullanici):
    """Yalnızca talep sahibi, bekleyen talebini geri çekebilir."""
    with transaction.atomic():
        zincir_kilidi()
        talep = YonetimTalebi.objects.select_for_update().filter(id=talep_id).first()
        if talep is None:
            raise YonetimHatasi("Talep bulunamadı", "yok")
        if talep.talep_eden_id != kullanici.id:
            raise YonetimHatasi("Yalnızca talep sahibi iptal edebilir", "yetki")
        if talep.durum != YonetimTalebi.Durum.BEKLIYOR:
            raise YonetimHatasi("Talep artık beklemiyor", "durum")
        _kapat(talep, YonetimTalebi.Durum.IPTAL)
        kayit_ekle("yonetim_talebi_iptal", {"talep_id": talep.id, "kullanici": kullanici.get_username()})
    _itiraz_sonucu(talep)
    return talep
