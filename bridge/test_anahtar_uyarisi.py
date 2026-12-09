"""Köprü, geliştirme anahtarıyla uzak sunucuya bağlanırken uyarır (engellemez, anahtarı yazmaz)."""
import unittest

import serial_bridge
from serial_bridge import GELISTIRME_ANAHTARI, anahtar_uyarisi


class AnahtarUyarisiTestleri(unittest.TestCase):
    def test_yerel_adreste_gelistirme_anahtari_normaldir(self):
        for api in ("http://127.0.0.1:8000", "http://localhost:8000", "https://localhost:8443", "http://[::1]:8000"):
            self.assertIsNone(anahtar_uyarisi(api, GELISTIRME_ANAHTARI), api)

    def test_uzak_adreste_gelistirme_anahtari_uyarilir(self):
        u = anahtar_uyarisi("https://banka.example.com", GELISTIRME_ANAHTARI)
        self.assertIn("UYARI", u)
        self.assertIn("KOPRU_API_ANAHTARI", u)

    def test_uyari_anahtarin_kendisini_yazmaz(self):
        self.assertNotIn(GELISTIRME_ANAHTARI, anahtar_uyarisi("https://banka.example.com", GELISTIRME_ANAHTARI))

    def test_kendi_anahtari_olan_uzak_baglanti_uyarmaz(self):
        self.assertIsNone(anahtar_uyarisi("https://banka.example.com", "uzun-ozel-anahtar-9f3a"))

    def test_bos_anahtar_uyari_sayilmaz(self):
        self.assertIsNone(anahtar_uyarisi("https://banka.example.com", ""))

    def test_varsayilan_sabit_sunucu_ayariyla_ayni(self):
        # Köprü ve sunucu varsayılanı ayrışırsa yerel deneme sessizce 401 verir.
        import re
        from pathlib import Path
        kaynak = (Path(__file__).parent.parent / "backend" / "kasa" / "settings.py").read_text(encoding="utf-8")
        kodda = re.search(r'KOPRU_API_ANAHTARI",\s*"([^"]+)"', kaynak)
        self.assertIsNotNone(kodda)
        self.assertEqual(kodda.group(1), serial_bridge.GELISTIRME_ANAHTARI)


if __name__ == "__main__":
    unittest.main()
