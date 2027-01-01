"""Hesap ekstresi: açılış/kapanış bakiyesi, aralık sınırları, tutarlılık denetimi ve CSV güvenliği."""
import datetime
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from . import ekstre, services
from .models import HesapHareketi, Islem
from .tests import Yardimci

BUGUN = lambda: timezone.localdate()  # noqa: E731


@override_settings(MESAI_DISI_KURALI=False)
class EkstreTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()

    def islem(self, tur, tutar, **ek):
        return services.islem_baslat(self.giris(), tur, tutar, **ek)["islem_id"]

    def ekstre(self, hesap=None, gun_once=0, gun_sonra=0):
        bugun = BUGUN()
        return ekstre.olustur(hesap or self.ali, bugun - datetime.timedelta(days=gun_once), bugun + datetime.timedelta(days=gun_sonra))

    def test_hareketsiz_aralikta_acilis_kapanisa_esit_ve_tutarli(self):
        e = self.ekstre()
        self.assertEqual((e["hareket_sayisi"], e["acilis_bakiyesi"], e["kapanis_bakiyesi"]), (0, "1000000.00", "1000000.00"))
        self.assertTrue(e["tutarli"])

    def test_cekme_yatirma_havale_satirlari_ve_bakiye(self):
        self.islem("CEKME", "1000")
        self.islem("YATIRMA", "250.50")
        self.islem("HAVALE", "100", hedef_hesap_no="100002")
        e = self.ekstre()
        self.assertEqual([s["islem"] for s in e["satirlar"]], ["CEKME", "YATIRMA", "HAVALE"])
        self.assertEqual((e["acilis_bakiyesi"], e["kapanis_bakiyesi"]), ("1000000.00", "999150.50"))
        self.assertEqual((e["toplam_borc"], e["toplam_alacak"]), ("1100.00", "250.50"))
        self.assertEqual(e["satirlar"][-1]["bakiye"], "999150.50")
        self.assertTrue(e["tutarli"])
        self.assertEqual(e["hesap"], "10**01")

    def test_gelen_havale_alici_ekstresinde_alacak_olarak_gorunur(self):
        self.islem("HAVALE", "400", hedef_hesap_no="100002")
        e = self.ekstre(self.zeynep)
        self.assertEqual((e["satirlar"][0]["alacak"], e["satirlar"][0]["borc"]), ("400.00", "0.00"))
        self.assertIn("Gelen havale", e["satirlar"][0]["aciklama"])
        self.assertIn("Giden havale", self.ekstre()["satirlar"][0]["aciklama"])

    def test_ters_kayit_aciklamasi_ve_bakiye_geri_gelir(self):
        i = self.islem("CEKME", "1000")
        services.teslim_bildir(i, "ALINMADI")
        e = self.ekstre()
        self.assertEqual(e["kapanis_bakiyesi"], "1000000.00")
        self.assertIn(f"Ters kayıt: işlem #{i}", e["satirlar"][-1]["aciklama"])
        self.assertTrue(e["tutarli"])

    def test_aralik_disindaki_hareketler_acilis_bakiyesine_yansir(self):
        self.islem("CEKME", "1000")
        dun = BUGUN() - datetime.timedelta(days=1)
        HesapHareketi.objects.update(zaman=timezone.now() - datetime.timedelta(days=5))   # tüm hareketler 5 gün önce
        e = ekstre.olustur(self.ali, BUGUN(), BUGUN())
        self.assertEqual((e["hareket_sayisi"], e["acilis_bakiyesi"], e["kapanis_bakiyesi"]), (0, "999000.00", "999000.00"))
        eski = ekstre.olustur(self.ali, dun - datetime.timedelta(days=6), dun - datetime.timedelta(days=4))
        self.assertEqual((eski["hareket_sayisi"], eski["acilis_bakiyesi"]), (1, "1000000.00"))   # yalnız Ali'nin defter satırı
    def test_defter_tutarsizsa_tutarli_yanlis_olur(self):
        self.islem("CEKME", "1000")
        h = HesapHareketi.objects.filter(hesap=self.ali).first()
        HesapHareketi.objects.filter(pk=h.pk).update(bakiye_sonrasi=Decimal("5.00"))   # veritabanından kurcalanmış
        self.assertFalse(self.ekstre()["tutarli"])
        self.assertIn("UYARI: defter tutarsız", ekstre.metin_yaz(self.ekstre()))

    def test_kasa_hesabi_da_ekstre_alir(self):
        self.islem("CEKME", "1000")
        e = self.ekstre(self.kasa)
        self.assertEqual((e["hesap_turu"], e["kapanis_bakiyesi"], e["toplam_alacak"]), ("KASA", "9999000.00", "1000.00"))
        self.assertTrue(e["tutarli"])

    def test_gecersiz_araliklar_reddedilir(self):
        bugun = BUGUN()
        with self.assertRaises(ekstre.EkstreHatasi):
            ekstre.olustur(self.ali, bugun, bugun - datetime.timedelta(days=1))
        with self.assertRaises(ekstre.EkstreHatasi):
            ekstre.olustur(self.ali, bugun - datetime.timedelta(days=400), bugun)
        ekstre.olustur(self.ali, bugun - datetime.timedelta(days=365), bugun)        # tam 366 gün sınırda kabul

    def test_hesap_bulma(self):
        self.assertEqual(ekstre.hesap_bul("100001").pk, self.ali.pk)
        with self.assertRaises(ekstre.EkstreHatasi):
            ekstre.hesap_bul("999999")

    def test_csv_basligi_ve_satirlari(self):
        self.islem("CEKME", "1000")
        satirlar = ekstre.csv_yaz(self.ekstre()).splitlines()
        self.assertEqual(satirlar[0], "tarih,referans,islem,aciklama,borc,alacak,bakiye")
        self.assertEqual(len(satirlar), 2)
        self.assertTrue(satirlar[1].endswith(",1000.00,0.00,999000.00"))

    def test_csv_formul_enjeksiyonu_engellenir(self):
        e = {"satirlar": [{"tarih": "t", "referans": "r", "islem": "CEKME", "aciklama": "=HYPERLINK(\"x\")", "borc": "1.00",
                           "alacak": "0.00", "bakiye": "1.00"}]}
        self.assertIn("'=HYPERLINK", ekstre.csv_yaz(e))

    def test_ekstre_hicbir_sey_yazmaz(self):
        self.islem("CEKME", "1000")
        onceki = (HesapHareketi.objects.count(), Islem.objects.count())
        self.ekstre()
        self.assertEqual((HesapHareketi.objects.count(), Islem.objects.count()), onceki)
