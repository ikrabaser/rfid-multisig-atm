"""Kart yaşam döngüsü: kayıp/çalıntı/geçici blokaj, yenileme talebi, süre takibi, negatif liste.

  python manage.py kart_yasam bildir a0a0a001 --neden KAYIP --yapan "Ayse Gorevli" --aciklama "Musteri aradi, cuzdan kayip"
  python manage.py kart_yasam yenile 3 a0a0a0ff --talep-eden yonetim_talep --gerekce "Kayip kart yerine yenisi"
  python manage.py kart_yasam liste [--hesap 100001] [--yaklasan 60]
  python manage.py kart_yasam negatif

`bildir` ANINDA bloke eder (neden: KAYIP, CALINTI, GECICI); kayıp/çalıntı kartın blokesi kaldırılamaz. `yenile` dört göz talebi açar (hiçbir şey
değiştirmez): onaylanınca yeni kart + PIN (SMS) çıkar, eski kart kalıcı iptal olur. `liste --yaklasan N`: N gün içinde süresi dolacak kartlar.
`negatif`: çevrimdışı terminallere giden bloke/iptal/süresi dolmuş kart listesi.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from banka import kart_yasam, yonetim_talepleri
from banka.kart_yasam import KartYasamHatasi
from banka.models import Kart
from banka.yonetim_talepleri import YonetimHatasi


class Command(BaseCommand):
    help = "Kart yaşam döngüsü: bildir / yenile / liste / negatif."

    def add_arguments(self, p):
        p.add_argument("islem", choices=["bildir", "yenile", "liste", "negatif"])
        p.add_argument("hedef", nargs="?", help="bildir: kart UID; yenile: eski kartın no'su")
        p.add_argument("yeni_uid", nargs="?", help="yenile: yeni kartın UID'si")
        p.add_argument("--neden", default="", help="bildir: KAYIP, CALINTI ya da GECICI")
        p.add_argument("--yapan", default="", help="bildir: işlemi yapan kişi (zincire yazılır)")
        p.add_argument("--aciklama", default="", help="bildir: açıklama (en az 5 karakter)")
        p.add_argument("--talep-eden", dest="talep_eden", default="", help="yenile: talebi açan yönetim kullanıcısı")
        p.add_argument("--gerekce", default="", help="yenile: gerekçe (en az 10 karakter)")
        p.add_argument("--hesap", default="", help="liste: yalnızca bu hesap")
        p.add_argument("--yaklasan", type=int, default=None, help="liste: bu kadar gün içinde süresi dolacaklar")

    def handle(self, *args, **o):
        islem = o["islem"]
        if islem == "bildir":
            if not o["hedef"]:
                raise CommandError("Kullanım: kart_yasam bildir UID --neden KAYIP --yapan ... --aciklama ...")
            try:
                k = kart_yasam.bloke_et(o["hedef"], o["neden"], o["yapan"], o["aciklama"])
            except KartYasamHatasi as e:
                raise CommandError(e.mesaj)
            self.stdout.write(self.style.SUCCESS(f"Kart {k.uid} bloke edildi ({k.get_durum_display()}). Müşteriye SMS gitti; çevrimdışı terminaller negatif listeden öğrenir."))
        elif islem == "yenile":
            if not o["hedef"] or not o["yeni_uid"]:
                raise CommandError("Kullanım: kart_yasam yenile ESKI_KART_NO YENI_UID --talep-eden ... --gerekce ...")
            kullanici = get_user_model().objects.filter(username=o["talep_eden"], is_active=True).first()
            if kullanici is None:
                raise CommandError("Talep eden kullanıcı bulunamadı")
            try:
                t = yonetim_talepleri.talep_olustur(kullanici, "KART_YENILE", {"kart_id": o["hedef"], "yeni_uid": o["yeni_uid"]}, o["gerekce"])
            except YonetimHatasi as e:
                raise CommandError(e.mesaj)
            self.stdout.write(self.style.SUCCESS(
                f"Talep #{t.id} açıldı: {t.ozet}. {t.gereken_onay} onay gerekli (yönetim paneli: /admin/banka/yonetimtalebi/). Henüz hiçbir şey değişmedi."))
        elif islem == "negatif":
            liste = kart_yasam.negatif_liste()
            self.stdout.write(f"Negatif liste ({len(liste)} kart): {', '.join(liste) if liste else '(boş)'}")
        else:
            q = Kart.objects.select_related("hesap__musteri").order_by("id")
            if o["hesap"]:
                q = q.filter(hesap__hesap_no=o["hesap"])
            if o["yaklasan"] is not None:
                q = kart_yasam.yaklasan_sure_dolumu(o["yaklasan"])
            for k in q:
                sure = k.son_kullanma.isoformat() if k.son_kullanma else "süresiz"
                ek = " SÜRESİ DOLMUŞ" if kart_yasam.suresi_doldu_mu(k) else ""
                self.stdout.write(f"#{k.id} {k.uid} hesap {k.hesap.hesap_no} {k.hesap.musteri.ad} [{k.get_durum_display()}]"
                                  f"{' bloke' if k.bloke else ''} son kullanma {sure}{ek}")
