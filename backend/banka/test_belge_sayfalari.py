"""Dekont ve ekstre web sayfaları: yetki, biçimler, erişim kaydı ve önbelleğe alınmama."""
import datetime
import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from . import services
from .models import Islem, LogKaydi
from .tests import Yardimci


@override_settings(MESAI_DISI_KURALI=False)
class BelgeSayfalariTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        U = get_user_model()
        self.denetci = U.objects.get(username="denetci")            # seed_demo: Denetçi grubu (salt okunur, belgeleri görür)
        self.talepci = U.objects.get(username="yonetim_talep")      # seed_demo: Yönetim Talep Eden (view_islem/view_hesaphareketi yok)
        self.normal = U.objects.create_user(username="normal", password="test-only-password")   # personel değil
        self.i = services.islem_baslat(self.giris(), "CEKME", "1000")["islem_id"]

    def gir(self, kullanici):
        self.client.force_login(kullanici)

    def test_girissiz_giris_sayfasina_yonlenir(self):
        r = self.client.get(f"/dekont/{self.i}/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/giris/", r["Location"])
        self.assertEqual(self.client.get("/ekstre/100001/").status_code, 302)

    def test_izni_olmayan_personel_ve_personel_olmayan_403(self):
        for k in (self.talepci, self.normal):
            self.gir(k)
            self.assertEqual(self.client.get(f"/dekont/{self.i}/").status_code, 403)
            self.assertEqual(self.client.get("/ekstre/100001/").status_code, 403)

    def test_denetci_dekontu_gorur_dogrulama_durumuyla(self):
        self.gir(self.denetci)
        r = self.client.get(f"/dekont/{self.i}/")
        self.assertContains(r, f"VX-{self.i:08d}")
        self.assertContains(r, "Doğrulandı")
        self.assertContains(r, "10**01")
        self.assertNotContains(r, "100001")
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_dekont_json_indirilir_ve_dogrulanabilir(self):
        from . import dekont
        self.gir(self.denetci)
        r = self.client.get(f"/dekont/{self.i}/?bicim=json")
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertTrue(dekont.dogrula(json.loads(r.content))["gecerli"])

    def test_bozulmus_islem_dekont_sayfasinda_dogrulanamadi_gosterilir(self):
        self.gir(self.denetci)
        Islem.objects.filter(pk=self.i).update(tutar="5.00")
        self.assertContains(self.client.get(f"/dekont/{self.i}/"), "DOĞRULANAMADI")

    def test_dekont_olmayan_islem_404_uygulanmamis_409(self):
        self.gir(self.denetci)
        self.assertEqual(self.client.get("/dekont/999999/").status_code, 404)
        Islem.objects.filter(pk=self.i).update(durum="BASARISIZ")
        self.assertEqual(self.client.get(f"/dekont/{self.i}/").status_code, 409)

    def test_ekstre_sayfasi_ve_varsayilan_aralik(self):
        self.gir(self.denetci)
        r = self.client.get("/ekstre/100001/")
        self.assertContains(r, "999000.00")
        self.assertContains(r, f"VX-{self.i:08d}")
        self.assertContains(r, "10**01")
        self.assertNotContains(r, "Defter tutarsız")

    def test_ekstre_csv_indirilir_bom_ve_dosya_adiyla(self):
        self.gir(self.denetci)
        r = self.client.get("/ekstre/100001/?bicim=csv")
        self.assertTrue(r.content.startswith("\ufeff".encode("utf-8")))
        self.assertIn("ekstre-100001-", r["Content-Disposition"])
        self.assertIn("tarih,referans,islem,aciklama,borc,alacak,bakiye", r.content.decode("utf-8-sig"))

    def test_ekstre_hatalari(self):
        self.gir(self.denetci)
        self.assertEqual(self.client.get("/ekstre/999999/").status_code, 404)
        self.assertEqual(self.client.get("/ekstre/100001/?baslangic=dun").status_code, 404)
        bugun = timezone.localdate()
        r = self.client.get(f"/ekstre/100001/?baslangic={bugun}&bitis={bugun - datetime.timedelta(days=2)}")
        self.assertEqual(r.status_code, 400)

    def test_goruntuleme_zincire_yazilir_ama_belge_icerigi_yazilmaz(self):
        self.gir(self.denetci)
        onceki = LogKaydi.objects.filter(olay_turu="belge_goruntulendi").count()
        self.client.get(f"/dekont/{self.i}/")
        self.client.get("/ekstre/100001/?bicim=csv")
        kayitlar = list(LogKaydi.objects.filter(olay_turu="belge_goruntulendi").order_by("sira"))[onceki:]
        self.assertEqual(len(kayitlar), 2)
        ilk, ikinci = (json.loads(k.veri) for k in kayitlar)
        self.assertEqual((ilk["belge"], ilk["kullanici"], ilk["islem_id"]), ("dekont", "denetci", self.i))
        self.assertEqual((ikinci["belge"], ikinci["hesap"], ikinci["bicim"]), ("ekstre", "10**01", "csv"))
        self.assertNotIn("100001", kayitlar[1].veri)
        self.assertNotIn("1000.00", kayitlar[0].veri)

    def test_yetkisiz_istek_zincire_yazmaz(self):
        onceki = LogKaydi.objects.count()
        self.gir(self.talepci)
        self.client.get(f"/dekont/{self.i}/")
        self.assertEqual(LogKaydi.objects.count(), onceki)

    def test_yalniz_get(self):
        self.gir(self.denetci)
        self.assertEqual(self.client.post(f"/dekont/{self.i}/").status_code, 405)
