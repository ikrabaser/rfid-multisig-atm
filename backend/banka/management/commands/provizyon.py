"""Ön provizyon (hold): paranın bakiyeden düşmeden harcanamaz şekilde ayrılması.

  python manage.py provizyon ac 100001 2500 --yapan "Ayse Gorevli" --aciklama "Otel on provizyonu" [--gun 7]
  python manage.py provizyon tahsil 3 --hedef 100002 [--tutar 2100] --yapan "Ayse Gorevli"
  python manage.py provizyon serbest 3 --yapan "Ayse Gorevli" --neden "Rezervasyon iptal"
  python manage.py provizyon liste [--hesap 100001] [--hepsi]

Onay bekleyen çekme/havale için provizyon OTOMATİK açılır (elle kapatılamaz). `liste` bakiye ve kullanılabilir bakiyeyi gösterir.
"""
from django.core.management.base import BaseCommand, CommandError

from banka import provizyon
from banka.models import Hesap, Provizyon
from banka.provizyon import ProvizyonHatasi


class Command(BaseCommand):
    help = "Ön provizyon aç / tahsil et / serbest bırak / listele."

    def add_arguments(self, p):
        p.add_argument("islem", choices=["ac", "tahsil", "serbest", "liste"])
        p.add_argument("hedef_no", nargs="?", help="ac: hesap no; tahsil/serbest: provizyon no")
        p.add_argument("tutar", nargs="?", help="ac: ayrılacak tutar")
        p.add_argument("--yapan", default="", help="İşlemi yapan kişi (zincire yazılır)")
        p.add_argument("--aciklama", default="", help="ac: açıklama (en az 5 karakter)")
        p.add_argument("--gun", type=int, default=None, help="ac: süre, gün (varsayılan PROVIZYON_GUN)")
        p.add_argument("--hedef", default="", help="tahsil: para gidecek hesap no")
        p.add_argument("--tutar", dest="tahsil_tutar", default=None, help="tahsil: tutar (varsayılan: ayrılanın tamamı)")
        p.add_argument("--neden", default="", help="serbest: neden (en az 5 karakter)")
        p.add_argument("--hesap", default="", help="liste: yalnızca bu hesap")
        p.add_argument("--hepsi", action="store_true", help="liste: kapalı provizyonlar da")

    def handle(self, *args, **o):
        islem, no = o["islem"], o["hedef_no"]
        try:
            if islem == "ac":
                if not no or not o["tutar"]:
                    raise CommandError("Kullanım: provizyon ac HESAP_NO TUTAR --yapan ... --aciklama ...")
                p = provizyon.ac(no, o["tutar"], o["yapan"], o["aciklama"], o["gun"])
                self.stdout.write(self.style.SUCCESS(
                    f"Provizyon #{p.id} açıldı: hesap {p.hesap.hesap_no}, {p.tutar} TL, son tarih {p.son_tarih:%Y-%m-%d}. "
                    f"Kullanılabilir bakiye: {provizyon.kullanilabilir(p.hesap)} TL."))
            elif islem == "tahsil":
                if not no or not o["hedef"]:
                    raise CommandError("Kullanım: provizyon tahsil PROVIZYON_NO --hedef HESAP_NO --yapan ...")
                p, h = provizyon.tahsil(int(no), o["hedef"], o["tahsil_tutar"], o["yapan"])
                self.stdout.write(self.style.SUCCESS(
                    f"Provizyon #{p.id} tahsil edildi: havale #{h.id}, {h.tutar} TL -> {o['hedef']}. "
                    f"Kalan {p.tutar - h.tutar} TL serbest kaldı."))
            elif islem == "serbest":
                if not no:
                    raise CommandError("Kullanım: provizyon serbest PROVIZYON_NO --yapan ... --neden ...")
                p = provizyon.serbest_birak(int(no), o["yapan"], o["neden"])
                self.stdout.write(self.style.SUCCESS(f"Provizyon #{p.id} serbest bırakıldı ({p.tutar} TL)."))
            else:
                self.liste(o["hesap"], o["hepsi"])
        except ValueError:
            raise CommandError("Provizyon numarası sayı olmalı")
        except ProvizyonHatasi as e:
            raise CommandError(e.mesaj)

    def liste(self, hesap_no, hepsi):
        q = Provizyon.objects.select_related("hesap")
        if hesap_no:
            q = q.filter(hesap__hesap_no=hesap_no)
        if not hepsi:
            q = q.filter(durum=Provizyon.Durum.AKTIF)
        satirlar = list(q.order_by("id"))
        if not satirlar:
            self.stdout.write("Provizyon yok.")
        for p in satirlar:
            self.stdout.write(f"#{p.id} hesap {p.hesap.hesap_no} {p.tutar} TL {p.get_tur_display()} [{p.get_durum_display()}] {p.aciklama}")
        hesaplar = Hesap.objects.filter(tur=Hesap.Tur.MUSTERI)
        if hesap_no:
            hesaplar = hesaplar.filter(hesap_no=hesap_no)
        for h in hesaplar.order_by("hesap_no"):
            toplam = provizyon.aktif_toplam(h)
            if toplam or hesap_no:
                self.stdout.write(f"Hesap {h.hesap_no}: bakiye {h.bakiye}, provizyon {toplam:.2f}, kullanılabilir {provizyon.kullanilabilir(h)}")
