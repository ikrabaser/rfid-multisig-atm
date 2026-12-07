"""docker-compose.yml'deki geliştirme varsayılanları kodla aynı mı? (Dosyada "settings.py ile aynıdır" yazıyor; ayrışırsa bağlantı sessizce kopar.)"""
import os
import re
from pathlib import Path
from unittest import SkipTest

from django.conf import settings
from django.test import SimpleTestCase

COMPOSE = Path(settings.BASE_DIR).parent / "docker-compose.yml"


def _env_ayarlandi(*adlar):
    return any(os.environ.get(a) for a in adlar)


class ComposeTutarliligiTestleri(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not COMPOSE.exists():
            raise SkipTest("docker-compose.yml bulunamadı")
        cls.metin = COMPOSE.read_text(encoding="utf-8")

    def sabit(self, ad):
        m = re.search(rf"^\s*{ad}:\s*(\S+)\s*$", self.metin, re.M)
        self.assertIsNotNone(m, f"compose'da {ad} yok")
        return m.group(1).strip("\"'")

    def varsayilan(self, ad):
        m = re.search(rf"{ad}:\s*\$\{{\w+:-([^}}]+)\}}", self.metin)
        self.assertIsNotNone(m, f"compose'da {ad} için ${{DEGISKEN:-varsayilan}} yok")
        return m.group(1)

    def test_postgres_varsayilanlari_ayarlarla_ayni(self):
        if _env_ayarlandi("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "DB_ENGINE") and os.environ.get("DB_ENGINE", "").lower() != "sqlite":
            self.skipTest("POSTGRES_* ortamdan verilmiş; varsayılanlar karşılaştırılamaz")
        kaynak = (Path(settings.BASE_DIR) / "kasa" / "settings.py").read_text(encoding="utf-8")
        for degisken, ad in (("POSTGRES_DB", "POSTGRES_DB"), ("POSTGRES_USER", "POSTGRES_USER"), ("POSTGRES_PASSWORD", "POSTGRES_PASSWORD")):
            kodda = re.search(rf'os\.environ\.get\("{degisken}",\s*"([^"]*)"\)', kaynak)
            self.assertIsNotNone(kodda, degisken)
            self.assertEqual(self.sabit(ad), kodda.group(1), f"{degisken}: compose ile settings.py varsayılanı farklı")

    def test_centrifugo_anahtarlari_ayarlarla_ayni(self):
        if _env_ayarlandi("CENTRIFUGO_HMAC_ANAHTARI", "CENTRIFUGO_API_ANAHTARI"):
            self.skipTest("CENTRIFUGO anahtarları ortamdan verilmiş")
        self.assertEqual(self.varsayilan("CENTRIFUGO_CLIENT_TOKEN_HMAC_SECRET_KEY"), settings.CENTRIFUGO_HMAC_ANAHTARI)
        self.assertEqual(self.varsayilan("CENTRIFUGO_HTTP_API_KEY"), settings.CENTRIFUGO_API_ANAHTARI)

    def test_postgres_ve_centrifugo_yalniz_yerel_arayuze_acilir(self):
        portlar = re.findall(r'^\s*-\s*"(\d[\d.]*:\d+(?::\d+)?)"\s*$', self.metin, re.M)
        self.assertGreaterEqual(len(portlar), 2, "compose'da port eşlemesi bulunamadı (regex güncel mi?)")
        for port in portlar:
            self.assertTrue(port.startswith("127.0.0.1:"), f"port dışarı açık: {port}")
