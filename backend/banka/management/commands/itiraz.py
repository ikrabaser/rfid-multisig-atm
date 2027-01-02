"""İtiraz (dispute) vakaları: aç, incele, karara bağla, iptal et, listele.

  python manage.py itiraz ac 123 --neden YETKISIZ --acan "Ali (telefon)" --aciklama "Bu havaleyi ben yapmadim" [--karti-blokele]
  python manage.py itiraz incele 4 --analist "Deniz Analist" --notu "Terminal kaydi ve kart imzasi incelendi"
  python manage.py itiraz karar 4 --sonuc KABUL --analist "Deniz Analist" --gerekce "Kayitlar musteriyi dogruluyor" --talep-eden yonetim_talep
  python manage.py itiraz karar 4 --sonuc RED --analist "Deniz Analist" --gerekce "Islem musterinin kendi kartiyla yapilmis"
  python manage.py itiraz iptal 4 --yapan "Ayse Gorevli" --neden "Musteri vazgecti"
  python manage.py itiraz liste [--hepsi]
  python manage.py itiraz gecikenler

Nedenler: YETKISIZ, HATALI_TUTAR, CIFT_ISLEM, PARA_VERILMEDI, DIGER. KABUL, parayı hemen iade ETMEZ: dört göz iade talebi açar
(havale/yatırma: ELLE_TERS_KAYIT, belirsiz nakit çekme: NAKIT_COZ). Vaka o talep uygulanınca KABUL olur.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from banka import itiraz
from banka.itiraz import ItirazHatasi
from banka.models import Itiraz


class Command(BaseCommand):
    help = "İtiraz vakalarını aç / incele / karara bağla / iptal et / listele."

    def add_arguments(self, p):
        p.add_argument("islem", choices=["ac", "incele", "karar", "iptal", "liste", "gecikenler"])
        p.add_argument("hedef", nargs="?", help="ac: işlem no; diğerleri: vaka no")
        p.add_argument("--neden", default="", help="ac: itiraz nedeni; iptal: vazgeçme nedeni")
        p.add_argument("--acan", default="", help="ac: vakayı açan kişi/kanal")
        p.add_argument("--aciklama", default="", help="ac: müşterinin anlatımı (en az 10 karakter)")
        p.add_argument("--karti-blokele", action="store_true", dest="karti_blokele", help="ac: yetkisiz işlemde kartı geçici bloke et")
        p.add_argument("--analist", default="", help="incele/karar: analistin adı")
        p.add_argument("--notu", default="", help="incele: inceleme notu (en az 5 karakter)")
        p.add_argument("--sonuc", default="", help="karar: KABUL ya da RED")
        p.add_argument("--gerekce", default="", help="karar: gerekçe (en az 10 karakter)")
        p.add_argument("--talep-eden", dest="talep_eden", default="", help="karar KABUL: iade talebini açacak yönetim kullanıcısı")
        p.add_argument("--yapan", default="", help="iptal: işlemi yapan kişi")
        p.add_argument("--hepsi", action="store_true", help="liste: kapanmış vakalar da")

    def handle(self, *args, **o):
        islem, no = o["islem"], o["hedef"]
        try:
            if islem == "ac":
                self._gerekli(no, "itiraz ac ISLEM_NO --neden ... --acan ... --aciklama ...")
                v = itiraz.ac(no, o["neden"], o["aciklama"], o["acan"], o["karti_blokele"])
                self.stdout.write(self.style.SUCCESS(f"Vaka {v.no} açıldı (işlem #{v.islem_id}). Müşteriye SMS gitti. Hedef sonuç tarihi {v.son_tarih:%Y-%m-%d}."))
            elif islem == "incele":
                self._gerekli(no, "itiraz incele VAKA_NO --analist ... --notu ...")
                v = itiraz.incele(no, o["analist"], o["notu"])
                self.stdout.write(self.style.SUCCESS(f"Vaka {v.no} incelemede ({v.analist})."))
            elif islem == "karar":
                self._gerekli(no, "itiraz karar VAKA_NO --sonuc KABUL|RED --analist ... --gerekce ...")
                kullanici = None
                if o["talep_eden"]:
                    kullanici = get_user_model().objects.filter(username=o["talep_eden"], is_active=True).first()
                    if kullanici is None:
                        raise CommandError("Talep eden kullanıcı bulunamadı")
                v, talep = itiraz.karar(no, o["analist"], o["sonuc"], o["gerekce"], kullanici)
                if talep:
                    self.stdout.write(self.style.SUCCESS(
                        f"Vaka {v.no} kabul edildi. İade talebi #{talep.id} açıldı: {talep.ozet}. {talep.gereken_onay} onay gerekli; "
                        f"talep uygulanınca vaka KABUL olur. Henüz hiçbir para hareketi yok."))
                else:
                    self.stdout.write(self.style.SUCCESS(f"Vaka {v.no} reddedildi; müşteriye SMS gitti."))
            elif islem == "iptal":
                self._gerekli(no, "itiraz iptal VAKA_NO --yapan ... --neden ...")
                v = itiraz.iptal(no, o["yapan"], o["neden"])
                self.stdout.write(self.style.SUCCESS(f"Vaka {v.no} iptal edildi."))
            elif islem == "gecikenler":
                for v in itiraz.gecikenler():
                    self._satir(v, geciken=True)
                if not itiraz.gecikenler().exists():
                    self.stdout.write("Geciken itiraz vakası yok.")
            else:
                q = Itiraz.objects.select_related("hesap", "islem")
                if not o["hepsi"]:
                    q = q.filter(durum__in=Itiraz.ACIK_DURUMLAR)
                for v in q[:100]:
                    self._satir(v)
        except ItirazHatasi as e:
            raise CommandError(e.mesaj)

    def _gerekli(self, no, kullanim):
        if not no:
            raise CommandError(f"Kullanım: {kullanim}")

    def _satir(self, v, geciken=False):
        ek = " GECİKTİ" if geciken or (v.durum in Itiraz.ACIK_DURUMLAR and v.son_tarih < timezone.now()) else ""
        self.stdout.write(f"{v.no} [{v.get_durum_display()}] işlem #{v.islem_id} {v.islem.get_tur_display()} {v.islem.tutar} TL "
                          f"hesap {v.hesap.hesap_no} {v.get_neden_display()} hedef {v.son_tarih:%Y-%m-%d}{ek}")
