"""`backend/.env.example` ile `kasa/settings.py` aynı ortam değişkenlerini anlatıyor mu? Ayar ekleyip örnek dosyayı unutmayı yakalar."""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ORNEK = Path(settings.BASE_DIR) / ".env.example"
AYARLAR = Path(settings.BASE_DIR) / "kasa" / "settings.py"
# settings.py'de ortamdan okunan adlar: _env_int("AD", ...), os.environ.get("AD" ...) (satır sonuyla bölünmüş olsa da), os.getenv("AD")
OKUMA = re.compile(r'(?:_env_[a-z]+|environ\.get|getenv|environ\[)\(?\s*"([A-Z][A-Z0-9_]+)"')
# .env.example'da `# AD=...` ya da `AD=...` satırları
TANIM = re.compile(r"^#?\s*([A-Z][A-Z0-9_]+)\s*=", re.MULTILINE)
# Ayar dosyasının okumadığı ama örnekte anlatılmasında sakınca olmayan adlar (başka bileşenler okur); şimdilik yok
BASKA_YERDE_OKUNAN = set()


def ayarlarda_okunanlar():
    return set(OKUMA.findall(AYARLAR.read_text(encoding="utf-8")))


def ornekte_anlatilanlar():
    return set(TANIM.findall(ORNEK.read_text(encoding="utf-8")))


class EnvOrnegiTutarliligiTestleri(SimpleTestCase):
    def test_dosyalar_bulunur_ve_bos_degil(self):
        self.assertTrue(ORNEK.exists(), ".env.example bulunamadı")
        self.assertGreater(len(ayarlarda_okunanlar()), 20, "settings.py'den ortam değişkenleri okunamadı: desen bozulmuş olabilir")

    def test_ayarlarda_okunan_her_degisken_ornekte_anlatilir(self):
        eksik = sorted(ayarlarda_okunanlar() - ornekte_anlatilanlar())
        self.assertEqual(eksik, [], "settings.py'nin okuduğu ama backend/.env.example'da olmayan ortam değişkenleri")

    def test_ornekteki_her_degisken_ayarlarda_okunur(self):
        fazla = sorted(ornekte_anlatilanlar() - ayarlarda_okunanlar() - BASKA_YERDE_OKUNAN)
        self.assertEqual(fazla, [], ".env.example'da anlatılan ama settings.py'nin okumadığı (artık yok ya da adı değişmiş) değişkenler")

    def test_ornekte_ayni_degisken_iki_kez_tanimlanmaz(self):
        adlar = TANIM.findall(ORNEK.read_text(encoding="utf-8"))
        tekrar = sorted({a for a in adlar if adlar.count(a) > 1})
        self.assertEqual(tekrar, [], "Aynı değişken .env.example'da birden çok kez geçiyor")

    def test_ornekte_gercek_gizli_deger_yoktur(self):
        for satir in ORNEK.read_text(encoding="utf-8").splitlines():
            ad = re.match(r"^#?\s*([A-Z0-9_]*(?:ANAHTAR|SECRET_KEY)[A-Z0-9_]*)\s*=\s*(\S*)", satir)
            if ad:
                self.assertEqual(ad.group(2).split("#")[0], "", f"{ad.group(1)} için örnek dosyada değer yazılmamalı (anahtarlar boş bırakılır)")

    def test_desen_gercek_bir_okuma_biciminde_calisir(self):
        ornek = 'X = os.environ.get(\n    "PROCRASTINATE_BAGLANTI", "memory")\nY = _env_int("GIRIS_KILIT_SN", 600, 60, 86400)'
        self.assertEqual(set(OKUMA.findall(ornek)), {"PROCRASTINATE_BAGLANTI", "GIRIS_KILIT_SN"})
