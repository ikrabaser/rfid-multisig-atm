"""İşlem dekontu üretir ya da doğrular. Salt okunur (hiçbir şey yazmaz).

  python manage.py dekont 123                    işlem 123 için dekontu yazar
  python manage.py dekont 123 --json             aynı dekont, doğrulamada kullanılacak JSON olarak
  python manage.py dekont --dogrula dekont.json  dosyadaki dekontu mühür, zincir ve veritabanına karşı doğrular (geçersizse çıkış kodu 1)
"""
import json

from django.core.management.base import BaseCommand, CommandError

from banka import dekont
from banka.models import Islem


class Command(BaseCommand):
    help = "İşlem dekontu üretir (--json) ya da bir dekont dosyasını doğrular (--dogrula). Salt okunur."

    def add_arguments(self, p):
        p.add_argument("islem_id", nargs="?", type=int, help="Dekontu istenen işlemin numarası")
        p.add_argument("--json", action="store_true", dest="json", help="Dekontu JSON olarak yaz")
        p.add_argument("--dogrula", metavar="DOSYA", help="JSON dekont dosyasını doğrula (işlem numarası verilmez)")

    def handle(self, *args, **o):
        if o["dogrula"]:
            return self._dogrula(o["dogrula"])
        if o["islem_id"] is None:
            raise CommandError("İşlem numarası ya da --dogrula DOSYA verilmeli")
        islem = Islem.objects.filter(pk=o["islem_id"]).first()
        if islem is None:
            raise CommandError(f"İşlem bulunamadı: {o['islem_id']}")
        try:
            d = dekont.olustur(islem)
        except dekont.DekontHatasi as e:
            raise CommandError(e.mesaj)
        if o["json"]:
            self.stdout.write(json.dumps(d, ensure_ascii=False, sort_keys=True, indent=2))
            return
        w = self.stdout.write
        w(f"DEKONT {d['referans']}")
        w(f"İşlem: {d['tur']}   Tutar: {d['tutar']}   Tarih: {d['tarih']}")
        w(f"Hesap: {d['hesap']}" + (f"   Hedef hesap: {d['hedef_hesap']}" if d["hedef_hesap"] else "")
          + (f"   Terminal: {d['terminal']}" if d["terminal"] else ""))
        if d["ters_edilen_islem_id"]:
            w(f"Ters kaydedilen işlem: #{d['ters_edilen_islem_id']}")
        for h in d["hareketler"]:
            w(f"  {h['hesap']:<8}{h['yon']:<8}{h['tutar']:>14}   bakiye sonrası {h['bakiye_sonrasi']}")
        w(f"Zincir: " + (f"#{d['zincir']['sira']} {d['zincir']['hash'][:16]}…" if d["zincir"] else "kayıt yok"))
        w(f"Mühür: {d['muhur'][:16]}…  (tam doğrulama için --json çıktısını saklayıp --dogrula kullanın)")

    def _dogrula(self, dosya):
        try:
            with open(dosya, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError) as e:
            raise CommandError(f"Dekont dosyası okunamadı: {e}")
        s = dekont.dogrula(d)
        for u in s["uyarilar"]:
            self.stdout.write(f"UYARI: {u}")
        if not s["gecerli"]:
            raise CommandError("DEKONT GEÇERSİZ: " + "; ".join(s["sebepler"]))
        self.stdout.write("Dekont geçerli: mühür, zincir kaydı ve veritabanı tutuyor.")
