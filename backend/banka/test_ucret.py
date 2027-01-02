"""İşlem ücreti (komisyon) motoru, gelir/zarar hesapları ve ücret iadesi: tarife, defter, bakiye koruması, ters kayıtta iade,
dekont/ekstre/SMS ve mutabakatın ücret tutarsızlıklarını yakalaması."""
import datetime
import io
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from . import dekont, ekstre, ledger, services, sms, ucret, yonetim_talepleri
from .hashlog import zinciri_dogrula
from .models import Hesap, HesapHareketi, Islem, LogKaydi
from .services import IslemHatasi
from .tests import Yardimci

TARIFE = dict(UCRET_ACIK=True, UCRET_HAVALE_ORAN=Decimal("0.002"), UCRET_HAVALE_EN_AZ=Decimal("2.50"),
              UCRET_HAVALE_EN_COK=Decimal("50"), UCRET_UCRETSIZ_CEKME=2, UCRET_CEKME=Decimal("5"))


def olaylar(ad):
    return [json.loads(k.veri) for k in LogKaydi.objects.filter(olay_turu=ad)]


@override_settings(MESAI_DISI_KURALI=False, **TARIFE)
class UcretTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        self.token = self.giris()
        self.gelir = Hesap.objects.get(tur="GELIR")
        self.zarar = Hesap.objects.get(tur="ZARAR")

    def bakiye(self, hesap):
        return self.yenile(hesap)

    def test_seed_gelir_ve_zarar_hesaplarini_acar(self):
        self.assertEqual((self.gelir.hesap_no, self.zarar.hesap_no), ("900001", "900002"))
        self.assertEqual((self.gelir.bakiye, self.zarar.bakiye), (Decimal("0.00"), Decimal("0.00")))

    @override_settings(UCRET_ACIK=False)
    def test_tarife_kapaliyken_ucret_alinmaz(self):
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        self.assertFalse(Islem.objects.filter(tur="UCRET").exists())
        self.assertEqual(self.bakiye(self.ali), Decimal("999600.00"))

    def test_havale_ucreti_alt_sinirdan_alinir_ve_deftere_yazilir(self):
        r = services.islem_baslat(self.token, "HAVALE", "400", "100002")          # 400 x 0,002 = 0,80 -> alt sınır 2,50
        u = Islem.objects.get(tur="UCRET")
        self.assertEqual((u.tutar, u.kaynak_islem_id, u.durum, u.hesap_id), (Decimal("2.50"), r["islem_id"], "UYGULANDI", self.ali.id))
        self.assertEqual(self.bakiye(self.ali), Decimal("999597.50"))
        self.assertEqual(self.bakiye(self.zeynep), Decimal("250400.00"))            # alıcı ücret ödemez
        self.assertEqual(self.bakiye(self.gelir), Decimal("2.50"))
        satirlar = sorted((h.hesap.hesap_no, h.yon, h.tutar) for h in HesapHareketi.objects.filter(islem=u))
        self.assertEqual(satirlar, [("100001", "BORC", Decimal("2.50")), ("900001", "ALACAK", Decimal("2.50"))])
        self.assertEqual(r["bakiye"], "999597.50")
        m = ledger.mutabakat()
        self.assertTrue(m["saglam"], m)
        self.assertEqual((m["gelir"], m["zarar"]), ("2.50", "0.00"))
        self.assertTrue(zinciri_dogrula()["saglam"])
        self.assertEqual(olaylar("ucret_alindi")[0]["tutar"], "2.50")

    @override_settings(UCRET_HAVALE_ORAN=Decimal("0.01"), UCRET_HAVALE_EN_AZ=Decimal("0"), UCRET_HAVALE_EN_COK=Decimal("3"))
    def test_havale_ucreti_oran_ve_ust_sinir(self):
        services.islem_baslat(self.token, "HAVALE", "100", "100002")              # %1 = 1,00
        services.islem_baslat(self.token, "HAVALE", "400", "100002")              # %1 = 4,00 -> üst sınır 3,00
        self.assertEqual(sorted(Islem.objects.filter(tur="UCRET").values_list("tutar", flat=True)),
                         [Decimal("1.00"), Decimal("3.00")])
        self.assertEqual(self.bakiye(self.gelir), Decimal("4.00"))

    def test_yatirma_ucretsizdir(self):
        services.islem_baslat(self.token, "YATIRMA", "500")
        self.assertFalse(Islem.objects.filter(tur="UCRET").exists())

    def test_ayda_ucretsiz_cekme_sonrasi_ucret_alinir(self):
        for _ in range(2):
            services.islem_baslat(self.token, "CEKME", "100")
        self.assertFalse(Islem.objects.filter(tur="UCRET").exists())
        r = services.islem_baslat(self.token, "CEKME", "100")                       # 3. çekme
        u = Islem.objects.get(tur="UCRET")
        self.assertEqual((u.tutar, u.kaynak_islem_id), (Decimal("5.00"), r["islem_id"]))
        self.assertEqual(self.bakiye(self.ali), Decimal("999695.00"))
        self.assertEqual(self.bakiye(self.kasa), Decimal("9999700.00"))             # ücret kasadan değil, gelir hesabına gider
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_gecen_ayin_cekmeleri_ucretsiz_hakkini_tuketmez(self):
        for _ in range(2):
            services.islem_baslat(self.token, "CEKME", "100")
        gecen_ay = ucret.ay_basi() - datetime.timedelta(days=3)
        Islem.objects.filter(tur="CEKME").update(tamamlanma=gecen_ay)
        services.islem_baslat(self.token, "CEKME", "100")
        self.assertFalse(Islem.objects.filter(tur="UCRET").exists())

    def test_tutar_arti_ucret_kullanilabiliri_asamazsa_reddedilir(self):
        Hesap.objects.filter(id=self.ali.id).update(bakiye=Decimal("402.00"), acilis_bakiyesi=Decimal("402.00"))
        with self.assertRaises(IslemHatasi) as e:
            services.islem_baslat(self.token, "HAVALE", "400", "100002")          # 400 + 2,50 > 402
        self.assertEqual(e.exception.kod, "bakiye")
        self.assertEqual(self.bakiye(self.ali), Decimal("402.00"))
        self.assertFalse(Islem.objects.filter(tur="UCRET").exists())
        services.islem_baslat(self.token, "HAVALE", "399", "100002")              # 399 + 2,50 = 401,50 yeter
        self.assertEqual(self.bakiye(self.ali), Decimal("0.50"))

    def test_cekme_tam_ters_kaydedilirse_ucret_de_iade_edilir(self):
        services.islem_baslat(self.token, "CEKME", "100")
        services.islem_baslat(self.token, "CEKME", "100")
        r = services.islem_baslat(self.token, "CEKME", "100")                       # ücretli çekme
        self.assertEqual(self.bakiye(self.ali), Decimal("999695.00"))
        services.teslim_bildir(r["islem_id"], "ARIZA")                              # para verilmedi
        self.assertEqual(self.bakiye(self.ali), Decimal("999800.00"))
        self.assertEqual(self.bakiye(self.gelir), Decimal("0.00"))
        i = Islem.objects.get(tur="UCRET_IADE")
        self.assertEqual((i.tutar, i.durum, i.kaynak_islem.tur), (Decimal("5.00"), "UYGULANDI", "UCRET"))
        m = ledger.mutabakat()
        self.assertTrue(m["saglam"], m)
        self.assertEqual(olaylar("ucret_iade_edildi")[0]["tutar"], "5.00")

    def test_iade_iki_kez_yazilmaz(self):
        r = services.islem_baslat(self.token, "HAVALE", "400", "100002")
        havale = Islem.objects.get(id=r["islem_id"])
        with transaction.atomic():
            musteri = Hesap.objects.select_for_update().get(id=self.ali.id)
            self.assertIsNotNone(ucret.iade(havale, musteri))
            self.assertIsNone(ucret.iade(havale, musteri))
        self.assertEqual(Islem.objects.filter(tur="UCRET_IADE").count(), 1)

    def test_havale_elle_ters_kaydedilince_ucret_de_geri_gelir(self):
        U = get_user_model()
        r = services.islem_baslat(self.token, "HAVALE", "400", "100002")
        havale = Islem.objects.get(id=r["islem_id"])
        t = yonetim_talepleri.talep_olustur(U.objects.get(username="yonetim_talep"), "ELLE_TERS_KAYIT",
                                            {"islem_id": havale.id, "neden": "HATALI_ISLEM"}, "Müşteri yanlış hesaba gönderdi")
        for ad in ("yonetim_onay1", "yonetim_onay2"):
            t = yonetim_talepleri.oy_ver(t.id, U.objects.get(username=ad), "ONAY")
        self.assertEqual(t.durum, "UYGULANDI")
        self.assertEqual((self.bakiye(self.ali), self.bakiye(self.zeynep), self.bakiye(self.gelir)),
                         (Decimal("1000000.00"), Decimal("250000.00"), Decimal("0.00")))
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_dekont_ucreti_gosterir_ve_dogrulanir(self):
        r = services.islem_baslat(self.token, "HAVALE", "400", "100002")
        d = dekont.olustur(Islem.objects.get(id=r["islem_id"]))
        self.assertEqual((d["ucret"], d["tutar"]), ("2.50", "400.00"))
        self.assertTrue(dekont.dogrula(d)["gecerli"])
        d["ucret"] = "0.00"
        self.assertFalse(dekont.dogrula(d)["gecerli"])                              # mühür bozulur

    def test_ekstrede_ucret_ayri_satir_olarak_gorunur(self):
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        bugun = timezone.localdate()
        e = ekstre.olustur(self.ali, bugun, bugun)
        self.assertEqual([s["aciklama"].split(":")[0] for s in e["satirlar"]][-1], "İşlem ücreti")
        self.assertTrue(e["tutarli"])
        g = ekstre.olustur(Hesap.objects.get(tur="GELIR"), bugun, bugun)
        self.assertEqual((g["toplam_alacak"], g["kapanis_bakiyesi"]), ("2.50", "2.50"))

    def test_sms_ucreti_belirtir(self):
        sms.BellekSmsSaglayici.gelen.clear()
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        mesaj = [m for t, m in sms.BellekSmsSaglayici.gelen if t == "+905551000001"][-1]
        self.assertIn("İşlem ücreti: 2,50 TL", mesaj)

    def test_gelir_hesabi_yoksa_ilk_ucrette_acilir(self):
        Hesap.objects.filter(tur="GELIR").delete()
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        g = Hesap.objects.get(tur="GELIR")
        self.assertEqual((g.hesap_no, g.bakiye), ("900001", Decimal("2.50")))

    def test_ayni_islem_icin_iki_ucret_yazilamaz(self):
        r = services.islem_baslat(self.token, "HAVALE", "400", "100002")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Islem.objects.create(hesap=self.ali, tur="UCRET", tutar=Decimal("1.00"), kaynak_islem_id=r["islem_id"])

    def test_mutabakat_kaynagi_gecersiz_ucreti_yakalar(self):
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        y = Islem.objects.get(id=services.islem_baslat(self.token, "YATIRMA", "100")["islem_id"])
        Islem.objects.filter(tur="UCRET").update(kaynak_islem=y)                    # ücret yatırmaya bağlanmış
        m = ledger.mutabakat()
        self.assertFalse(m["saglam"])
        self.assertEqual(m["ucret_sorunlari"][0]["sorun"], "ucretin_kaynagi_gecersiz")

    def test_mutabakat_sahte_ucret_iadesini_yakalar(self):
        r = services.islem_baslat(self.token, "HAVALE", "400", "100002")
        u = Islem.objects.get(tur="UCRET")
        with transaction.atomic():
            musteri = Hesap.objects.select_for_update().get(id=self.ali.id)
            ucret.iade(Islem.objects.get(id=r["islem_id"]), musteri)                # havale ters kaydedilmediği halde iade
        m = ledger.mutabakat()
        self.assertFalse(m["saglam"])
        self.assertEqual(m["ucret_sorunlari"], [{"islem": Islem.objects.get(tur="UCRET_IADE").id, "sorun": "iade_gecersiz"}])
        self.assertEqual(u.tutar, Decimal("2.50"))

    def test_gun_sonu_mutabakat_gelir_ve_zarar_satirini_yazar(self):
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        cikti = io.StringIO()
        call_command("gun_sonu_mutabakat", stdout=cikti)
        self.assertIn("Gelir hesabı (ücretler): 2.50   Zarar hesabı (üstlenilen risk): 0.00", cikti.getvalue())
