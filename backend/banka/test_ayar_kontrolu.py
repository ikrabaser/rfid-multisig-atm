"""Sayısal ayarların sessizce yutulmaması (_env_int kaydı, banka.W003) ve risk eşik sırası (banka.W004)."""
from unittest import mock

from django.test import SimpleTestCase, override_settings

from banka.checks import ayar_degerleri
from decimal import Decimal

from kasa.settings import _env_bool, _env_int, _env_ondalik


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


class EnvBoolKaydiTestleri(SimpleTestCase):
    def oku(self, deger, varsayilan=False):
        kayit = {}
        with mock.patch.dict("os.environ", {} if deger is None else {"X_BOOL": deger}):
            if deger is None:
                import os
                os.environ.pop("X_BOOL", None)
            return _env_bool("X_BOOL", varsayilan, kayit=kayit), kayit

    def test_sifir_ve_bir_gecerli_ve_sessiz(self):
        self.assertEqual(self.oku("1"), (True, {}))
        self.assertEqual(self.oku("0", varsayilan=True), (False, {}))

    def test_girilmemisse_varsayilan_ve_sessiz(self):
        self.assertEqual(self.oku(None, varsayilan=True), (True, {}))
        self.assertEqual(self.oku(None, varsayilan=False), (False, {}))

    def test_true_gibi_degerler_eskisi_gibi_kapali_sayilir_ama_kaydedilir(self):
        for ham in ("true", "evet", "yes", "on", "", "2"):
            sonuc, kayit = self.oku(ham, varsayilan=True)
            self.assertFalse(sonuc, ham)                                  # davranış değişmedi: "1" dışı = kapalı
            self.assertEqual(kayit, {"X_BOOL": (ham, False)}, ham)

    @override_settings(GECERSIZ_AYARLAR={}, GECERSIZ_BOOL_AYARLAR={"DJANGO_HTTPS": ("true", False)})
    def test_uyari_ayar_adini_girileni_ve_nasil_duzeltilecegini_yazar(self):
        (u,) = ayar_degerleri(None)
        self.assertEqual(u.id, "banka.W003")
        self.assertIn('DJANGO_HTTPS="true"', u.msg)
        self.assertIn("KAPALI sayıldı", u.msg)
        self.assertIn("DJANGO_HTTPS=1", u.hint)

    @override_settings(GECERSIZ_AYARLAR={}, GECERSIZ_BOOL_AYARLAR={})
    def test_gecersiz_mantiksal_ayar_yoksa_uyari_yok(self):
        self.assertEqual([u.id for u in ayar_degerleri(None)], [])


class EnvOndalikTestleri(SimpleTestCase):
    def oku(self, deger):
        kayit = {}
        with mock.patch.dict("os.environ", {} if deger is None else {"X_PARA": deger}):
            if deger is None:
                import os
                os.environ.pop("X_PARA", None)
            return _env_ondalik("X_PARA", "5000", kayit=kayit), kayit

    def test_gecerli_deger_kullanilir(self):
        self.assertEqual(self.oku("7500.50"), (Decimal("7500.50"), {}))
        self.assertEqual(self.oku(" 100 "), (Decimal("100"), {}))
        self.assertEqual(self.oku("0"), (Decimal("0"), {}))

    def test_girilmemisse_varsayilan_ve_sessiz(self):
        self.assertEqual(self.oku(None), (Decimal("5000"), {}))

    def test_gecersiz_degerler_varsayilana_doner_ve_kaydedilir(self):
        for ham in ("abc", "", "1,5", "-1", "NaN", "Infinity", "-Infinity"):
            sonuc, kayit = self.oku(ham)
            self.assertEqual(sonuc, Decimal("5000"), ham)
            self.assertIn("X_PARA", kayit, ham)

    @override_settings(GECERSIZ_AYARLAR={"RISK_YENI_HESAP_TUTAR": ("abc", Decimal("5000"), (Decimal("0"), None))}, GECERSIZ_BOOL_AYARLAR={})
    def test_uyari_ondalik_ayar_icin_dogru_aciklamayi_yazar(self):
        (u,) = ayar_degerleri(None)
        self.assertIn('RISK_YENI_HESAP_TUTAR="abc"', u.msg)
        self.assertIn("0 ya da daha büyük bir sayı", u.msg)
        self.assertNotIn("tam sayı", u.msg)
