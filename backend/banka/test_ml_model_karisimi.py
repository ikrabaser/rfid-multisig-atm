"""Panel verisi: penceredeki ML skorlarının kaçı yüklü modelle, kaçı başka modelle skorlandı (zincir kaydından)."""
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings

from . import dashboard_data, ml_golge
from .models import Islem, LogKaydi
from .test_ml_golge import kucuk_model
from .tests import Yardimci


@override_settings(ML_RISK_MODU="golge")
class ModelKarisimiTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.yol = str(Path(self.dizin.name) / "m.json")
        ml_golge._onbellek.clear()
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        self.muhur = ml_golge.modeli_yukle(self.yol)[0].muhur()[:16]

    def islem(self, muhur=None):
        i = Islem.objects.create(hesap=self.ali, tur="CEKME", tutar=10, durum=Islem.Durum.UYGULANDI,
                                 baslatan_uid="a0a0a001", terminal="ATM-01", ml_puan=40, risk_skoru=0)
        if muhur:
            ml_golge.kayit_yaz(i, {"puan": 40, "skor": 0.5, "gerekce": [], "muhur": muhur}, {"skor": 0, "karar": "GEC"})
        return i

    def veri(self):
        with override_settings(ML_RISK_MODEL_YOLU=self.yol):
            return dashboard_data.ml_karsilastirma()

    def test_son_baska_ve_izsiz_ayri_sayilir(self):
        self.islem(self.muhur)
        self.islem(self.muhur)
        self.islem("f" * 16)
        self.islem()
        self.assertEqual(self.veri()["model_karisimi"], {"son_model": 2, "baska_model": 1, "izsiz": 1})

    def test_skorlanan_islem_yokken_hepsi_sifir(self):
        self.assertEqual(self.veri()["model_karisimi"], {"son_model": 0, "baska_model": 0, "izsiz": 0})

    def test_skorsuz_islemler_dagilima_girmez(self):
        Islem.objects.create(hesap=self.ali, tur="CEKME", tutar=10, durum=Islem.Durum.UYGULANDI,
                             baslatan_uid="a0a0a001", terminal="ATM-01")
        self.assertEqual(sum(self.veri()["model_karisimi"].values()), 0)

    def test_hesaplama_zincire_yazmaz(self):
        self.islem(self.muhur)
        onceki = LogKaydi.objects.count()
        self.veri()
        self.assertEqual(LogKaydi.objects.count(), onceki)

    def test_model_yokken_alan_yoktur(self):
        with override_settings(ML_RISK_MODEL_YOLU=str(Path(self.dizin.name) / "yok.json")):
            self.assertNotIn("model_karisimi", dashboard_data.ml_karsilastirma())
