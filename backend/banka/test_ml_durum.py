"""ml_risk_durum komutu: mod/model/sayım özeti ve --katı çıkış kodu."""
import io
import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from . import ml_golge
from .models import Islem
from .test_ml_golge import kucuk_model
from .tests import Yardimci


class DurumKomutuTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.yol = str(Path(self.dizin.name) / "m.json")
        ml_golge._onbellek.clear()

    def calistir(self, *arg):
        cikti = io.StringIO()
        call_command("ml_risk_durum", *arg, stdout=cikti)
        return cikti.getvalue()

    def test_kapaliyken_hicbir_sey_hesaplanmadigini_soyler(self):
        cikti = self.calistir()
        self.assertIn("ML modu: kapali", cikti)
        self.assertIn("hiçbir şey hesaplanmıyor", cikti)
        self.assertNotIn("Model", cikti)

    def test_kapaliyken_kati_mod_hata_vermez(self):
        self.calistir("--katı")

    @override_settings(ML_RISK_MODU="golge")
    def test_model_yoksa_sebebi_yazar_kati_modda_hata_verir(self):
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            self.assertIn("Model KULLANILAMIYOR", self.calistir())
            with self.assertRaises(CommandError):
                self.calistir("--katı")

    @override_settings(ML_RISK_MODU="golge")
    def test_hazir_modelde_muhur_kaynak_ve_sayimlari_gosterir(self):
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "veritabani", "olay_sayisi": 42})
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            cikti = self.calistir("--katı")
        self.assertIn("Model hazır", cikti)
        self.assertIn("eğitim kaynağı veritabani (42 olay)", cikti)
        self.assertIn("0 tanesi ML ile skorlandı", cikti)
        self.assertIn("Henüz skorlanan işlem yok", cikti)

    @override_settings(ML_RISK_MODU="golge", ML_RISK_ISARET_PUANI=90)
    def test_skorlanan_islemler_siniflandirilir(self):
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        for ml, kural in ((95, 0), (10, 0), (95, 60)):
            i = Islem.objects.create(hesap=self.ali, tur="CEKME", tutar=10, durum=Islem.Durum.UYGULANDI,
                                     baslatan_uid="a0a0a001", terminal="ATM-01", ml_puan=ml, risk_skoru=kural)
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            cikti = self.calistir()
        self.assertIn("3 tanesi ML ile skorlandı", cikti)
        self.assertIn("ikisi de işaretledi 1, yalnız ML 1, yalnız kural 0, hiçbiri 1", cikti)

    @override_settings(ML_RISK_MODU="golge")
    def test_model_yasi_ve_egitimden_sonraki_islem_sayisi(self):
        from datetime import timedelta
        from django.utils import timezone
        from .models import LogKaydi
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            Islem.objects.create(hesap=self.ali, tur="CEKME", tutar=10, durum=Islem.Durum.UYGULANDI,
                                 baslatan_uid="a0a0a001", terminal="ATM-01", ml_puan=40, risk_skoru=0)
            taze = self.calistir()
            self.assertIn("Model 0 gün önce eğitildi; o günden beri 1 işlem skorlandı.", taze)
            self.assertNotIn("Eski", taze)
            LogKaydi.objects.filter(olay_turu=ml_golge.EGITIM_OLAYI).update(zaman=timezone.now() - timedelta(days=40))
            eski = self.calistir()                                    # işlem eğitim tarihinden sonra, sayılır
        self.assertIn("Model 40 gün önce eğitildi; o günden beri 1 işlem skorlandı.", eski)
        self.assertIn("Eski: yeniden eğitmeyi düşün", eski)

    def test_json_kapaliyken(self):
        veri = json.loads(self.calistir("--json"))
        self.assertEqual((veri["mod"], veri["durum"]), ("kapali", "kapali"))
        self.assertNotIn("sayim", veri)

    @override_settings(ML_RISK_MODU="golge", ML_RISK_ISARET_PUANI=90)
    def test_json_hazirken_sayimlar_var_islem_satiri_yok(self):
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "veritabani", "olay_sayisi": 7})
        Islem.objects.create(hesap=self.ali, tur="CEKME", tutar=10, durum=Islem.Durum.UYGULANDI, baslatan_uid="a0a0a001",
                             terminal="ATM-01", ml_puan=95, risk_skoru=0, ml_gerekce="gizli gerekçe metni")
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            ham = self.calistir("--json")
        veri = json.loads(ham)
        self.assertEqual((veri["durum"], veri["kaynak"], veri["egitim_olay"], veri["ml_esik"]), ("hazir", "veritabani", 7, 90))
        self.assertEqual(veri["sayim"]["yalniz_ml"], 1)
        self.assertNotIn("gizli gerekçe", ham)
        self.assertNotIn("yalniz_ml\": [", ham)

    @override_settings(ML_RISK_MODU="golge")
    def test_json_ile_kati_mod_model_yoksa_yine_hata_verir(self):
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            self.assertEqual(json.loads(self.calistir("--json"))["durum"], "model_yok")
            with self.assertRaises(CommandError):
                self.calistir("--json", "--katı")

    def islem_ve_iz(self, muhur=None):
        i = Islem.objects.create(hesap=self.ali, tur="CEKME", tutar=10, durum=Islem.Durum.UYGULANDI, baslatan_uid="a0a0a001",
                                 terminal="ATM-01", ml_puan=40, risk_skoru=0)
        if muhur:
            ml_golge.kayit_yaz(i, {"puan": 40, "skor": 0.5, "gerekce": [], "muhur": muhur}, {"skor": 0, "karar": "GEC"})

    @override_settings(ML_RISK_MODU="golge")
    def test_baska_modelle_skorlananlar_varsa_uyarir(self):
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            muhur = ml_golge.modeli_yukle(self.yol)[0].muhur()[:16]
            self.islem_ve_iz(muhur)
            self.islem_ve_iz("f" * 16)
            self.islem_ve_iz()
            cikti = self.calistir()
            veri = json.loads(self.calistir("--json"))
        self.assertIn("UYARI: 1 skor başka bir modelle üretildi", cikti)
        self.assertIn("1 tanesi yüklü modelle, 1 tanesinin zincir kaydı yok", cikti)
        self.assertEqual(veri["model_karisimi"], {"son_model": 1, "baska_model": 1, "izsiz": 1})

    @override_settings(ML_RISK_MODU="golge")
    def test_hepsi_yuklu_modelle_skorlandiysa_uyari_yok(self):
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            self.islem_ve_iz(ml_golge.modeli_yukle(self.yol)[0].muhur()[:16])
            cikti = self.calistir()
        self.assertNotIn("UYARI", cikti)
        self.assertNotIn("zincir kaydı yok", cikti)

    @override_settings(ML_RISK_MODU="golge")
    def test_yalniz_izsiz_skor_varsa_bilgi_satiri_yazar(self):
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            self.islem_ve_iz()
            cikti = self.calistir()
        self.assertIn("1 skorun zincir kaydı yok", cikti)
        self.assertNotIn("UYARI", cikti)

    @override_settings(ML_RISK_MODU="golge")
    def test_karisim_hata_secenegi_baska_modelle_skor_varsa_hata_verir(self):
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            muhur = ml_golge.modeli_yukle(self.yol)[0].muhur()[:16]
            self.islem_ve_iz(muhur)
            self.calistir("--karisim-hata")                           # karışım yok: hata yok
            self.islem_ve_iz("f" * 16)
            self.assertIn("UYARI", self.calistir())                   # seçenek yokken yalnız uyarı
            with self.assertRaises(CommandError) as hata:
                self.calistir("--karisim-hata")
            with self.assertRaises(CommandError):
                self.calistir("--json", "--karisim-hata")
        self.assertIn("1 skor başka bir modelle", str(hata.exception))

    @override_settings(ML_RISK_MODU="golge")
    def test_karisim_hata_secenegi_izsiz_skorlarda_ve_model_yokken_hata_vermez(self):
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            self.calistir("--karisim-hata")                           # model yok: karışım hesaplanmaz
            ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
            self.islem_ve_iz()                                        # zincir kaydı yok: kanıtlanmış karışım sayılmaz
            self.calistir("--karisim-hata")
            self.calistir("--json", "--karisim-hata")

    def test_karisim_hata_secenegi_kapaliyken_hata_vermez(self):
        self.calistir("--karisim-hata")
        self.calistir("--json", "--karisim-hata")
