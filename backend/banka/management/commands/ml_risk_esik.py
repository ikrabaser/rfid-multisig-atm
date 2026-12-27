"""Gölge modda biriken ML puanlarından işaret eşiği kalibrasyonu raporu (yalnızca okur, hiçbir şeyi değiştirmez).

  python manage.py ml_risk_esik                  son 7 gün, hedef işaret oranı %2
  python manage.py ml_risk_esik --gun 30 --hedef 0.01
  python manage.py ml_risk_esik --json           aynı rapor makine okunur JSON olarak (yalnızca sayılar; işlem satırı içermez)
  python manage.py ml_risk_esik --son-modelle    yalnızca son model eğitiminden SONRA skorlanan işlemleri kullan (modeller karışmaz)
  python manage.py ml_risk_esik --karisim-hata   pencerede başka modelle skorlanan işlem varsa raporu yazar, sıfır olmayan çıkış kodu verir
  python manage.py ml_risk_esik --kayma-hata     raporu yazar, eğitim verisinden kayma görürse sıfır olmayan çıkış kodu verir (zamanlanmış kontrol için)

ETİKET YOKTUR: rapor tespit başarısını değil, bir eşiğin kaç alarm üreteceğini ve modelin bu veriye uyup uymadığını gösterir
(banka/ml_risk/kalibrasyon.py). Önerilen değeri ML_RISK_ISARET_PUANI ile elle ayarlarsın; panelin "işaretledi" eşiği budur ve işlem kararına girmez.

Model yeniden eğitildiyse pencere iki farklı modelin puanını karıştırabilir (puan, eğitim skorlarının yüzdeliğidir; her model kendi dağılımına
göre puanlar). Hangi modelin skorladığı hash zincirindeki `ml_risk_golge` kaydından (model mührü) KESİN olarak okunur; kaydı olmayan işlemler
için son eğitim tarihine göre tahmin edilir. Rapor, son modelden farklı modelle skorlananların sayısını uyarı olarak yazar; `--son-modelle`
bunları baştan dışarıda bırakır.
"""
import json
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from banka import ml_golge
from banka.ml_risk import kalibrasyon
from banka.models import Islem


class Command(BaseCommand):
    help = "Gölge ML puanlarından işaret eşiği kalibrasyonu raporu"

    def add_arguments(self, p):
        p.add_argument("--gun", type=int, default=7, help="Son kaç günün işlemleri (varsayılan 7)")
        p.add_argument("--son-modelle", action="store_true", dest="son_modelle",
                       help="Yalnızca son model eğitiminden sonra skorlanan işlemleri kullan (zincirde eğitim kaydı yoksa hata verir)")
        p.add_argument("--kayma-hata", action="store_true", dest="kayma_hata",
                       help="Kayma uyarısı varsa rapordan sonra hata ile çık (çıkış kodu 1)")
        p.add_argument("--karisim-hata", action="store_true", dest="karisim_hata",
                       help="Pencerede son modelden farklı modelle skorlanan işlem varsa rapordan sonra hata ile çık (çıkış kodu 1)")
        p.add_argument("--json", action="store_true", dest="json", help="Raporu JSON olarak ver (insan okur metin yerine)")
        p.add_argument("--hedef", type=float, default=0.02, help="İstenen en yüksek işaret oranı, 0-1 (varsayılan 0.02)")

    def handle(self, *args, **o):
        if o["gun"] < 1:
            raise CommandError("--gun en az 1 olmalı")
        if not 0 < o["hedef"] < 1:
            raise CommandError("--hedef 0 ile 1 arasında olmalı (örn. 0.02 = %2)")
        pencere = timezone.now() - timedelta(days=o["gun"])
        egitim = ml_golge.son_egitim_zamani()
        if o["son_modelle"] and egitim is None:
            raise CommandError("--son-modelle için zincirde model eğitim kaydı gerekir (önce ml_risk_egit çalıştır)")
        tum = list(Islem.objects.filter(
            ml_puan__isnull=False, olusturma__gte=pencere, tur__in=[Islem.Tur.CEKME, Islem.Tur.HAVALE],
        ).values_list("id", "ml_puan", "risk_skoru", "olusturma"))
        # Hangi modelle skorlandı: zincir kaydı kesin bilgidir; yoksa son eğitim tarihine göre tahmin edilir.
        guncel = ml_golge.son_egitim_muhuru()
        izler = ml_golge.skor_modelleri([i for i, *_ in tum], en_erken=min((z for *_, z in tum), default=pencere) - timedelta(minutes=5))
        kesin_eski, tahmin_eski, satirlar = 0, 0, []
        for i, ml_puani, kural_skoru, z in tum:
            if guncel is not None and i in izler:
                eski, kesin = izler[i] != guncel, True
            else:
                eski, kesin = bool(egitim and z < egitim), False
            if eski and o["son_modelle"]:
                continue
            if eski:
                kesin_eski, tahmin_eski = kesin_eski + kesin, tahmin_eski + (not kesin)
            satirlar.append((ml_puani, kural_skoru, z))
        disarida = len(tum) - len(satirlar)
        if not satirlar:
            if o["json"]:
                self.stdout.write(json.dumps({"gun": o["gun"], "n": 0}, sort_keys=True))
                return
            self.stdout.write(f"Son {o['gun']} günde skorlanan işlem yok. Önce gölge modu aç (ML_RISK_MODU=golge) ve işlem biriktir.")
            return
        ml, kural = [a for a, _, _ in satirlar], [b for _, b, _ in satirlar]
        s = kalibrasyon.analiz(ml, kural, settings.RISK_EK_ONAY_ESIGI, hedef_oran=o["hedef"])
        onceki = kesin_eski + tahmin_eski
        if onceki:
            parcalar = []
            if kesin_eski:
                parcalar.append(f"{kesin_eski} işlem, zincir kaydına göre son eğitilen modelden farklı (başka bir modelle) skorlandı")
            if tahmin_eski:
                parcalar.append(f"{tahmin_eski} işlem son model eğitiminden ({timezone.localtime(egitim):%d.%m.%Y %H:%M}) önce, "
                                "büyük olasılıkla başka bir modelle skorlandı")
            s["uyarilar"].append("; ".join(parcalar) + "; puanlar iki farklı dağılımı karıştırıyor olabilir.")
        if o["json"]:
            self.stdout.write(json.dumps({
                "gun": o["gun"], "hedef": o["hedef"], "n": s["n"], "yuzdelikler": s["yuzdelikler"], "adaylar": s["adaylar"],
                "oneri": s["oneri"], "uyarilar": s["uyarilar"], "kural_esik": settings.RISK_EK_ONAY_ESIGI,
                "ml_esik": settings.ML_RISK_ISARET_PUANI, "onceki_model_skoru": onceki, "onceki_model_kesin": kesin_eski,
                "disarida_birakilan": disarida,
                "son_modelle": o["son_modelle"], "son_egitim": egitim.isoformat() if egitim else None}, ensure_ascii=False, sort_keys=True))
            self._kayma_denetimi(o, s)
            self._karisim_denetimi(o, onceki)
            return
        yz = s["yuzdelikler"]
        kapsam = f", yalnızca son model eğitiminden ({timezone.localtime(egitim):%d.%m.%Y %H:%M}) sonrası" if o["son_modelle"] else ""
        self.stdout.write(f"Son {o['gun']} gün{kapsam}: {s['n']} skorlanan çekme/havale. ML puan yüzdelikleri: "
                          + ", ".join(f"p{q}={yz[q]}" for q in (50, 90, 95, 99)) + f", en yüksek={yz[100]}")
        self.stdout.write(f"Kural işaret eşiği: {settings.RISK_EK_ONAY_ESIGI}; şu anki ML işaret eşiği: {settings.ML_RISK_ISARET_PUANI}\n")
        self.stdout.write(f"{'ML eşiği':>9}{'işaretli':>10}{'oran':>8}{'beklenen':>10}{'ikisi de':>10}{'yalnız ML':>11}")
        for a in s["adaylar"]:
            self.stdout.write(f"{a['esik']:>9}{a['isaretli']:>10}{a['oran']:>8.1%}{a['beklenen']:>10.1%}{a['ikisi']:>10}{a['yalniz_ml']:>11}"
                              + ("   ← kayma?" if a["kayma"] else ""))
        self.stdout.write("")
        if s["oneri"] is not None:
            self.stdout.write(f"Hedef işaret oranı {o['hedef']:.1%} için en küçük eşik: ML_RISK_ISARET_PUANI={s['oneri']}")
        for u in s["uyarilar"]:
            self.stdout.write(f"UYARI: {u}")
        self.stdout.write("Not: etiket olmadığı için bu rapor alarm hacmini ve veri kaymasını gösterir; yakalama başarısını göstermez.")
        self._kayma_denetimi(o, s)
        self._karisim_denetimi(o, onceki)

    @staticmethod
    def _karisim_denetimi(o, onceki):
        if o["karisim_hata"] and onceki:
            raise CommandError(f"{onceki} işlem son modelden farklı bir modelle skorlandı: puanlar karışık, --son-modelle ile tekrar bak")

    @staticmethod
    def _kayma_denetimi(o, s):
        if o["kayma_hata"] and any(a["kayma"] for a in s["adaylar"]):
            raise CommandError("Gözlenen alarm oranı beklenenin çok üstünde: model bu trafiğe uymuyor olabilir, yeniden eğitmeyi düşün")
