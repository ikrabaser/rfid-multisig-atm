"""`dekont` ve `ekstre` komutları: çıktı biçimleri, doğrulama çıkış kodu, CSV dosyası, hata mesajları."""
import io
import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from . import services
from .models import Islem, LogKaydi
from .tests import Yardimci


@override_settings(MESAI_DISI_KURALI=False)
class BelgeKomutlariTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)

    def cek(self, tutar="1000"):
        return services.islem_baslat(self.giris(), "CEKME", tutar)["islem_id"]

    def calistir(self, komut, *arg):
        cikti = io.StringIO()
        call_command(komut, *arg, stdout=cikti)
        return cikti.getvalue()

    def test_dekont_metin_ciktisi(self):
        i = self.cek()
        c = self.calistir("dekont", str(i))
        self.assertIn(f"DEKONT VX-{i:08d}", c)
        self.assertIn("CEKME", c)
        self.assertIn("10**01", c)
        self.assertNotIn("100001", c)

    def test_dekont_json_dosyaya_kaydedilip_dogrulanir(self):
        i = self.cek()
        yol = str(Path(self.dizin.name) / "d.json")
        Path(yol).write_text(self.calistir("dekont", str(i), "--json"), encoding="utf-8")
        self.assertIn("Dekont geçerli", self.calistir("dekont", "--dogrula", yol))

    def test_degistirilmis_dekont_dosyasi_hata_kodu_verir(self):
        i = self.cek()
        yol = str(Path(self.dizin.name) / "d.json")
        d = json.loads(self.calistir("dekont", str(i), "--json"))
        d["tutar"] = "1.00"
        Path(yol).write_text(json.dumps(d), encoding="utf-8")
        with self.assertRaises(CommandError) as h:
            self.calistir("dekont", "--dogrula", yol)
        self.assertIn("DEKONT GEÇERSİZ", str(h.exception))

    def test_dekont_hatalari(self):
        with self.assertRaises(CommandError):
            self.calistir("dekont")                                   # numara da dosya da yok
        with self.assertRaises(CommandError):
            self.calistir("dekont", "999999")                         # işlem yok
        with self.assertRaises(CommandError):
            self.calistir("dekont", "--dogrula", str(Path(self.dizin.name) / "yok.json"))
        bozuk = Path(self.dizin.name) / "bozuk.json"
        bozuk.write_text("{", encoding="utf-8")
        with self.assertRaises(CommandError):
            self.calistir("dekont", "--dogrula", str(bozuk))
        i = self.cek()
        Islem.objects.filter(pk=i).update(durum="BASARISIZ")
        with self.assertRaises(CommandError):
            self.calistir("dekont", str(i))                           # uygulanmamış işlem

    def test_dekont_komutu_hicbir_sey_yazmaz(self):
        i = self.cek()
        onceki = LogKaydi.objects.count()
        self.calistir("dekont", str(i))
        self.assertEqual(LogKaydi.objects.count(), onceki)

    def test_ekstre_metin_json_ve_csv(self):
        self.cek("1000")
        self.assertIn("Kapanış bakiyesi: 999000.00", self.calistir("ekstre", "100001"))
        veri = json.loads(self.calistir("ekstre", "100001", "--json"))
        self.assertEqual((veri["hareket_sayisi"], veri["kapanis_bakiyesi"], veri["tutarli"]), (1, "999000.00", True))
        yol = str(Path(self.dizin.name) / "e.csv")
        self.assertIn("1 hareket", self.calistir("ekstre", "100001", "--csv", yol))
        ham = Path(yol).read_bytes()
        self.assertTrue(ham.startswith(b"\xef\xbb\xbf"))              # Excel için BOM
        self.assertIn("tarih,referans,islem,aciklama,borc,alacak,bakiye", ham.decode("utf-8-sig"))

    def test_ekstre_tarih_secenekleri_ve_hatalari(self):
        self.cek()
        self.assertIn("bu aralıkta hareket yok", self.calistir("ekstre", "100001", "--baslangic", "2020-01-01", "--bitis", "2020-01-31"))
        for arg in (("999999",), ("100001", "--baslangic", "bugun"), ("100001", "--baslangic", "2027-02-01", "--bitis", "2027-01-01")):
            with self.assertRaises(CommandError):
                self.calistir("ekstre", *arg)

    def test_ekstre_defter_tutarsizsa_hata_kodu(self):
        from .models import HesapHareketi
        from decimal import Decimal
        self.cek()
        HesapHareketi.objects.filter(hesap=self.ali).update(bakiye_sonrasi=Decimal("5.00"))
        with self.assertRaises(CommandError):
            self.calistir("ekstre", "100001")
