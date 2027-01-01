"""Uygulanmış bir havale/yatırmanın elle ters kaydı için DÖRT GÖZ talebi açar (hiçbir şey değiştirmez).

  python manage.py ters_kayit_talep 123 --neden HATALI_ISLEM --talep-eden yonetim_talep --gerekce "Yanlış hesaba gönderildi"

Nedenler: HATALI_ISLEM, MUSTERI_ITIRAZI, CIFT_ISLEM. Talebi başka yönetim kullanıcıları yönetim panelinden (ya da oy_ver ile) onaylar:
iki onay, ELLE_TERS_KAYIT_BUYUK_TUTAR ve üstünde üç. Son onayda ters satırlar yazılır; orijinal satırlara dokunulmaz.
Nakit çekme bu yolla geri alınmaz (teslim akışı: teslim_bildir / NAKIT_COZ).
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from banka import ledger, yonetim_talepleri
from banka.yonetim_talepleri import YonetimHatasi


class Command(BaseCommand):
    help = "Havale/yatırmanın elle ters kaydı için dört göz yönetim talebi açar."

    def add_arguments(self, p):
        p.add_argument("islem_id", type=int, help="Ters kaydedilecek işlem")
        p.add_argument("--neden", required=True, choices=sorted(ledger.ELLE_TERS_NEDENLERI), help="Ters kayıt nedeni")
        p.add_argument("--talep-eden", required=True, dest="talep_eden", help="Talebi açan yönetim kullanıcısı (yonetim_talep_et izni)")
        p.add_argument("--gerekce", required=True, help="Gerekçe (en az 10 karakter)")

    def handle(self, *args, **o):
        kullanici = get_user_model().objects.filter(username=o["talep_eden"], is_active=True).first()
        if kullanici is None:
            raise CommandError("Talep eden kullanıcı bulunamadı")
        try:
            t = yonetim_talepleri.talep_olustur(kullanici, "ELLE_TERS_KAYIT", {"islem_id": o["islem_id"], "neden": o["neden"]}, o["gerekce"])
        except YonetimHatasi as e:
            raise CommandError(e.mesaj)
        self.stdout.write(self.style.SUCCESS(
            f"Talep #{t.id} açıldı: {t.ozet}. {t.gereken_onay} onay gerekli "
            f"(yönetim paneli: /admin/banka/yonetimtalebi/). Henüz hiçbir işlem yapılmadı."))
