"""README ve belgelerde `kod biçiminde` geçen dosya adları gerçekten var mı? Taşınan/silinen dosyaya kalan eski gönderme yakalanır."""
import fnmatch
import os
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

KOK = Path(settings.BASE_DIR).parent
DOSYALAR = [KOK / "README.md", KOK / "docs" / "proje-ozeti.md", KOK / "docs" / "donanim-hazirlik.md"]
UZANTILAR = "py|md|ino|cpp|h|html|js|css|yml|yaml|txt|json|svg|png|ps1|sh|example|jsonl"
GONDERME = re.compile(r"`([A-Za-z0-9_./\-]+\.(?:%s))`" % UZANTILAR)
ATLANAN_KLASORLER = {".git", "__pycache__", "node_modules", ".venv", "venv", "kapsam_cikti"}
# Depoda bulunmaması DOĞAL olan genel adlar (neden): başka bir yerde üretilir ya da dış bir kütüphaneye aittir.
GENEL_ADLAR = {
    "model.json": "ML model dosyasına genel gönderme (gerçek adı ml_risk_model.json, ml_risk_egit üretir)",
    "Arduino.h": "Arduino çekirdek kütüphanesinin başlığı (dışarıdan gelir)",
}


def depodaki_dosyalar():
    sonuc = []
    for klasor, alt, dosyalar in os.walk(KOK):
        alt[:] = [a for a in alt if a not in ATLANAN_KLASORLER]
        sonuc += [(Path(klasor) / d).relative_to(KOK).as_posix() for d in dosyalar]
    return sonuc


def gitignore_desenleri():
    yol = KOK / ".gitignore"
    satirlar = yol.read_text(encoding="utf-8").splitlines() if yol.exists() else []
    return [s.strip() for s in satirlar if s.strip() and not s.strip().startswith("#")]


def gitignore_ile_eslesir(gonderme, desenler):
    """Üretilen (git'e girmeyen) çalışma dosyaları: `backend/sms_kutusu.jsonl`, `bridge/cevrimdisi_kuyruk.jsonl` gibi."""
    ad = gonderme.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(gonderme, d.lstrip("/")) or ("/" not in d and fnmatch.fnmatch(ad, d)) for d in desenler)


def gondermeler():
    for yol in DOSYALAR:
        if not yol.exists():
            continue
        for no, satir in enumerate(yol.read_text(encoding="utf-8").splitlines(), 1):
            for g in GONDERME.findall(satir):
                yield yol.name, no, g


BAGLANTI = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")


def goreli_baglantilar():
    """[metin](yol) ve ![metin](yol) biçimindeki depo içi göndermeler (http/mailto/# bağlantıları hariç), belgenin kendi klasörüne göre."""
    for yol in DOSYALAR:
        if not yol.exists():
            continue
        for no, satir in enumerate(yol.read_text(encoding="utf-8").splitlines(), 1):
            for hedef in BAGLANTI.findall(satir):
                if re.match(r"^(?:[a-z][a-z0-9+.-]*:|#)", hedef):
                    continue
                yield yol, no, hedef.split("#")[0]


class DokumandakiDosyaYollariTestleri(SimpleTestCase):
    def test_gondermeler_bulunur(self):
        self.assertGreater(len(list(gondermeler())), 50, "Dokümanlardan dosya göndermesi okunamadı: desen bozulmuş olabilir")

    def test_dokumandaki_her_dosya_gondermesi_depoda_vardir(self):
        dosyalar = depodaki_dosyalar()
        desenler = gitignore_desenleri()
        yok = [f"{d}:{n} `{g}`" for d, n, g in gondermeler()
               if g not in GENEL_ADLAR
               and not any(f == g or f.endswith("/" + g) for f in dosyalar)
               and not gitignore_ile_eslesir(g, desenler)]
        self.assertEqual(yok, [], "Dokümanda geçen ama depoda olmayan (taşınmış/silinmiş olabilir) dosyalar")

    def test_genel_ad_listesinde_kullanilmayan_giris_kalmaz(self):
        kullanilan = {g for _, _, g in gondermeler()}
        self.assertEqual(sorted(set(GENEL_ADLAR) - kullanilan), [], "Dokümanda artık geçmeyen genel ad listeden silinmeli")

    def test_gitignore_eslesmesi_yalniz_gercek_desenlerle_calisir(self):
        desenler = ["*.log", "backend/sms_kutusu.jsonl", "arduino/test/kapsam_cikti/"]
        self.assertTrue(gitignore_ile_eslesir("backend/sms_kutusu.jsonl", desenler))
        self.assertTrue(gitignore_ile_eslesir("sunucu.log", desenler))
        self.assertFalse(gitignore_ile_eslesir("backend/baska.jsonl", desenler))
        self.assertFalse(gitignore_ile_eslesir("banka/ml_golge.py", desenler))


    def test_markdown_baglanti_ve_gorselleri_gercek_dosyaya_gider(self):
        baglantilar = list(goreli_baglantilar())
        self.assertGreater(len(baglantilar), 10, "Markdown bağlantıları okunamadı: desen bozulmuş olabilir")
        yok = [f"{yol.name}:{no} ({hedef})" for yol, no, hedef in baglantilar if hedef and not (yol.parent / hedef).exists()]
        self.assertEqual(yok, [], "Dokümandaki bağlantı/görsel yolları depoda yok (taşınmış ya da silinmiş olabilir)")

    def test_baglanti_deseni_dis_ve_ic_baglantilari_ayirir(self):
        ornek = "[a](docs/x.png) ![b](docs/y.png) [c](https://ornek.com) [d](#baslik) [e](mailto:a@b.c) [f](docs/z.md#bolum)"
        bulunan = [h for h in BAGLANTI.findall(ornek) if not re.match(r"^(?:[a-z][a-z0-9+.-]*:|#)", h)]
        self.assertEqual(bulunan, ["docs/x.png", "docs/y.png", "docs/z.md#bolum"])
