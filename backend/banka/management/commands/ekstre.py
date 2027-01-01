"""Hesap ekstresi üretir. Salt okunur (hiçbir şey yazmaz).

  python manage.py ekstre 100001                                   son 30 günün ekstresi (düz metin)
  python manage.py ekstre 100001 --baslangic 2027-01-01 --bitis 2027-01-31
  python manage.py ekstre 100001 --csv ekstre.csv                  CSV dosyası (UTF-8 BOM'lu, Excel'de Türkçe karakterler bozulmaz)
  python manage.py ekstre 100001 --json                            JSON

Defter tutarsızsa (açılış + hareketler ≠ kapanış) çıkış kodu 1 olur.
"""
import datetime
import json

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from banka import ekstre


def _tarih(metin):
    try:
        return datetime.date.fromisoformat(metin)
    except ValueError:
        raise CommandError(f"Tarih YYYY-MM-DD biçiminde olmalı: {metin}")


class Command(BaseCommand):
    help = "Bir hesabın tarih aralığı ekstresi (metin, --csv ya da --json). Salt okunur."

    def add_arguments(self, p):
        p.add_argument("hesap_no", help="Hesap numarası")
        p.add_argument("--baslangic", help="YYYY-MM-DD (varsayılan: bitişten 29 gün önce)")
        p.add_argument("--bitis", help="YYYY-MM-DD, bu gün dahil (varsayılan: bugün)")
        p.add_argument("--csv", metavar="DOSYA", help="Ekstreyi CSV dosyasına yaz")
        p.add_argument("--json", action="store_true", dest="json", help="Ekstreyi JSON olarak yaz")

    def handle(self, *args, **o):
        bitis = _tarih(o["bitis"]) if o["bitis"] else timezone.localdate()
        baslangic = _tarih(o["baslangic"]) if o["baslangic"] else bitis - datetime.timedelta(days=29)
        try:
            e = ekstre.olustur(ekstre.hesap_bul(o["hesap_no"]), baslangic, bitis)
        except ekstre.EkstreHatasi as hata:
            raise CommandError(hata.mesaj)
        if o["csv"]:
            with open(o["csv"], "w", encoding="utf-8-sig", newline="") as f:
                f.write(ekstre.csv_yaz(e))
            self.stdout.write(f"{e['hareket_sayisi']} hareket {o['csv']} dosyasına yazıldı.")
        elif o["json"]:
            self.stdout.write(json.dumps(e, ensure_ascii=False, sort_keys=True))
        else:
            self.stdout.write(ekstre.metin_yaz(e))
        if not e["tutarli"]:
            raise CommandError("Defter tutarsız: açılış bakiyesi + hareketler kapanış bakiyesine eşit değil")
