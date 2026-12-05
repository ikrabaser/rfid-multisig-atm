"""Başlangıçta ML ayarlarını denetler (`manage.py check`, runserver, test). Yalnızca uyarır; hiçbir şeyi değiştirmez ve karar vermez.

  banka.W001  ML_RISK_MODU tanınmayan bir değerdi (örn. "gölge", "golgee"): sessizce "kapali" sayıldı, yani ML hiç çalışmaz.
  banka.W002  Gölge mod açık ama model dosyası yok: skorlar boş kalır. `python manage.py ml_risk_egit` ile oluştur.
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
