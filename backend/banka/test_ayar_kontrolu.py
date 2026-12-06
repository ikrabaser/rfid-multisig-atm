"""Sayısal ayarların sessizce yutulmaması (_env_int kaydı, banka.W003) ve risk eşik sırası (banka.W004)."""
from unittest import mock

from django.test import SimpleTestCase, override_settings

from banka.checks import ayar_degerleri
from kasa.settings import _env_int


class EnvIntKaydiTestleri(SimpleTestCase):
    def oku(self, deger, **kw):
        kayit = {}
        env = {} if deger is None else {"X_AYAR": deger}
        with mock.patch.dict("os.environ", env, clear=False):
            if deger is None:
                import os
                os.environ.pop("X_AYAR", None)
            sonuc = _env_int("X_AYAR", 5, 3, 50, kayit=kayit)
        return sonuc, kayit

    def test_gecerli_deger_kullanilir_kayit_bos(self):
        self.assertEqual(self.oku("10"), (10, {}))

    def test_girilmemis_ayar_sessizdir(self):
        self.assertEqual(self.oku(None), (5, {}))

    def test_sayi_olmayan_deger_varsayilana_doner_ve_kaydedilir(self):
        sonuc, kayit = self.oku("abc")
        self.assertEqual(sonuc, 5)
        self.assertEqual(kayit, {"X_AYAR": ("abc", 5, (3, 50))})

    def test_aralik_disi_deger_varsayilana_doner_ve_kaydedilir(self):
        for ham in ("2", "51", "-1"):
            sonuc, kayit = self.oku(ham)
            self.assertEqual(sonuc, 5, ham)
            self.assertIn("X_AYAR", kayit)

    def test_sinir_degerleri_gecerlidir(self):
        self.assertEqual(self.oku("3"), (3, {}))
        self.assertEqual(self.oku("50"), (50, {}))


class AyarKontrolTestleri(SimpleTestCase):
    @override_settings(GECERSIZ_AYARLAR={})
    def test_varsayilan_ayarlarda_uyari_yok(self):
        self.assertEqual([u.id for u in ayar_degerleri(None)], [])

    @override_settings(GECERSIZ_AYARLAR={"GIRIS_MAKS_HATA": ("2", 5, (3, 50))})
    def test_reddedilen_ayar_adi_degeri_ve_kullanilani_yazar(self):
        (u,) = ayar_degerleri(None)
        self.assertEqual(u.id, "banka.W003")
        self.assertIn('GIRIS_MAKS_HATA="2"', u.msg)
        self.assertIn("varsayılan 5", u.msg)
        self.assertIn("3–50", u.msg)

    @override_settings(GECERSIZ_AYARLAR={}, RISK_EK_ONAY_ESIGI=90, RISK_RED_ESIGI=80, RISK_BLOKE_ESIGI=120)
    def test_sirasiz_risk_esikleri_uyarilir(self):
        self.assertEqual([u.id for u in ayar_degerleri(None)], ["banka.W004"])

    @override_settings(GECERSIZ_AYARLAR={}, RISK_EK_ONAY_ESIGI=40, RISK_RED_ESIGI=40, RISK_BLOKE_ESIGI=120)
    def test_esit_esikler_de_sirasiz_sayilir(self):
        self.assertEqual([u.id for u in ayar_degerleri(None)], ["banka.W004"])
