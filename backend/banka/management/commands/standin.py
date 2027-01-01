"""Çevrimdışı (stand-in) belgeler ve işlemler.

  python manage.py standin liste [--risk]
  python manage.py standin iptal BELGE_ID --yapan "Ayse Gorevli" --neden "Terminal calindi"

`iptal`: çalıntı/şüpheli terminalin belgesini kapatır, kartlar için ayrılan limitler serbest kalır.
`liste --risk`: yalnızca sorunlu işlemler (reddedilen, risk üstlenilen ya da uyarı alan).
"""
from django.core.management.base import BaseCommand, CommandError

from banka import standin
from banka.models import StandInBelgesi, StandInIslemi
from banka.standin import StandInHatasi


class Command(BaseCommand):
    help = "Stand-in belgelerini listele ya da iptal et."

    def add_arguments(self, p):
        p.add_argument("islem", choices=["liste", "iptal"])
        p.add_argument("belge_id", nargs="?", help="iptal: belge kimliği (ilk 8 hane yeter)")
        p.add_argument("--yapan", default="")
        p.add_argument("--neden", default="")
        p.add_argument("--risk", action="store_true", help="liste: yalnızca sorunlu işlemler")

    def handle(self, *args, **o):
        if o["islem"] == "iptal":
            if not o["belge_id"]:
                raise CommandError("Kullanım: standin iptal BELGE_ID --yapan ... --neden ...")
            try:
                b = standin.iptal(o["belge_id"], o["yapan"], o["neden"])
            except StandInHatasi as e:
                raise CommandError(e.mesaj)
            self.stdout.write(self.style.SUCCESS(f"Belge {b.belge_id[:8]} ({b.terminal.kod}) iptal edildi; ayrılan limitler serbest bırakıldı."))
            return
        if not o["risk"]:
            for b in StandInBelgesi.objects.select_related("terminal")[:20]:
                harcanan = sum((i.tutar for i in b.islemler.exclude(durum="REDDEDILDI")), 0)
                self.stdout.write(f"{b.belge_id[:8]} {b.terminal.kod} [{b.get_durum_display()}] {b.baslangic:%Y-%m-%d %H:%M}-{b.bitis:%H:%M} "
                                  f"limit {b.islem_limiti}/{b.kart_limiti}/{b.terminal_limiti} kart {b.kartlar.count()} harcanan {harcanan}")
        q = StandInIslemi.objects.select_related("belge")
        if o["risk"]:
            q = q.exclude(durum="UYGULANDI", uyarilar="")
        for i in q.order_by("id")[:50]:
            self.stdout.write(f"  işlem {i.kayit_id[:8]} kart {i.kart_uid} {i.tutar} TL [{i.get_durum_display()}] {i.uyarilar} {i.neden}".rstrip())
        if o["risk"] and not q.exists():
            self.stdout.write("Sorunlu stand-in işlemi yok.")
