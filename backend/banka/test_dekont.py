"""Dekont: zincir kaydına bağlı mühür, maskeleme ve sahtecilik/değişiklik tespiti."""
import json
from copy import deepcopy

from django.test import TestCase, override_settings

from . import dekont, services
from .models import Islem, LogKaydi
from .tests import Yardimci


@override_settings(MESAI_DISI_KURALI=False)
class DekontTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()

    def cek(self, tutar="1000"):
        return Islem.objects.get(id=services.islem_baslat(self.giris(), "CEKME", tutar)["islem_id"])

    def test_cekme_dekontu_alanlari_ve_maskeleme(self):
        d = dekont.olustur(self.cek("1000"))
        self.assertEqual((d["referans"], d["tur"], d["tutar"]), (f"VX-{d['islem_id']:08d}", "CEKME", "1000.00"))
        self.assertEqual(d["hesap"], "10**01")
        self.assertIsNone(d["hedef_hesap"])
        self.assertEqual(sorted((h["hesap"], h["yon"]) for h in d["hareketler"]), [("10**01", "BORC"), ("90**00", "ALACAK")])
        self.assertNotIn("100001", json.dumps(d))
        self.assertEqual(d["zincir"]["olay"], "islem_uygulandi")

    def test_havale_dekontunda_hedef_hesap_maskeli(self):
        i = Islem.objects.get(id=services.islem_baslat(self.giris(), "HAVALE", "250", hedef_hesap_no="100002")["islem_id"])
        d = dekont.olustur(i)
        self.assertEqual((d["tur"], d["hedef_hesap"]), ("HAVALE", "10**02"))
        self.assertTrue(dekont.dogrula(d)["gecerli"])

    def test_yatirma_dekontu(self):
        i = Islem.objects.get(id=services.islem_baslat(self.giris(), "YATIRMA", "100.50")["islem_id"])
        d = dekont.olustur(i)
        self.assertEqual(d["tutar"], "100.50")
        self.assertTrue(dekont.dogrula(d)["gecerli"])

    def test_gecerli_dekont_dogrulanir_json_gidis_donusunden_sonra_da(self):
        d = dekont.olustur(self.cek())
        self.assertEqual(dekont.dogrula(d), {"gecerli": True, "sebepler": [], "uyarilar": []})
        self.assertTrue(dekont.dogrula(json.loads(json.dumps(d)))["gecerli"])

    def test_ters_kayit_dekontu_ters_kayit_olayina_baglanir(self):
        r = self.cek()
        services.teslim_bildir(r.id, "ALINMADI")
        ters = Islem.objects.get(ters_islem_id=r.id)
        d = dekont.olustur(ters)
        self.assertEqual((d["tur"], d["zincir"]["olay"], d["ters_edilen_islem_id"]), ("TERS_KAYIT", "ters_kayit", r.id))
        self.assertTrue(dekont.dogrula(d)["gecerli"])

    def test_tutari_degistirilmis_dekont_muhurden_yakalanir(self):
        d = dekont.olustur(self.cek("1000"))
        d["tutar"] = "10.00"
        s = dekont.dogrula(d)
        self.assertFalse(s["gecerli"])
        self.assertIn("Mühür uyuşmuyor", s["sebepler"][0])

    def test_baska_anahtarla_uretilmis_dekont_gecersiz(self):
        d = dekont.olustur(self.cek())
        with override_settings(LOG_HMAC_ANAHTARI="baska-bir-sistemin-anahtari"):
            self.assertFalse(dekont.dogrula(d)["gecerli"])

    def test_muhursuz_ya_da_bozuk_belge_reddedilir(self):
        d = dekont.olustur(self.cek())
        for bozuk in ({}, "metin", None, {**d, "surum": 99}, {k: v for k, v in d.items() if k != "muhur"}):
            self.assertFalse(dekont.dogrula(bozuk)["gecerli"])

    def test_zincir_kaydi_silinirse_ya_da_degisirse_yakalanir(self):
        d = dekont.olustur(self.cek())
        sahte = deepcopy(d)
        sahte["zincir"]["sira"] = 99999          # mühürü de yeniden hesaplayan saldırgan bile zincirde kayıt bulamaz
        sahte["muhur"] = dekont._muhur(sahte)
        self.assertIn("Zincir kaydı bulunamadı", dekont.dogrula(sahte)["sebepler"][0])
        sahte2 = deepcopy(d)
        sahte2["zincir"]["hash"] = "0" * 64
        sahte2["muhur"] = dekont._muhur(sahte2)
        self.assertIn("uyuşmuyor", dekont.dogrula(sahte2)["sebepler"][0])

    def test_zincir_kaydi_veritabaninda_degistirilirse_yakalanir(self):
        d = dekont.olustur(self.cek("1000"))
        LogKaydi.objects.filter(sira=d["zincir"]["sira"]).update(veri=LogKaydi.objects.get(sira=d["zincir"]["sira"]).veri.replace("1000.00", "10.00"))
        self.assertIn("Zincir kaydı bozuk", dekont.dogrula(d)["sebepler"][0])

    def test_veritabanindaki_islem_tutari_degistirilirse_yakalanir(self):
        i = self.cek("1000")
        d = dekont.olustur(i)
        Islem.objects.filter(pk=i.pk).update(tutar="5.00")
        self.assertTrue(any(x.startswith("Veritabanındaki işlem dekontla uyuşmuyor") for x in dekont.dogrula(d)["sebepler"]))

    def test_zincirsiz_dekont_gecerli_ama_uyarili(self):
        d = dekont.olustur(self.cek())
        d["zincir"] = None
        d["muhur"] = dekont._muhur(d)
        s = dekont.dogrula(d)
        self.assertTrue(s["gecerli"])
        self.assertTrue(s["uyarilar"])

    def test_uygulanmamis_ve_parasiz_islemler_icin_dekont_yok(self):
        i = self.cek()
        Islem.objects.filter(pk=i.pk).update(durum="BASARISIZ")
        with self.assertRaises(dekont.DekontHatasi):
            dekont.olustur(Islem.objects.get(pk=i.pk))
        kasa_acma = Islem.objects.create(hesap=self.ali, tur="KASA_ACMA", tutar=0, durum="UYGULANDI", baslatan_uid="a0a0a001")
        with self.assertRaises(dekont.DekontHatasi):
            dekont.olustur(kasa_acma)

    def test_dekont_uretmek_zincire_ve_veritabanina_yazmaz(self):
        i = self.cek()
        onceki = (LogKaydi.objects.count(), Islem.objects.count())
        d = dekont.olustur(i)
        dekont.dogrula(d)
        self.assertEqual((LogKaydi.objects.count(), Islem.objects.count()), onceki)

    def test_maske(self):
        self.assertEqual(dekont.maske("100001"), "10**01")
        self.assertEqual(dekont.maske("1234"), "1234")
