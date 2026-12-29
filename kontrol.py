"""Tüm otomatik kontrolleri tek komutla çalıştırır ve özet verir. Donanım gerekmez.

  python kontrol.py                hepsi: sistem denetimi, migration farkı, Django testleri, köprü testleri (+ varsa firmware ve wasm)
  python kontrol.py --hizli        Django test paketini atlar (denetim, migration farkı, köprü ve varsa firmware/wasm)
  python kontrol.py --liste        hiçbir şey çalıştırmadan adımları yazar
  python kontrol.py --postgres     DB_ENGINE'i değiştirmez (varsayılan: sqlite, eşzamanlılık testleri atlanır)
  python kontrol.py --paralel 2    Django testlerini 2 süreçte çalıştırır

Çıkış kodu: tüm adımlar geçtiyse 0, biri başarısızsa 1. g++/make ya da node kurulu değilse ilgili adım "atlandı" olarak yazılır, hata sayılmaz.
Salt okunurdur: veritabanına dokunmaz (testler kendi geçici veritabanını kullanır), dosya değiştirmez.
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

KOK = Path(__file__).resolve().parent


def adimlari_olustur(kok=KOK, hizli=False, paralel=1, python=None, bul=shutil.which):
    """[(ad, komut listesi, çalışma klasörü, atlama sebebi ya da None)]. Saf fonksiyon: hiçbir şey çalıştırmaz."""
    python = python or sys.executable
    backend = kok / "backend"
    test_komutu = [python, "manage.py", "test", "banka"] + (["--parallel", str(paralel)] if paralel > 1 else [])
    return [
        ("Django sistem denetimi", [python, "manage.py", "check"], backend, None),
        ("Migration farkı yok mu", [python, "manage.py", "makemigrations", "--check", "--dry-run"], backend, None),
        ("Django testleri", test_komutu, backend, "--hizli ile atlandı" if hizli else None),
        ("Köprü testleri", [python, "-m", "unittest", "discover", "-s", "bridge", "-p", "test_*.py"], kok, None),
        ("Firmware testleri (C++)", ["make", "-C", str(kok / "arduino" / "test")], kok,
         None if bul("make") and bul("g++") else "make ya da g++ kurulu değil"),
        ("WebAssembly çekirdek testleri", ["node", str(kok / "backend" / "js_testleri" / "firmware_wasm.test.js")], kok,
         None if bul("node") else "node kurulu değil"),
    ]


def calistir(adimlar, ortam):
    sonuclar = []
    for ad, komut, klasor, atla in adimlar:
        if atla:
            print(f"-- {ad}: atlandı ({atla})")
            sonuclar.append((ad, "atlandi", 0.0))
            continue
        print(f"\n== {ad}\n   {' '.join(komut)}", flush=True)
        basla = time.monotonic()
        try:
            kod = subprocess.run(komut, cwd=klasor, env=ortam).returncode
        except OSError as hata:
            print(f"   çalıştırılamadı: {hata}")
            kod = 127
        sonuclar.append((ad, "gecti" if kod == 0 else "BASARISIZ", time.monotonic() - basla))
    return sonuclar


def ozet_yaz(sonuclar):
    print("\n" + "=" * 50)
    for ad, durum, sure in sonuclar:
        print(f"  {durum:<10} {ad}" + (f"  ({sure:.1f} sn)" if durum != "atlandi" else ""))
    basarisiz = [ad for ad, durum, _ in sonuclar if durum == "BASARISIZ"]
    print("\nHEPSİ GEÇTİ" if not basarisiz else f"\n{len(basarisiz)} ADIM BAŞARISIZ: " + ", ".join(basarisiz))
    return 1 if basarisiz else 0


def ana(argv=None):
    p = argparse.ArgumentParser(description="Projenin otomatik kontrollerini çalıştırır.")
    p.add_argument("--hizli", action="store_true", help="Django test paketini atla")
    p.add_argument("--liste", action="store_true", help="Adımları yaz, çalıştırma")
    p.add_argument("--postgres", action="store_true", help="DB_ENGINE'i değiştirme (sqlite zorlanmaz)")
    p.add_argument("--paralel", type=int, default=1, metavar="N", help="Django testlerini N süreçte çalıştır")
    a = p.parse_args(argv)
    if a.paralel < 1:
        p.error("--paralel en az 1 olmalı")
    adimlar = adimlari_olustur(hizli=a.hizli, paralel=a.paralel)
    if a.liste:
        for ad, komut, _, atla in adimlar:
            print(f"{ad}: " + (f"atlanır ({atla})" if atla else " ".join(komut)))
        return 0
    ortam = dict(os.environ)
    if not a.postgres:
        ortam.setdefault("DB_ENGINE", "sqlite")
    return ozet_yaz(calistir(adimlar, ortam))


if __name__ == "__main__":
    sys.exit(ana())
