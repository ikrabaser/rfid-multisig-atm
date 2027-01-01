"""Ön provizyon (hold): kullanılabilir bakiye, onay bekleyen işlemlerin otomatik provizyonu, elle provizyon, tahsil ve
müşteri işlem SMS'i. Defter ve bakiye provizyonla DEĞİŞMEZ; yalnızca harcanabilir tutar düşer."""
import datetime
import io
import json
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from . import ledger, provizyon, services, sms
from .hashlog import zinciri_dogrula
from .models import Bildirim, Islem, LogKaydi, OnayTalebi, Provizyon
from .provizyon import ProvizyonHatasi
from .services import IslemHatasi
from .tests import AYSE, CEM, Yardimci

YAPAN = "Ayse Gorevli"
ACIKLAMA = "Otel on provizyonu"


def olaylar(ad):
    return [json.loads(k.veri) for k in LogKaydi.objects.filter(olay_turu=ad)]


@override_settings(MESAI_DISI_KURALI=False)
class OnayProvizyonuTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        self.token = self.giris()

    def bekleyen(self, tur="CEKME", tutar="60000"):
        r = services.islem_baslat(self.token, tur, tutar, "100002" if tur == "HAVALE" else None)
        self.assertEqual(r["durum"], "onay_bekliyor")
        return r

    def test_onay_bekleyen_islem_parayi_tutar_bakiye_ve_defter_degismez(self):
        r = self.bekleyen()
        p = Provizyon.objects.get()
        self.assertEqual((p.tur, p.durum, p.tutar, p.islem_id), ("ONAY_BEKLEYEN", "AKTIF", Decimal("60000.00"), r["islem_id"]))
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("940000.00"))
        self.assertEqual(services.bakiye_sorgula(self.token), {"bakiye": "1000000.00", "kullanilabilir": "940000.00"})
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertEqual(olaylar("provizyon_acildi")[0]["islem_id"], r["islem_id"])

    def test_tutulan_para_baska_islemde_harcanamaz(self):
        self.bekleyen("CEKME", "600000")
        with self.assertRaises(IslemHatasi) as e:
            services.islem_baslat(self.token, "HAVALE", "500000", "100002")          # bakiye yeter, kullanılabilir yetmez
        self.assertEqual(e.exception.kod, "bakiye")
        services.islem_baslat(self.token, "HAVALE", "1000", "100002")                  # kalan 400.000'den serbest
        self.assertEqual(self.yenile(self.zeynep), Decimal("251000.00"))

    def test_onaylaninca_provizyon_kapanir_ve_bakiye_duser(self):
        r = self.bekleyen()
        services.onay_karar(r["talep_id"], *AYSE, "ONAY")
        self.assertEqual(Provizyon.objects.get().durum, "AKTIF")                      # eksik onay: hâlâ tutuyor
        services.onay_karar(r["talep_id"], *CEM, "ONAY")
        p = Provizyon.objects.get()
        self.assertEqual((p.durum, p.tahsil_tutari), ("TAHSIL", Decimal("60000.00")))
        self.assertEqual(self.yenile(self.ali), Decimal("940000.00"))
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("940000.00"))     # iki kez düşmez
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertEqual(olaylar("provizyon_islem_uygulandi")[0]["islem_id"], r["islem_id"])

    def test_red_provizyonu_serbest_birakir(self):
        r = self.bekleyen("HAVALE", "60000")
        services.onay_karar(r["talep_id"], *CEM, "RED")
        self.assertEqual(Provizyon.objects.get().durum, "SERBEST")
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("1000000.00"))
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))

    def test_suresi_dolan_talep_provizyonu_kapatir(self):
        r = self.bekleyen()
        OnayTalebi.objects.filter(id=r["talep_id"]).update(son_tarih=timezone.now() - datetime.timedelta(seconds=5))
        services.suresi_dolanlari_kapat()
        self.assertEqual(Provizyon.objects.get().durum, "SURESI_DOLDU")
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("1000000.00"))

    def test_uygulama_aninda_yetmeyen_bakiye_provizyonu_serbest_birakir(self):
        r = self.bekleyen("CEKME", "60000")
        type(self.ali).objects.filter(pk=self.ali.pk).update(bakiye=Decimal("100.00"))   # arada bakiye eridi (ör. elle düzeltme)
        services.onay_karar(r["talep_id"], *AYSE, "ONAY")
        services.onay_karar(r["talep_id"], *CEM, "ONAY")
        self.assertEqual(Islem.objects.get(id=r["islem_id"]).durum, "BASARISIZ")
        self.assertEqual(Provizyon.objects.get().durum, "SERBEST")

    def test_bir_islemin_tek_onay_provizyonu_olur(self):
        r = self.bekleyen()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Provizyon.objects.create(hesap=self.ali, tutar=Decimal("1.00"), tur="ONAY_BEKLEYEN", islem_id=r["islem_id"])

    def test_onay_provizyonu_elle_kapatilamaz(self):
        self.bekleyen()
        pid = Provizyon.objects.get().id
        for fonk in (lambda: provizyon.serbest_birak(pid, YAPAN, "elle kapatma denemesi"),
                     lambda: provizyon.tahsil(pid, "100002", None, YAPAN)):
            with self.assertRaises(ProvizyonHatasi) as e:
                fonk()
            self.assertEqual(e.exception.kod, "tur")


@override_settings(MESAI_DISI_KURALI=False)
class ElleProvizyonTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        self.token = self.giris()

    def ac(self, tutar="2500", **ek):
        return provizyon.ac("100001", tutar, YAPAN, ACIKLAMA, **ek)

    def test_acilinca_kullanilabilir_duser_bakiye_ayni_kalir(self):
        p = self.ac("2500")
        self.assertEqual((p.tur, p.durum, p.yapan), ("MANUEL", "AKTIF", YAPAN))
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("997500.00"))
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertTrue(zinciri_dogrula()["saglam"])
        olay = olaylar("provizyon_acildi")[0]
        self.assertEqual((olay["yapan"], olay["hesap_no"], olay["tutar"]), (YAPAN, "100001", "2500.00"))
        self.assertAlmostEqual((p.son_tarih - timezone.now()).total_seconds(), 7 * 86400, delta=60)

    def test_ayrilan_tutar_cekme_havale_icin_harcanamaz(self):
        self.ac("999500")
        for tur, hedef in (("CEKME", None), ("HAVALE", "100002")):
            with self.assertRaises(IslemHatasi) as e:
                services.islem_baslat(self.token, tur, "600", hedef)
            self.assertEqual(e.exception.kod, "bakiye")
        services.islem_baslat(self.token, "CEKME", "500")                              # kalan 500 harcanabilir
        services.islem_baslat(self.token, "YATIRMA", "100")                            # yatırma etkilenmez

    def test_kullanilabilirden_fazla_ayrilamaz(self):
        self.ac("900000")
        with self.assertRaises(ProvizyonHatasi) as e:
            self.ac("100001")
        self.assertEqual(e.exception.kod, "bakiye")
        self.assertEqual(Provizyon.objects.count(), 1)
        self.assertTrue(olaylar("provizyon_reddi_bakiye"))                              # red zincire yazıldı

    def test_gecersiz_girdiler(self):
        for args, kod in ((("100001", "0", YAPAN, ACIKLAMA), "tutar"), (("100001", "-5", YAPAN, ACIKLAMA), "tutar"),
                          (("100001", "10", "", ACIKLAMA), "yapan"), (("100001", "10", YAPAN, "kısa"), "aciklama"),
                          (("999999", "10", YAPAN, ACIKLAMA), "hesap"), (("900000", "10", YAPAN, ACIKLAMA), "hesap")):   # kasa hesabı
            with self.assertRaises(ProvizyonHatasi) as e:
                provizyon.ac(*args)
            self.assertEqual(e.exception.kod, kod, args)
        for gun in (0, 91):
            with self.assertRaises(ProvizyonHatasi) as e:
                self.ac(gun=gun)
            self.assertEqual(e.exception.kod, "sure")

    def test_tam_tahsil_havale_yazar(self):
        p = self.ac("2500")
        p, h = provizyon.tahsil(p.id, "100002", None, YAPAN)
        self.assertEqual((p.durum, p.tahsil_tutari, p.tahsil_islem_id), ("TAHSIL", Decimal("2500.00"), h.id))
        self.assertEqual((h.tur, h.durum, h.tutar, h.baslatan_uid), ("HAVALE", "UYGULANDI", Decimal("2500.00"), "PROVIZYON"))
        self.assertEqual((self.yenile(self.ali), self.yenile(self.zeynep)), (Decimal("997500.00"), Decimal("252500.00")))
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("997500.00"))
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertEqual(olaylar("provizyon_tahsil")[0]["islem_id"], h.id)

    def test_kismi_tahsil_kalani_serbest_birakir(self):
        p = self.ac("2500")
        p, h = provizyon.tahsil(p.id, "100002", "2100", YAPAN)
        self.assertEqual((h.tutar, p.tahsil_tutari), (Decimal("2100.00"), Decimal("2100.00")))
        self.yenile(self.ali)
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("997900.00"))     # 400 TL serbest kaldı
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_tahsil_hatalari_provizyonu_kapatmaz(self):
        p = self.ac("2500")
        for hedef, tutar, kod in (("100002", "2500.01", "tutar"), ("100002", "0", "tutar"), ("100001", None, "hedef"),
                                  ("999999", None, "hedef"), ("900000", None, "hedef")):
            with self.assertRaises(ProvizyonHatasi) as e:
                provizyon.tahsil(p.id, hedef, tutar, YAPAN)
            self.assertEqual(e.exception.kod, kod, (hedef, tutar))
        self.assertEqual(Provizyon.objects.get().durum, "AKTIF")
        self.assertFalse(Islem.objects.filter(baslatan_uid="PROVIZYON").exists())

    def test_tahsil_digger_provizyonlari_korur(self):
        a, b = self.ac("500000"), self.ac("400000")
        provizyon.tahsil(a.id, "100002", None, YAPAN)
        self.yenile(self.ali)
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("100000.00"))      # 1.000.000 - 500.000 (havale) - 400.000 (b)
        with self.assertRaises(IslemHatasi):
            services.islem_baslat(self.token, "HAVALE", "100001", "100002")

    def test_kapali_provizyon_tekrar_kapatilamaz(self):
        p = self.ac()
        provizyon.serbest_birak(p.id, YAPAN, "Rezervasyon iptal edildi")
        self.assertEqual(provizyon.kullanilabilir(self.ali), Decimal("1000000.00"))
        for fonk in (lambda: provizyon.serbest_birak(p.id, YAPAN, "ikinci deneme yok"),
                     lambda: provizyon.tahsil(p.id, "100002", None, YAPAN)):
            with self.assertRaises(ProvizyonHatasi) as e:
                fonk()
            self.assertEqual(e.exception.kod, "kapali")
        self.assertEqual(olaylar("provizyon_serbest")[0]["neden"], "Rezervasyon iptal edildi")

    def test_serbest_birakma_neden_ister(self):
        p = self.ac()
        with self.assertRaises(ProvizyonHatasi):
            provizyon.serbest_birak(p.id, YAPAN, "yok")
        with self.assertRaises(ProvizyonHatasi) as e:
            provizyon.serbest_birak(9999, YAPAN, "olmayan provizyon")
        self.assertEqual(e.exception.kod, "yok")

    def test_suresi_dolan_elle_provizyon_kapanir(self):
        p, eski = self.ac(gun=1), self.ac("100")
        Provizyon.objects.filter(id=eski.id).update(son_tarih=timezone.now() - datetime.timedelta(minutes=1))
        self.assertEqual(provizyon.suresi_dolanlari_kapat(), 1)
        self.assertEqual((Provizyon.objects.get(id=eski.id).durum, Provizyon.objects.get(id=p.id).durum), ("SURESI_DOLDU", "AKTIF"))
        self.assertEqual(provizyon.suresi_dolanlari_kapat(), 0)
        Provizyon.objects.filter(id=p.id).update(son_tarih=timezone.now() - datetime.timedelta(minutes=1))
        services.suresi_dolanlari_kapat()                                              # periyodik iş de kapatır
        self.assertEqual(Provizyon.objects.get(id=p.id).durum, "SURESI_DOLDU")
        self.assertTrue(olaylar("provizyon_suresi_doldu"))


@override_settings(MESAI_DISI_KURALI=False)
class IslemSmsTestleri(Yardimci, TestCase):
    ALI, ZEYNEP = "+905551000001", "+905551000002"

    def setUp(self):
        self.hazirla()
        self.token = self.giris()
        sms.BellekSmsSaglayici.gelen.clear()

    def gelen(self, telefon):
        return [m for t, m in sms.BellekSmsSaglayici.gelen if t == telefon]

    def test_cekme_hesap_sahibine_maskeli_no_ve_kullanilabilir_bakiye_ile_gider(self):
        services.islem_baslat(self.token, "CEKME", "1000")
        m, = self.gelen(self.ALI)
        self.assertIn("10**01", m)
        self.assertNotIn("100001", m)
        self.assertIn("1.000,00 TL çekildi", m)
        self.assertIn("Kullanılabilir bakiye: 999.000,00 TL", m)
        self.assertEqual(self.gelen(self.ZEYNEP), [])
        b = Bildirim.objects.get(olay="islem_sms")
        self.assertEqual((b.kanal, b.adres), ("SMS", self.ALI))

    def test_havale_hem_gondericiye_hem_aliciya_gider(self):
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        self.assertIn("havale yapıldı", self.gelen(self.ALI)[0])
        self.assertIn("10**02", self.gelen(self.ALI)[0])
        self.assertIn("havale geldi", self.gelen(self.ZEYNEP)[0])
        self.assertIn("Kullanılabilir bakiye: 250.400,00 TL", self.gelen(self.ZEYNEP)[0])

    def test_yatirma_sms(self):
        services.islem_baslat(self.token, "YATIRMA", "250")
        self.assertIn("250,00 TL yatırıldı", self.gelen(self.ALI)[0])

    def test_kullanilabilir_bakiye_provizyonu_yansitir(self):
        provizyon.ac("100001", "5000", YAPAN, ACIKLAMA)
        self.assertIn("Kullanılabilir bakiye: 995.000,00 TL", self.gelen(self.ALI)[0])      # provizyon SMS'i
        sms.BellekSmsSaglayici.gelen.clear()
        services.islem_baslat(self.token, "CEKME", "1000")
        self.assertIn("Kullanılabilir bakiye: 994.000,00 TL", self.gelen(self.ALI)[0])

    def test_onay_bekleyen_islem_onaylaninca_sms_gider_beklerken_gitmez(self):
        r = services.islem_baslat(self.token, "CEKME", "60000")
        self.assertEqual(self.gelen(self.ALI), [])
        services.onay_karar(r["talep_id"], *AYSE, "ONAY")
        self.assertEqual(self.gelen(self.ALI), [])
        services.onay_karar(r["talep_id"], *CEM, "ONAY")
        self.assertEqual(len(self.gelen(self.ALI)), 1)
        self.assertIn("60.000,00 TL çekildi", self.gelen(self.ALI)[0])

    def test_reddedilen_ve_basarisiz_islemde_sms_yok(self):
        r = services.islem_baslat(self.token, "CEKME", "60000")
        services.onay_karar(r["talep_id"], *CEM, "RED")
        with self.assertRaises(IslemHatasi):
            services.islem_baslat(self.token, "CEKME", "9999999")
        self.assertEqual(self.gelen(self.ALI), [])

    @override_settings(ISLEM_SMS_ESIGI=Decimal("500"))
    def test_esigin_altindaki_islemlerde_sms_yok(self):
        services.islem_baslat(self.token, "CEKME", "490")
        self.assertEqual(self.gelen(self.ALI), [])
        services.islem_baslat(self.token, "CEKME", "500")
        self.assertEqual(len(self.gelen(self.ALI)), 1)

    @override_settings(ISLEM_SMS_ACIK=False)
    def test_ayar_kapaliysa_sms_yok(self):
        services.islem_baslat(self.token, "CEKME", "1000")
        self.assertEqual(sms.BellekSmsSaglayici.gelen, [])
        self.assertFalse(Bildirim.objects.filter(olay="islem_sms").exists())

    def test_telefonsuz_musteri_ya_da_sms_hatasi_islemi_bozmaz(self):
        type(self.ali.musteri).objects.filter(pk=self.ali.musteri_id).update(telefon="")
        r = services.islem_baslat(self.token, "CEKME", "1000")
        self.assertEqual(r["durum"], "uygulandi")
        self.assertEqual(self.gelen(self.ALI), [])
        type(self.ali.musteri).objects.filter(pk=self.ali.musteri_id).update(telefon=self.ALI)

        def bozuk(telefon, metin):
            raise RuntimeError("sağlayıcı çöktü")
        from unittest import mock
        with mock.patch.object(sms.BellekSmsSaglayici, "gonder", side_effect=bozuk), self.assertLogs("banka.bildirim", "ERROR"):
            r = services.islem_baslat(self.token, "CEKME", "1000")
        self.assertEqual(r["durum"], "uygulandi")
        self.assertEqual(self.yenile(self.ali), Decimal("998000.00"))

    def test_sms_metninde_pin_ya_da_kart_uid_yok(self):
        services.islem_baslat(self.token, "HAVALE", "400", "100002")
        for _, m in sms.BellekSmsSaglayici.gelen:
            self.assertNotIn("a0a0a001", m)
            self.assertNotIn("1234", m)


@override_settings(MESAI_DISI_KURALI=False)
class ProvizyonKomutuTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()

    def calistir(self, *args):
        cikti = io.StringIO()
        call_command("provizyon", *args, stdout=cikti)
        return cikti.getvalue()

    def test_ac_liste_tahsil_serbest_dongusu(self):
        c = self.calistir("ac", "100001", "2500", "--yapan", YAPAN, "--aciklama", ACIKLAMA, "--gun", "3")
        self.assertIn("Provizyon #1 açıldı", c)
        self.assertIn("Kullanılabilir bakiye: 997500.00", c)
        liste = self.calistir("liste", "--hesap", "100001")
        self.assertIn(ACIKLAMA, liste)
        self.assertIn("bakiye 1000000.00, provizyon 2500.00, kullanılabilir 997500.00", liste)
        self.assertIn("tahsil edildi", self.calistir("tahsil", "1", "--hedef", "100002", "--tutar", "2000", "--yapan", YAPAN))
        self.assertEqual(self.yenile(self.zeynep), Decimal("252000.00"))
        self.assertIn("Provizyon yok", self.calistir("liste"))                              # aktif yok
        self.assertIn("[Tahsil edildi]", self.calistir("liste", "--hepsi"))
        self.calistir("ac", "100001", "100", "--yapan", YAPAN, "--aciklama", ACIKLAMA)
        self.assertIn("serbest bırakıldı", self.calistir("serbest", "2", "--yapan", YAPAN, "--neden", "Rezervasyon iptal"))

    def test_hatalar_komut_hatasi_olur(self):
        for args in (("ac",), ("ac", "100001", "10"), ("ac", "100001", "10", "--yapan", YAPAN, "--aciklama", "kısa"),
                     ("ac", "100001", "99999999", "--yapan", YAPAN, "--aciklama", ACIKLAMA), ("tahsil", "1"),
                     ("tahsil", "abc", "--hedef", "100002", "--yapan", YAPAN), ("serbest", "77", "--yapan", YAPAN, "--neden", "olmayan kayıt")):
            with self.assertRaises(CommandError, msg=args):
                self.calistir(*args)
