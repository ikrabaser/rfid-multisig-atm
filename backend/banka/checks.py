"""Başlangıçta ML ayarlarını denetler (`manage.py check`, runserver, test). Yalnızca uyarır; hiçbir şeyi değiştirmez ve karar vermez.

  banka.W001  ML_RISK_MODU tanınmayan bir değerdi (örn. "gölge", "golgee"): sessizce "kapali" sayıldı, yani ML hiç çalışmaz.
  banka.W002  Gölge mod açık ama model dosyası yok: skorlar boş kalır. `python manage.py ml_risk_egit` ile oluştur.
  banka.W003  Sayısal bir ortam değişkeni geçersizdi ya da izinli aralığın dışındaydı: sessizce varsayılana dönülmüştü
              (örn. GIRIS_MAKS_HATA=2 → 5). Hangi değerin neden reddedildiği yazılır.
              Mantıksal ayarlar da aynı kayda girer: yalnızca "0" ya da "1" geçerlidir; "true", "evet", boş değer KAPALI sayılır
              (örn. DJANGO_HTTPS=true yazan, HTTPS zorunluluğunu açtığını sanırdı).
  banka.W004  Risk eşikleri sıralı değil: EK_ONAY < RED < BLOKE olmalı, yoksa ara basamak hiç çalışmaz.
  (W005/W006, DJANGO_DEBUG'ın girilen değerine bakar: test koşucusu DEBUG'ı kendisi kapattığı için `settings.DEBUG` yanıltır.)
  banka.W007  Canlıya benzer çalışmada ALLOWED_HOSTS içinde "*" var: Host başlığı denetimi fiilen kapalı.
  banka.W005  Canlıya benzer çalışma (DEBUG kapalı ya da DJANGO_HTTPS=1) ama bir anahtar/parola hâlâ geliştirme varsayılanında:
              kodda yazılı olduğu için herkes bilir. Yalnızca adını yazar, değerini asla.
  banka.W006  DEBUG kapalıyken yalnızca geliştirme içindir denen uçlar (web simülatörü, tek kişilik nakit çözme, operasyon simülasyonu)
              açıkça açılmış; tek kişilik nakit çözme dört göz kuralını atlar.
"""
import os

from django.conf import settings
from django.core.checks import Warning, register


@register()
def ml_ayarlari(app_configs, **kwargs):
    uyarilar = []
    girilen = getattr(settings, "ML_RISK_MODU_GIRILEN", "")
    if girilen and girilen not in ("kapali", "golge"):
        uyarilar.append(Warning(
            f'ML_RISK_MODU="{girilen}" tanınmıyor; "kapali" sayıldı ve ML hiç çalışmıyor.',
            hint='Geçerli değerler: "kapali" ya da "golge" (ASCII, ö/ğ olmadan).', id="banka.W001"))
    if settings.ML_RISK_MODU == "golge" and not os.path.exists(settings.ML_RISK_MODEL_YOLU):
        uyarilar.append(Warning(
            f"ML gölge modu açık ama model dosyası yok: {settings.ML_RISK_MODEL_YOLU}. Skorlar boş kalır, işlemler etkilenmez.",
            hint="python manage.py ml_risk_egit", id="banka.W002"))
    return uyarilar


@register()
def ayar_degerleri(app_configs, **kwargs):
    uyarilar = []
    for ad, (girilen, kullanilan, (en_az, en_fazla)) in sorted(getattr(settings, "GECERSIZ_AYARLAR", {}).items()):
        uyarilar.append(Warning(
            f'{ad}="{girilen}" reddedildi; varsayılan {kullanilan} kullanılıyor ('
            + (f"geçerli aralık {en_az}–{en_fazla}, tam sayı" if en_fazla is not None else f"geçerli: {en_az} ya da daha büyük bir sayı") + ").",
            id="banka.W003"))
    for ad, (girilen, kullanilan) in sorted(getattr(settings, "GECERSIZ_BOOL_AYARLAR", {}).items()):
        uyarilar.append(Warning(
            f'{ad}="{girilen}" geçersiz: yalnızca "0" ya da "1" kabul edilir; "{girilen}" KAPALI sayıldı.',
            hint=f'Açmak için {ad}=1, kapatmak için {ad}=0 yaz.', id="banka.W003"))
    ek, red, bloke = settings.RISK_EK_ONAY_ESIGI, settings.RISK_RED_ESIGI, settings.RISK_BLOKE_ESIGI
    if not ek < red < bloke:
        uyarilar.append(Warning(
            f"Risk eşikleri sıralı değil: RISK_EK_ONAY_ESIGI={ek}, RISK_RED_ESIGI={red}, RISK_BLOKE_ESIGI={bloke}.",
            hint="EK_ONAY < RED < BLOKE olmalı; aksi halde ek onay ya da red basamağı hiç devreye girmez.", id="banka.W004"))
    return uyarilar


GELISTIRME_ONEKI = "gelistirme"
GIZLI_AYARLAR = ("SECRET_KEY", "KOPRU_API_ANAHTARI", "LOG_HMAC_ANAHTARI", "KART_MAC_ANAHTARI", "KART_IMZA_ANAHTARI",
                 "CENTRIFUGO_API_ANAHTARI", "CENTRIFUGO_HMAC_ANAHTARI")
GELISTIRME_UCLARI = ("SIMULATOR_AKTIF", "NAKIT_COZ_TEK_KISI", "OPERASYON_SIM_AKTIF")


def _canliya_benzer():
    return (not settings.GELISTIRME_ORTAMI) or settings.API_SADECE_HTTPS


@register()
def gizli_ayarlar(app_configs, **kwargs):
    """Canlıya benzer çalışmada geliştirme anahtarlarını ve geliştirme uçlarını yakalar. Değerleri asla yazmaz."""
    uyarilar = []
    if _canliya_benzer():
        varsayilanda = [ad for ad in GIZLI_AYARLAR if str(getattr(settings, ad, "")).startswith(GELISTIRME_ONEKI)]
        veritabani = settings.DATABASES.get("default", {})
        if veritabani.get("ENGINE", "").endswith("postgresql") and veritabani.get("PASSWORD") == "kasa":
            varsayilanda.append("POSTGRES_PASSWORD")
        if varsayilanda:
            uyarilar.append(Warning(
                "Canlıya benzer çalışmada geliştirme varsayılanı kullanılan ayarlar: " + ", ".join(varsayilanda) + ".",
                hint="Bu değerler kodda yazılı olduğu için herkes tarafından bilinir; ortam değişkeniyle kendi gizli değerini ver.",
                id="banka.W005"))
    if _canliya_benzer() and "*" in settings.ALLOWED_HOSTS:
        uyarilar.append(Warning(
            'Canlıya benzer çalışmada ALLOWED_HOSTS içinde "*" var: Host başlığı denetimi fiilen kapalı.',
            hint="DJANGO_ALLOWED_HOSTS ortam değişkenine yalnızca gerçek alan adlarını yaz (virgülle ayır).", id="banka.W007"))
    if not settings.GELISTIRME_ORTAMI:
        acik = [ad for ad in GELISTIRME_UCLARI if getattr(settings, ad, False)]
        if acik:
            uyarilar.append(Warning(
                "DEBUG kapalıyken geliştirme uçları açık: " + ", ".join(acik) + ".",
                hint="NAKIT_COZ_TEK_KISI dört göz kuralını atlar. Gerçek ortamda 0 yap; yalnızca geliştirmede açık kalmalı.",
                id="banka.W006"))
    return uyarilar
