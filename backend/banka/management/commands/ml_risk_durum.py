"""ML risk katmanının durumunu tek ekranda gösterir (Command Center'daki bölümün komut satırı karşılığı). Salt okunur.

  python manage.py ml_risk_durum
  python manage.py ml_risk_durum --katı     model gölge modda kullanılamıyorsa sıfır olmayan çıkış kodu (betik/izleme için)
  python manage.py ml_risk_durum --karisim-hata   penceredeki skorlardan biri bile başka modelle üretildiyse sıfır olmayan çıkış kodu
  python manage.py ml_risk_durum --json     aynı bilgi makine okunur JSON olarak (işlem satırları ve kişisel veri içermez)

Gösterilenler: mod, model mührü ve zincirle eşleşme, eğitim kaynağı, son 7 günün kural/ML sayıları ve bu skorların kaçının yüklü
modelle üretildiği (zincirdeki gölge kayıtlarından; başka modelle skorlananlar varsa uyarır).
"""
import json

from django.core.management.base import BaseCommand, CommandError

from banka import dashboard_data


class Command(BaseCommand):
    help = "ML risk katmanının durumunu gösterir (salt okunur)"

    def add_arguments(self, p):
        p.add_argument("--katı", "--kati", action="store_true", dest="kati",
                       help="Gölge mod açıkken model kullanılamıyorsa hata ile çık")

        p.add_argument("--karisim-hata", action="store_true", dest="karisim_hata",
                       help="Penceredeki skorlardan biri bile zincir kaydına göre başka modelle üretildiyse hata ile çık")
        p.add_argument("--json", action="store_true", dest="json", help="Çıktıyı JSON olarak ver")

    def handle(self, *args, **o):
        d = dashboard_data.ml_karsilastirma()
        if o["json"]:
            self.stdout.write(json.dumps(self._json(d), ensure_ascii=False, sort_keys=True))
            if o["kati"] and d["durum"] == "model_yok":
                raise CommandError("ML gölge modu açık ama model kullanılamıyor")
            self._karisim_denetimi(o, d)
            return
        yaz = self.stdout.write
        yaz(f"ML modu: {d['mod']}" + (" (hiçbir şey hesaplanmıyor)" if d["durum"] == "kapali" else ""))
        yaz(f"Eşikler: kural ≥ {d['kural_esik']}, ML ≥ {d['ml_esik']}")
        if d["durum"] == "kapali":
            return
        if d["durum"] == "model_yok":
            yaz(f"Model KULLANILAMIYOR: {d['sebep']}")
            yaz("Gölge skorlar boş kalır, işlemler etkilenmez. Düzeltmek için: python manage.py ml_risk_egit")
            if o["kati"]:
                raise CommandError("ML gölge modu açık ama model kullanılamıyor")
            return
        olay = f" ({d['egitim_olay']} olay)" if d.get("egitim_olay") is not None else ""
        yaz(f"Model hazır: mühür {d['muhur']}…, zincirle eşleşiyor, eğitim kaynağı {d['kaynak']}{olay}")
        if d.get("egitim_yas_gun") is not None:
            yaz(f"Model {d['egitim_yas_gun']} gün önce eğitildi; o günden beri {d['egitimden_sonra']} işlem skorlandı."
                + (" Eski: yeniden eğitmeyi düşün (ml_risk_egit --kaynak veritabani --kuru ile önce bak)." if d["eski"] else ""))
        s = d["sayim"]
        yaz(f"Son {d['pencere_gun']} gün: {s['uygun']} çekme/havale, {s['toplam']} tanesi ML ile skorlandı")
        if s["toplam"]:
            yaz(f"  ikisi de işaretledi {s['ikisi']}, yalnız ML {s['yalniz_ml']}, yalnız kural {s['yalniz_kural']}, hiçbiri {s['hicbiri']}")
            m = d.get("model_karisimi")
            if m and m["baska_model"]:
                yaz(f"  UYARI: {m['baska_model']} skor başka bir modelle üretildi (zincir kaydına göre), {m['son_model']} tanesi yüklü modelle"
                    + (f", {m['izsiz']} tanesinin zincir kaydı yok" if m["izsiz"] else "")
                    + "; yüzdelikler karışık olabilir, eşik seçerken ml_risk_esik --son-modelle kullan.")
            elif m and m["izsiz"]:
                yaz(f"  {m['izsiz']} skorun zincir kaydı yok (hangi modelle üretildiği bilinemiyor), {m['son_model']} tanesi yüklü modelle")
        else:
            yaz("  Henüz skorlanan işlem yok; gölge mod açıkken çekme/havale oldukça dolar.")
        self._karisim_denetimi(o, d)

    @staticmethod
    def _karisim_denetimi(o, d):
        baska = (d.get("model_karisimi") or {}).get("baska_model", 0)
        if o["karisim_hata"] and baska:
            raise CommandError(f"{baska} skor başka bir modelle üretildi (zincir kaydına göre): yüzdelikler karışık, eşik seçmeden önce ml_risk_esik --son-modelle ile bak")

    @staticmethod
    def _json(d):
        """Panel verisinden yalnızca sayısal/durum alanları: işlem satırları, hesap adları ve gerekçeler dışarı çıkmaz."""
        anahtarlar = ("mod", "durum", "sebep", "kural_esik", "ml_esik", "pencere_gun", "muhur", "kaynak", "egitim_olay",
                      "egitim_yas_gun", "egitimden_sonra", "eski")
        cikti = {k: d[k] for k in anahtarlar if k in d}
        if d.get("sayim"):
            cikti["sayim"] = dict(d["sayim"])
        if d.get("model_karisimi"):
            cikti["model_karisimi"] = dict(d["model_karisimi"])
        return cikti
