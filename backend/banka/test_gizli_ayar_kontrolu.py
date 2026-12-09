"""Canlıya benzer çalışmada geliştirme anahtarları (banka.W005) ve geliştirme uçları (banka.W006) uyarılır; değerler asla yazılmaz."""
from django.conf import settings
from django.test import SimpleTestCase, override_settings

from banka.checks import GELISTIRME_ONEKI, GELISTIRME_UCLARI, GIZLI_AYARLAR, gizli_ayarlar

CANLI = dict(GELISTIRME_ORTAMI=False, API_SADECE_HTTPS=True, SIMULATOR_AKTIF=False, NAKIT_COZ_TEK_KISI=False, OPERASYON_SIM_AKTIF=False)
GUCLU = {ad: "x" * 40 for ad in GIZLI_AYARLAR}
SQLITE = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}


def idler():
    return [u.id for u in gizli_ayarlar(None)]


class GizliAyarKontrolTestleri(SimpleTestCase):
    def test_test_kosucusu_debug_kapatsa_da_gelistirme_ortami_sabit_kalir(self):
        self.assertTrue(settings.GELISTIRME_ORTAMI)                     # DJANGO_DEBUG girilmedi: varsayılan geliştirme
        self.assertEqual(idler(), [])                                   # ve test çalıştırırken yanlış alarm yok

    def test_gelistirme_varsayilanlari_hep_ayni_onekle_baslar(self):
        # Kontrol bu ön eke dayanır: yeni bir gizli ayar eklenip varsayılanı farklı yazılırsa burada yakalanır.
        for ad in GIZLI_AYARLAR:
            self.assertTrue(str(getattr(settings, ad)).startswith(GELISTIRME_ONEKI), ad)

    @override_settings(GELISTIRME_ORTAMI=True, API_SADECE_HTTPS=False)
    def test_gelistirme_ortaminda_hic_uyari_yok(self):
        self.assertEqual(idler(), [])

    @override_settings(**CANLI, **GUCLU, DATABASES=SQLITE)
    def test_canli_ve_guclu_anahtarlarla_uyari_yok(self):
        self.assertEqual(idler(), [])

    @override_settings(**{**CANLI, "GELISTIRME_ORTAMI": True}, DATABASES=SQLITE)
    def test_yalniz_https_acikken_de_canliya_benzer_sayilir(self):
        self.assertEqual(idler(), ["banka.W005"])

    @override_settings(**{**CANLI, "API_SADECE_HTTPS": False}, DATABASES=SQLITE)
    def test_yalniz_debug_kapaliyken_de_canliya_benzer_sayilir(self):
        self.assertEqual(idler(), ["banka.W005"])

    @override_settings(**CANLI, DATABASES=SQLITE)
    def test_uyari_ayar_adlarini_yazar_degerlerini_yazmaz(self):
        (u,) = [x for x in gizli_ayarlar(None) if x.id == "banka.W005"]
        self.assertIn("KOPRU_API_ANAHTARI", u.msg)
        self.assertIn("LOG_HMAC_ANAHTARI", u.msg)
        self.assertNotIn(settings.KOPRU_API_ANAHTARI, u.msg + (u.hint or ""))

    @override_settings(**CANLI, **{**GUCLU, "LOG_HMAC_ANAHTARI": "gelistirme-log-anahtari"}, DATABASES=SQLITE)
    def test_yalniz_varsayilanda_kalanlar_listelenir(self):
        (u,) = gizli_ayarlar(None)
        self.assertIn("LOG_HMAC_ANAHTARI", u.msg)
        self.assertNotIn("KOPRU_API_ANAHTARI", u.msg)

    @override_settings(**CANLI, **GUCLU, DATABASES={"default": {"ENGINE": "django.db.backends.postgresql", "PASSWORD": "kasa"}})
    def test_varsayilan_postgres_parolasi_uyarilir(self):
        (u,) = gizli_ayarlar(None)
        self.assertIn("POSTGRES_PASSWORD", u.msg)

    @override_settings(**CANLI, **GUCLU, DATABASES={"default": {"ENGINE": "django.db.backends.postgresql", "PASSWORD": "uzun-ozel-parola"}})
    def test_ozel_postgres_parolasi_uyarmaz(self):
        self.assertEqual(idler(), [])

    @override_settings(**{**CANLI, "NAKIT_COZ_TEK_KISI": True, "SIMULATOR_AKTIF": True}, **GUCLU, DATABASES=SQLITE)
    def test_debug_kapaliyken_acik_gelistirme_uclari_uyarilir(self):
        (u,) = gizli_ayarlar(None)
        self.assertEqual(u.id, "banka.W006")
        self.assertIn("NAKIT_COZ_TEK_KISI", u.msg)
        self.assertIn("SIMULATOR_AKTIF", u.msg)
        self.assertNotIn("OPERASYON_SIM_AKTIF", u.msg)

    @override_settings(GELISTIRME_ORTAMI=True, API_SADECE_HTTPS=False, **{ad: True for ad in GELISTIRME_UCLARI})
    def test_debug_aciksa_gelistirme_uclari_normaldir(self):
        self.assertEqual(idler(), [])


class AllowedHostsTestleri(SimpleTestCase):
    @override_settings(**CANLI, **GUCLU, DATABASES=SQLITE, ALLOWED_HOSTS=["*"])
    def test_canlida_joker_host_uyarilir(self):
        self.assertEqual(idler(), ["banka.W007"])

    @override_settings(**CANLI, **GUCLU, DATABASES=SQLITE, ALLOWED_HOSTS=["banka.example.com"])
    def test_canlida_gercek_alan_adi_uyarmaz(self):
        self.assertEqual(idler(), [])

    @override_settings(GELISTIRME_ORTAMI=True, API_SADECE_HTTPS=False, ALLOWED_HOSTS=["*"])
    def test_gelistirmede_joker_host_normaldir(self):
        self.assertEqual(idler(), [])


class EnvListeTestleri(SimpleTestCase):
    def liste(self, ham):
        from unittest import mock
        from kasa.settings import _env_liste
        with mock.patch.dict("os.environ", {"X_LISTE": ham}):
            return _env_liste("X_LISTE", "varsayilan")

    def test_bosluklar_ve_bos_ogeler_atilir(self):
        self.assertEqual(self.liste("a.com, b.com ,, c.com,"), ["a.com", "b.com", "c.com"])

    def test_tek_oge(self):
        self.assertEqual(self.liste("a.com"), ["a.com"])

    def test_girilmemisse_varsayilan_kullanilir(self):
        from unittest import mock
        from kasa.settings import _env_liste
        with mock.patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("X_LISTE", None)
            self.assertEqual(_env_liste("X_LISTE", "127.0.0.1,localhost"), ["127.0.0.1", "localhost"])
