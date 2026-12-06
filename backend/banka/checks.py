"""Başlangıçta ML ayarlarını denetler (`manage.py check`, runserver, test). Yalnızca uyarır; hiçbir şeyi değiştirmez ve karar vermez.

  banka.W001  ML_RISK_MODU tanınmayan bir değerdi (örn. "gölge", "golgee"): sessizce "kapali" sayıldı, yani ML hiç çalışmaz.
  banka.W002  Gölge mod açık ama model dosyası yok: skorlar boş kalır. `python manage.py ml_risk_egit` ile oluştur.
  banka.W003  Sayısal bir ortam değişkeni geçersizdi ya da izinli aralığın dışındaydı: sessizce varsayılana dönülmüştü
              (örn. GIRIS_MAKS_HATA=2 → 5). Hangi değerin neden reddedildiği yazılır.
  banka.W004  Risk eşikleri sıralı değil: EK_ONAY < RED < BLOKE olmalı, yoksa ara basamak hiç çalışmaz.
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
            f'{ad}="{girilen}" reddedildi; varsayılan {kullanilan} kullanılıyor (geçerli aralık {en_az}–{en_fazla}, tam sayı).',
            id="banka.W003"))
    ek, red, bloke = settings.RISK_EK_ONAY_ESIGI, settings.RISK_RED_ESIGI, settings.RISK_BLOKE_ESIGI
    if not ek < red < bloke:
        uyarilar.append(Warning(
            f"Risk eşikleri sıralı değil: RISK_EK_ONAY_ESIGI={ek}, RISK_RED_ESIGI={red}, RISK_BLOKE_ESIGI={bloke}.",
            hint="EK_ONAY < RED < BLOKE olmalı; aksi halde ek onay ya da red basamağı hiç devreye girmez.", id="banka.W004"))
    return uyarilar
