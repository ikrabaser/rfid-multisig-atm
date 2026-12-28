"""README ve proje özetindeki `manage.py` komutları gerçekten var mı, yazılı seçenekler komutta tanımlı mı? Dokümanın koddan kopmasını yakalar."""
import re
from pathlib import Path

from django.conf import settings
from django.core.management import get_commands, load_command_class
from django.test import SimpleTestCase

KOK = Path(settings.BASE_DIR).parent
DOSYALAR = [KOK / "README.md", KOK / "docs" / "proje-ozeti.md", KOK / "docs" / "donanim-hazirlik.md"]
KOMUT = re.compile(r"manage\.py\s+([a-z_]+)([^\n`]*)")
SECENEK = re.compile(r"(?<![\w-])(--[a-zA-Z][\w-]*)")


def komutlar_ve_secenekler():
    for yol in DOSYALAR:
        if not yol.exists():
            continue
        for no, satir in enumerate(yol.read_text(encoding="utf-8").splitlines(), 1):
            for ad, geri_kalan in KOMUT.findall(satir):
                geri_kalan = geri_kalan.split("#")[0]               # satır sonu açıklamasındaki -- işaretleri sayılmaz
                yield yol.name, no, ad, SECENEK.findall(geri_kalan)


class DokumanTutarliligiTestleri(SimpleTestCase):
    def test_dokumanlar_bulunur(self):
        self.assertTrue((KOK / "README.md").exists(), "README.md bulunamadı; test deponun kökünden çalışmalı")

    def test_dokumandaki_her_komut_vardir(self):
        mevcut = get_commands()
        yok = [f"{d}:{n} manage.py {ad}" for d, n, ad, _ in komutlar_ve_secenekler() if ad not in mevcut]
        self.assertEqual(yok, [], "Dokümanda geçen ama olmayan komutlar")

    def test_dokumandaki_her_secenek_komutta_tanimlidir(self):
        mevcut = get_commands()
        parser_onbellek = {}
        sorunlar = []
        for dosya, no, ad, secenekler in komutlar_ve_secenekler():
            if ad not in mevcut or not secenekler:
                continue
            if ad not in parser_onbellek:
                komut = load_command_class(mevcut[ad], ad)
                parser_onbellek[ad] = {s for a in komut.create_parser("manage.py", ad)._actions for s in a.option_strings}
            for s in secenekler:
                if s not in parser_onbellek[ad]:
                    sorunlar.append(f"{dosya}:{no} manage.py {ad} {s}")
        self.assertEqual(sorunlar, [], "Dokümanda geçen ama komutta tanımlı olmayan seçenekler")


def kodda_say(desen, *glob_listesi):
    """Verilen dosyalarda satır başı desenini sayar (testleri çalıştırmadan, yalnızca kaynaktan)."""
    toplam = 0
    for kalip in glob_listesi:
        for yol in sorted(KOK.glob(kalip)):
            toplam += len(re.findall(desen, yol.read_text(encoding="utf-8"), flags=re.MULTILINE))
    return toplam


def dokumanda_oku(dosya, desen):
    bulunan = re.findall(desen, (KOK / dosya).read_text(encoding="utf-8"))
    assert len(bulunan) == 1, f"{dosya}: {desen!r} tam bir kez geçmeli, {len(bulunan)} kez geçiyor"
    return int(bulunan[0])


class DokumandakiTestSayilariTestleri(SimpleTestCase):
    """Dokümanda yazan test sayıları koddaki test sayısıyla aynı mı? Test ekleyince sayıyı güncellemeyi unutmayı yakalar."""
    IPUCU = " (testi ekleyince/silince doküman sayısını da güncelle)"

    def test_python_test_sayisi(self):
        yazan = dokumanda_oku("docs/proje-ozeti.md", r"\*\*(\d+) Python testi\*\*")
        gercek = kodda_say(r"^    def test_", "backend/banka/test*.py")
        self.assertEqual(yazan, gercek, "docs/proje-ozeti.md: Python test sayısı" + self.IPUCU)

    def test_kopru_test_sayisi(self):
        yazan = dokumanda_oku("README.md", r"(\d+) köprü testi")
        gercek = kodda_say(r"^    def test_", "bridge/test_*.py")
        self.assertEqual(yazan, gercek, "README.md: köprü test sayısı" + self.IPUCU)

    def test_firmware_test_sayisi(self):
        yazan = dokumanda_oku("docs/proje-ozeti.md", r"(\d+) testle PC'de")
        gercek = kodda_say(r"^TEST\(", "arduino/test/test_*.cpp")
        self.assertEqual(yazan, gercek, "docs/proje-ozeti.md: firmware test sayısı" + self.IPUCU)

    def test_wasm_test_sayisi(self):
        yazan = dokumanda_oku("README.md", r"wasm çekirdeği, (\d+) test")
        gercek = kodda_say(r"^test\(", "backend/js_testleri/firmware_wasm.test.js")
        self.assertEqual(yazan, gercek, "README.md: wasm test sayısı" + self.IPUCU)
