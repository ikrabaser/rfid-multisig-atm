"""Kökteki `kontrol.py` (tüm kontrolleri tek komutla çalıştıran betik): adım listesi, atlama kuralları, özet ve çıkış kodu."""
import contextlib
import importlib.util
import io
import os
import sys
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase

KOK = Path(settings.BASE_DIR).parent


def betigi_yukle():
    spec = importlib.util.spec_from_file_location("kontrol_betigi", KOK / "kontrol.py")
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


kontrol = betigi_yukle()
HEPSI_VAR = lambda ad: "/usr/bin/" + ad          # noqa: E731  (shutil.which yerine)
HICBIRI_YOK = lambda ad: None                    # noqa: E731


class AdimListesiTestleri(SimpleTestCase):
    def adimlar(self, **kw):
        kw.setdefault("bul", HEPSI_VAR)
        return {ad: (komut, atla) for ad, komut, _, atla in kontrol.adimlari_olustur(KOK, **kw)}

    def test_adimlar_sirayla_ve_eksiksiz(self):
        adlar = [a for a, *_ in kontrol.adimlari_olustur(KOK, bul=HEPSI_VAR)]
        self.assertEqual(adlar, ["Django sistem denetimi", "Migration farkı yok mu", "Django testleri", "Köprü testleri",
                                 "Firmware testleri (C++)", "WebAssembly çekirdek testleri"])

    def test_her_sey_varken_hicbir_adim_atlanmaz(self):
        self.assertTrue(all(atla is None for _, atla in self.adimlar().values()))

    def test_hizli_yalniz_django_test_paketini_atlar(self):
        atlananlar = [ad for ad, (_, atla) in self.adimlar(hizli=True).items() if atla]
        self.assertEqual(atlananlar, ["Django testleri"])

    def test_paralel_yalniz_birden_buyukse_eklenir(self):
        self.assertNotIn("--parallel", self.adimlar(paralel=1)["Django testleri"][0])
        komut = self.adimlar(paralel=3)["Django testleri"][0]
        self.assertEqual(komut[-2:], ["--parallel", "3"])

    def test_make_ya_da_gpp_yoksa_firmware_atlanir(self):
        self.assertIn("make", self.adimlar(bul=lambda ad: None if ad == "make" else "x")["Firmware testleri (C++)"][1])
        self.assertIn("g++", self.adimlar(bul=lambda ad: None if ad == "g++" else "x")["Firmware testleri (C++)"][1])

    def test_node_yoksa_wasm_atlanir_ve_digerleri_etkilenmez(self):
        adimlar = self.adimlar(bul=lambda ad: None if ad == "node" else "x")
        self.assertIn("node", adimlar["WebAssembly çekirdek testleri"][1])
        self.assertIsNone(adimlar["Firmware testleri (C++)"][1])

    def test_adim_komutlari_gercek_dosyalara_isaret_eder(self):
        for ad, komut, klasor, _ in kontrol.adimlari_olustur(KOK, bul=HEPSI_VAR):
            self.assertTrue(Path(klasor).is_dir(), ad)
        self.assertTrue((KOK / "backend" / "manage.py").exists())
        self.assertTrue((KOK / "backend" / "js_testleri" / "firmware_wasm.test.js").exists())
        self.assertTrue((KOK / "arduino" / "test" / "Makefile").exists())


class CalistirmaTestleri(SimpleTestCase):
    def calistir(self, *komutlar):
        adimlar = [(f"adim{i}", list(k), KOK, None) for i, k in enumerate(komutlar)]
        with contextlib.redirect_stdout(io.StringIO()):
            return kontrol.calistir(adimlar, dict(os.environ))

    def test_cikis_koduna_gore_gecti_ya_da_basarisiz(self):
        sonuc = self.calistir([sys.executable, "-c", "pass"], [sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertEqual([d for _, d, _ in sonuc], ["gecti", "BASARISIZ"])

    def test_calistirilamayan_komut_basarisiz_sayilir_betik_cokmez(self):
        self.assertEqual(self.calistir(["bu-komut-yok-kesinlikle-12345"])[0][1], "BASARISIZ")

    def test_hata_ortaminda_da_sonraki_adimlar_calisir(self):
        sonuc = self.calistir([sys.executable, "-c", "import sys; sys.exit(1)"], [sys.executable, "-c", "pass"])
        self.assertEqual([d for _, d, _ in sonuc], ["BASARISIZ", "gecti"])

    def test_atlanan_adim_calistirilmaz(self):
        with mock.patch.object(kontrol.subprocess, "run", side_effect=AssertionError("çalıştırılmamalı")), \
                contextlib.redirect_stdout(io.StringIO()):
            sonuc = kontrol.calistir([("x", ["yok"], KOK, "sebep")], {})
        self.assertEqual(sonuc[0][1], "atlandi")


class OzetVeCikisKoduTestleri(SimpleTestCase):
    def ozet(self, durumlar):
        with contextlib.redirect_stdout(io.StringIO()) as cikti:
            kod = kontrol.ozet_yaz([(f"a{i}", d, 1.0) for i, d in enumerate(durumlar)])
        return kod, cikti.getvalue()

    def test_hepsi_gecince_sifir(self):
        kod, cikti = self.ozet(["gecti", "gecti"])
        self.assertEqual(kod, 0)
        self.assertIn("HEPSİ GEÇTİ", cikti)

    def test_atlanan_adim_hata_sayilmaz(self):
        self.assertEqual(self.ozet(["gecti", "atlandi"])[0], 0)

    def test_bir_adim_basarisizsa_bir_ve_adi_yazilir(self):
        kod, cikti = self.ozet(["gecti", "BASARISIZ"])
        self.assertEqual(kod, 1)
        self.assertIn("1 ADIM BAŞARISIZ: a1", cikti)


class KomutSatiriTestleri(SimpleTestCase):
    def ana(self, *arg, adimlar_sonucu=None):
        yakalanan = {}

        def sahte(adimlar, ortam):
            yakalanan["adimlar"], yakalanan["ortam"] = adimlar, ortam
            return adimlar_sonucu or []
        with mock.patch.object(kontrol, "calistir", sahte), contextlib.redirect_stdout(io.StringIO()) as cikti:
            kod = kontrol.ana(list(arg))
        return kod, cikti.getvalue(), yakalanan

    def test_liste_hicbir_sey_calistirmaz(self):
        kod, cikti, yakalanan = self.ana("--liste")
        self.assertEqual((kod, yakalanan), (0, {}))
        self.assertIn("Django sistem denetimi", cikti)

    def test_varsayilan_sqlite_zorlar_ama_var_olan_ayari_ezmez(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DB_ENGINE", None)
            self.assertEqual(self.ana()[2]["ortam"]["DB_ENGINE"], "sqlite")
        with mock.patch.dict(os.environ, {"DB_ENGINE": "postgresql"}):
            self.assertEqual(self.ana()[2]["ortam"]["DB_ENGINE"], "postgresql")

    def test_postgres_secenegi_ayara_dokunmaz(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DB_ENGINE", None)
            self.assertNotIn("DB_ENGINE", self.ana("--postgres")[2]["ortam"])

    def test_gecersiz_paralel_degeri_reddedilir(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            kontrol.ana(["--paralel", "0"])
