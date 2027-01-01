"""Elle ters kayıt (dört göz): uygunluk, onay sayıları, bakiye koruması, defter/mutabakat, zincir, dekont ve bildirim."""
import io
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from . import dekont, ekstre, ledger, services, yonetim_talepleri
from .hashlog import zinciri_dogrula
from .models import Bildirim, HesapHareketi, Islem, LogKaydi, YonetimTalebi
from .tests import Yardimci

GEREKCE = "Müşteri yanlış hesaba gönderdiğini bildirdi"


@override_settings(MESAI_DISI_KURALI=False)
class ElleTersKayitTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        U = get_user_model()
        self.maker = U.objects.get(username="yonetim_talep")
        self.c1, self.c2, self.c3 = (U.objects.get(username=f"yonetim_onay{i}") for i in (1, 2, 3))

    def islem(self, tur, tutar, **ek):
        return Islem.objects.get(id=services.islem_baslat(self.giris(), tur, tutar, **ek)["islem_id"])

    def talep(self, islem, neden="HATALI_ISLEM"):
        return yonetim_talepleri.talep_olustur(self.maker, "ELLE_TERS_KAYIT", {"islem_id": islem.id, "neden": neden}, GEREKCE)

    def onayla(self, t, *kullanicilar):
        for k in kullanicilar:
            t = yonetim_talepleri.oy_ver(t.id, k, "ONAY")
        return t

    def havale(self, tutar="400"):
        return self.islem("HAVALE", tutar, hedef_hesap_no="100002")

    def test_havale_iki_onayla_ters_kaydedilir_bakiyeler_geri_gelir(self):
        h = self.havale("400")
        t = self.talep(h)
        self.assertEqual((t.gereken_onay, t.hedef), (2, f"ters_kayit:{h.id}"))
        self.assertEqual(self.yenile(self.ali), Decimal("999600.00"))                 # talep açmak hiçbir şeyi değiştirmez
        t = self.onayla(t, self.c1)
        self.assertEqual((t.durum, self.yenile(self.zeynep)), ("BEKLIYOR", Decimal("250400.00")))
        t = self.onayla(t, self.c2)
        self.assertEqual(t.durum, "UYGULANDI")
        self.assertEqual((self.yenile(self.ali), self.yenile(self.zeynep)), (Decimal("1000000.00"), Decimal("250000.00")))
        ters = Islem.objects.get(ters_islem=h)
        self.assertEqual((ters.tur, ters.tutar, ters.ters_neden, ters.durum, ters.hesap_id), ("TERS_KAYIT", Decimal("400.00"), "HATALI_ISLEM", "UYGULANDI", self.ali.id))
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertTrue(zinciri_dogrula()["saglam"])

    def test_orijinal_satirlara_dokunulmaz_ters_satirlar_tersidir(self):
        h = self.havale("400")
        onceki = list(HesapHareketi.objects.filter(islem=h).values_list("id", "yon", "tutar", "bakiye_sonrasi"))
        self.onayla(self.talep(h), self.c1, self.c2)
        self.assertEqual(list(HesapHareketi.objects.filter(islem=h).values_list("id", "yon", "tutar", "bakiye_sonrasi")), onceki)
        ters = Islem.objects.get(ters_islem=h)
        self.assertEqual(sorted((x.hesap.hesap_no, x.yon) for x in HesapHareketi.objects.filter(islem=ters)),
                         [("100001", "ALACAK"), ("100002", "BORC")])

    def test_yatirma_ters_kaydi_kasaya_geri_yazar(self):
        y = self.islem("YATIRMA", "250.50")
        self.assertEqual(self.yenile(self.kasa), Decimal("10000250.50"))
        self.onayla(self.talep(y, "CIFT_ISLEM"), self.c1, self.c2)
        self.assertEqual((self.yenile(self.ali), self.yenile(self.kasa)), (Decimal("1000000.00"), Decimal("10000000.00")))
        self.assertTrue(ledger.mutabakat()["saglam"])

    @override_settings(ELLE_TERS_KAYIT_BUYUK_TUTAR=Decimal("300"))
    def test_buyuk_tutar_uc_onay_ister(self):
        self.assertEqual(self.talep(self.havale("299")).gereken_onay, 2)
        t = self.talep(self.islem("HAVALE", "300", hedef_hesap_no="100002"))
        self.assertEqual(t.gereken_onay, 3)
        t = self.onayla(t, self.c1, self.c2)
        self.assertEqual(t.durum, "BEKLIYOR")
        self.assertEqual(self.onayla(t, self.c3).durum, "UYGULANDI")

    def test_talep_eden_kendi_talebini_onaylayamaz(self):
        t = self.talep(self.havale())
        with self.assertRaises(yonetim_talepleri.YonetimHatasi):
            yonetim_talepleri.oy_ver(t.id, self.maker, "ONAY")

    def test_uygun_olmayan_islemler_talep_acilamaz(self):
        cekme = self.islem("CEKME", "1000")
        for islem in (cekme,):
            with self.assertRaises(yonetim_talepleri.YonetimHatasi) as h:
                self.talep(islem)
            self.assertEqual(h.exception.kod, "tur")
        basarisiz = self.havale()
        Islem.objects.filter(pk=basarisiz.pk).update(durum="BASARISIZ")
        with self.assertRaises(yonetim_talepleri.YonetimHatasi):
            self.talep(Islem.objects.get(pk=basarisiz.pk))

    def test_gecersiz_neden_ve_kisa_gerekce_reddedilir(self):
        h = self.havale()
        with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
            self.talep(h, "CANIM_ISTEDI")
        self.assertEqual(e.exception.kod, "gecersiz")
        with self.assertRaises(yonetim_talepleri.YonetimHatasi):
            yonetim_talepleri.talep_olustur(self.maker, "ELLE_TERS_KAYIT", {"islem_id": h.id, "neden": "HATALI_ISLEM"}, "kısa")

    def test_zaten_ters_kaydedilmis_ve_ayni_anda_iki_talep(self):
        h = self.havale()
        t = self.talep(h)
        with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
            self.talep(h)                                                      # bekleyen talep varken ikincisi
        self.assertEqual(e.exception.kod, "cakisan")
        self.onayla(t, self.c1, self.c2)
        with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
            self.talep(h)                                                      # artık ters kaydedilmiş
        self.assertEqual(e.exception.kod, "zaten")

    def test_hedefte_para_harcanmissa_ters_kayit_uygulanmaz_bakiye_negatife_dusmez(self):
        h = self.havale("400")
        t = self.talep(h)
        t = self.onayla(t, self.c1)
        self.zeynep.refresh_from_db()
        type(self.zeynep).objects.filter(pk=self.zeynep.pk).update(bakiye=Decimal("100.00"))   # hedef parayı harcamış
        t = self.onayla(t, self.c2)
        self.assertEqual(t.durum, "BASARISIZ")
        self.assertEqual(self.yenile(self.ali), Decimal("999600.00"))
        self.assertFalse(Islem.objects.filter(ters_islem=h).exists())
        self.assertIn("yeterli bakiye yok", LogKaydi.objects.filter(olay_turu="yonetim_talebi_uygulanamadi").get().veri)

    def test_zincir_kaydi_manuel_ve_onaylayanlari_yazar(self):
        h = self.havale()
        t = self.onayla(self.talep(h), self.c1, self.c2)
        olay = json.loads(LogKaydi.objects.filter(olay_turu="ters_kayit").get().veri)
        self.assertEqual((olay["manuel"], olay["orijinal_islem_id"], olay["neden"], olay["talep_id"]), (True, h.id, "HATALI_ISLEM", t.id))
        self.assertEqual(olay["onaylayanlar"], "yonetim_onay1,yonetim_onay2")
        self.assertEqual(olay["yapan"], f"talep#{t.id}:yonetim_talep")

    def test_tersi_alinmis_islemin_dekontu_ve_ekstre_tutarli(self):
        h = self.havale("400")
        self.onayla(self.talep(h), self.c1, self.c2)
        ters = Islem.objects.get(ters_islem=h)
        d = dekont.olustur(ters)
        self.assertEqual((d["tur"], d["ters_edilen_islem_id"], d["zincir"]["olay"]), ("TERS_KAYIT", h.id, "ters_kayit"))
        self.assertTrue(dekont.dogrula(d)["gecerli"])
        import datetime
        from django.utils import timezone
        e = ekstre.olustur(self.ali, timezone.localdate() - datetime.timedelta(days=1), timezone.localdate())
        self.assertEqual((e["kapanis_bakiyesi"], e["tutarli"]), ("1000000.00", True))

    def test_bildirim_manuel_ters_kayit_metniyle_gider(self):
        self.onayla(self.talep(self.havale()), self.c1, self.c2)
        metinler = [b.metin for b in Bildirim.objects.filter(olay="ters_kayit")]
        self.assertTrue(metinler)
        self.assertTrue(all("dört göz onayıyla elle ters kaydedildi" in m for m in metinler))

    def test_mutabakat_sahte_ters_kaydi_yakalar(self):
        h = self.havale("400")
        self.onayla(self.talep(h), self.c1, self.c2)
        self.assertTrue(ledger.mutabakat()["saglam"])
        Islem.objects.filter(ters_islem=h).update(ters_neden="KENDI_ISTEGIM")          # tanınmayan neden
        self.assertTrue(ledger.mutabakat()["tutarsiz_ters_kayitlar"])
        Islem.objects.filter(ters_islem=h).update(ters_neden="HATALI_ISLEM", tutar=Decimal("5.00"))
        self.assertTrue(ledger.mutabakat()["tutarsiz_ters_kayitlar"])

    def test_cekme_ters_kayitlari_eskisi_gibi_dogrulanir_ve_kurcalama_yakalanir(self):
        r = services.islem_baslat(self.giris(), "CEKME", "1000")
        services.teslim_bildir(r["islem_id"], "ALINMADI")
        self.assertTrue(ledger.mutabakat()["saglam"])
        Islem.objects.filter(ters_islem_id=r["islem_id"]).update(tutar=Decimal("5.00"))       # tutarı kurcalanmış çekme ters kaydı
        self.assertTrue(ledger.mutabakat()["tutarsiz_ters_kayitlar"])

    def test_komut_dort_goz_talebi_acar_hicbir_sey_degistirmez(self):
        h = self.havale("400")
        cikti = io.StringIO()
        call_command("ters_kayit_talep", str(h.id), "--neden", "CIFT_ISLEM", "--talep-eden", "yonetim_talep", "--gerekce", GEREKCE, stdout=cikti)
        self.assertIn("Henüz hiçbir işlem yapılmadı", cikti.getvalue())
        self.assertEqual(YonetimTalebi.objects.get(tur="ELLE_TERS_KAYIT").durum, "BEKLIYOR")
        self.assertEqual(self.yenile(self.ali), Decimal("999600.00"))
        for arg in (["999999"], [str(h.id), "--talep-eden", "yok_boyle"]):
            with self.assertRaises(CommandError):
                call_command("ters_kayit_talep", *arg, "--neden", "CIFT_ISLEM", *(["--talep-eden", "yonetim_talep"] if "--talep-eden" not in arg else []),
                             "--gerekce", GEREKCE, stdout=io.StringIO())
