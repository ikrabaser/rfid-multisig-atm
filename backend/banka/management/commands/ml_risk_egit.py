"""ML risk modelini eğitir, mühürlü dosyaya yazar ve mührü hash zincirine kaydeder; ya da mevcut modeli doğrular.

  python manage.py ml_risk_egit                              sentetik veriyle eğit, ML_RISK_MODEL_YOLU'na yaz
  python manage.py ml_risk_egit --kaynak veritabani          bu veritabanındaki uygulanmış çekme/havale geçmişinden eğit
  python manage.py ml_risk_egit --kaynak veritabani --gun 30 yalnızca son 30 günün işlemleri eğitim örneği olur
  python manage.py ml_risk_egit --dogrula                    dosya mührü + zincirdeki son eğitim kaydı eşleşiyor mu?
  python manage.py ml_risk_egit --dogrula --json            doğrulama sonucu JSON (geçersizse yine hata kodu 1 verir)
  python manage.py ml_risk_egit --kaynak veritabani --kuru   hiçbir şey yazmadan: kaç olay çıkar, yeterli mi, özellikler nasıl dağılıyor

Sonra sunucuyu ML_RISK_MODU=golge ile başlat. Dürüst sınırlar: sentetik model, gerçek müşteri davranışını bilmez. Veritabanı kaynağı ise
yalnızca veritabanında ne varsa onu "normal" sayar: içinde saldırı ya da demo/simülasyon verisi varsa model onu da öğrenir, etiket yoktur.
Eğitim kaynağı zincire yazılır ve panelde görünür.
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from banka import ml_golge
from banka.ml_risk import degerlendir, ozellikler, sentetik
from banka.ml_risk.orman import IsolationForest


class Command(BaseCommand):
    help = "ML risk modelini eğitir (mühürlü) ya da doğrular"

    def add_arguments(self, p):
        p.add_argument("--dogrula", action="store_true", help="Eğitmeden mevcut modeli doğrula")
        p.add_argument("--kuru", action="store_true", help="Eğitme ve yazma; yalnızca veri hazırlığı özetini göster")
        p.add_argument("--json", action="store_true", help="--dogrula ile: sonucu JSON olarak ver")
        p.add_argument("--yol", help="Model dosyası (varsayılan: ML_RISK_MODEL_YOLU)")
        p.add_argument("--kaynak", choices=("sentetik", "veritabani"), default="sentetik")
        p.add_argument("--gun", type=int, default=0, help="veritabani: yalnızca son N günün işlemleri eğitim örneği (0 = hepsi)")
        p.add_argument("--en-az", type=int, default=500, dest="en_az", help="veritabani: gereken en az eğitim olayı sayısı")
        p.add_argument("--tohum", type=int, default=1)
        p.add_argument("--musteri", type=int, default=200)
        p.add_argument("--agac", type=int, default=100)

    def handle(self, *args, **o):
        yol = o["yol"] or settings.ML_RISK_MODEL_YOLU
        if o["json"] and not o["dogrula"]:
            raise CommandError("--json yalnızca --dogrula ile kullanılır")
        if o["dogrula"]:
            model, sebep = ml_golge.modeli_yukle(yol)
            if model is None:
                if o["json"]:
                    self.stdout.write(json.dumps({"gecerli": False, "sebep": sebep}, ensure_ascii=False, sort_keys=True))
                raise CommandError(f"Model geçersiz: {sebep}")
            bilgi = getattr(model, "egitim_bilgisi", {})
            if o["json"]:
                self.stdout.write(json.dumps({"gecerli": True, "muhur": model.muhur(), "agac": len(model.agaclar),
                                              "kaynak": bilgi.get("kaynak"), "olay_sayisi": bilgi.get("olay_sayisi")},
                                             ensure_ascii=False, sort_keys=True))
                return
            kaynak = f", kaynak {bilgi.get('kaynak', 'belirtilmemiş')} ({bilgi['olay_sayisi']} olay)" if "olay_sayisi" in bilgi else \
                f", kaynak {bilgi.get('kaynak', 'belirtilmemiş')}"
            self.stdout.write(f"Model geçerli: mühür {model.muhur()[:16]}…, {len(model.agaclar)} ağaç{kaynak}, zincirdeki eğitim kaydıyla eşleşiyor.")
            return
        if o["kaynak"] == "veritabani":
            veri = ml_golge.veritabanindan_vektorler(gun=o["gun"] or None)
            X = veri["X"]
            if o["kuru"]:
                self._kuru_ozet(X, f"veritabanı: {veri['hesap']} hesap, {veri['atlanan']} olay defter satırı olmadığı için atlandı",
                                o["en_az"])
                return
            if len(X) < o["en_az"]:
                raise CommandError(
                    f"Yeterli geçmiş yok: {len(X)} olay (en az {o['en_az']} gerekir; {veri['hesap']} hesap, {veri['atlanan']} olay defter satırı "
                    "olmadığı için atlandı). Daha fazla veri biriktir, --en-az'ı düşür ya da --kaynak sentetik kullan.")
            bilgi = {"kaynak": "veritabani", "olay_sayisi": len(X)}
            ad = f"{len(X)} gerçek olay ({veri['hesap']} hesap" + (f", {veri['atlanan']} atlandı" if veri["atlanan"] else "") + ")"
        else:
            egitim, _ = sentetik.veri_uret(tohum=o["tohum"], musteri=o["musteri"], test_gun=1, saldiri=1)
            X = [v for _, v, _ in degerlendir.ozellikleri_cikar(egitim)]
            if o["kuru"]:
                self._kuru_ozet(X, "sentetik müşteriler", 0)
                return
            bilgi = {"kaynak": "sentetik", "olay_sayisi": len(X)}
            ad = f"{len(X)} sentetik normal olay"
        model = IsolationForest.egit(X, ozellikler.OZELLIK_KODLARI, agac_sayisi=o["agac"], tohum=o["tohum"])
        ml_golge.modeli_yaz(model, yol, bilgi)
        self.stdout.write(f"Model yazıldı: {yol}\n  {ad}, {o['agac']} ağaç, mühür {model.muhur()[:16]}… (zincire kaydedildi)")
        self.stdout.write("Gölge modu açmak için: ML_RISK_MODU=golge")

    def _kuru_ozet(self, X, kaynak, en_az):
        """Hiçbir şey yazmaz (model dosyası da, zincir kaydı da): eğitimin neye bakacağını önceden gösterir."""
        self.stdout.write(f"Deneme çalıştırması, yazılan bir şey yok. Kaynak: {kaynak}.")
        yeterli = len(X) >= en_az
        self.stdout.write(f"  {len(X)} eğitim olayı" + (f" (en az {en_az} gerekir: " + ("yeterli" if yeterli else "YETERSİZ") + ")" if en_az else ""))
        if not X:
            return
        self.stdout.write(f"  {'özellik':<18}{'en az':>10}{'medyan':>10}{'en çok':>10}")
        for i, kod in enumerate(ozellikler.OZELLIK_KODLARI):
            sutun = sorted(v[i] for v in X)
            self.stdout.write(f"  {kod:<18}{sutun[0]:>10.2f}{sutun[len(sutun) // 2]:>10.2f}{sutun[-1]:>10.2f}")
