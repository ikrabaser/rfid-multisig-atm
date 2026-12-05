"""ML ayar kontrolleri (banka/checks.py): yazım hatası ve eksik model uyarısı; ayarı değiştirmez."""
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from banka.checks import ml_ayarlari


def idler():
    return [u.id for u in ml_ayarlari(None)]


class MlAyarKontrolTestleri(SimpleTestCase):
    @override_settings(ML_RISK_MODU="kapali", ML_RISK_MODU_GIRILEN="")
    def test_varsayilan_ayarda_uyari_yok(self):
        self.assertEqual(idler(), [])

    @override_settings(ML_RISK_MODU="kapali", ML_RISK_MODU_GIRILEN="gölge")
    def test_yazim_hatasi_uyarilir(self):
        self.assertEqual(idler(), ["banka.W001"])
        self.assertIn("gölge", ml_ayarlari(None)[0].msg)

    @override_settings(ML_RISK_MODU="kapali", ML_RISK_MODU_GIRILEN="kapali")
    def test_gecerli_kapali_degeri_uyarmaz(self):
        self.assertEqual(idler(), [])

    def test_golge_modda_model_dosyasi_yoksa_uyarir_varsa_uyarmaz(self):
        with tempfile.TemporaryDirectory() as d:
            yol = Path(d) / "m.json"
            with override_settings(ML_RISK_MODU="golge", ML_RISK_MODU_GIRILEN="golge", ML_RISK_MODEL_YOLU=str(yol)):
                self.assertEqual(idler(), ["banka.W002"])
                yol.write_text("{}")
                self.assertEqual(idler(), [])

    @override_settings(ML_RISK_MODU="kapali", ML_RISK_MODU_GIRILEN="", ML_RISK_MODEL_YOLU="/yok/m.json")
    def test_kapaliyken_model_dosyasi_aranmaz(self):
        self.assertEqual(idler(), [])
