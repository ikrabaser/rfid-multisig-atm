"""İtiraz (dispute) vakası: açma kuralları, inceleme, ret, dört göz kabul (havale/yatırma ve belirsiz nakit), talep düşerse geri dönüş,
SMS, kart blokajı, geciken vakalar, komut ve zincir."""
import datetime
import io
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from . import itiraz, ledger, services, sms, yonetim_talepleri
from .hashlog import zinciri_dogrula
from .itiraz import ItirazHatasi
from .models import Bildirim, Hesap, Islem, Itiraz, Kart, LogKaydi, YonetimTalebi
from .tests import NakitYardimci

ALI_TEL = "+905551000001"
ANLATIM = "Bu havaleyi ben yapmadım, tanımıyorum"


def olaylar(ad):
    return [json.loads(k.veri) for k in LogKaydi.objects.filter(olay_turu=ad)]


@override_settings(MESAI_DISI_KURALI=False)
class ItirazTestleri(NakitYardimci, TestCase):
    def setUp(self):
        self.hazirla()
        U = get_user_model()
        self.maker = U.objects.get(username="yonetim_talep")
        self.c1, self.c2, self.c3 = (U.objects.get(username=f"yonetim_onay{i}") for i in (1, 2, 3))

    def havale(self, tutar="400"):
        return Islem.objects.get(id=services.islem_baslat(self.giris(), "HAVALE", tutar, hedef_hesap_no="100002")["islem_id"])

    def ac(self, islem=None, neden="YETKISIZ", **ek):
        islem = islem or self.havale()
        return itiraz.ac(islem.id, neden, ANLATIM, "Ali (telefon)", **ek)

    def incelemede(self, islem=None):
        v = self.ac(islem)
        return itiraz.incele(v.id, "Deniz Analist", "Kayıtlar istendi")

    def onayla(self, t, *kullanicilar):
        for k in kullanicilar:
            t = yonetim_talepleri.oy_ver(t.id, k, "ONAY")
        return t

    def sms_ali(self):
        return [m for t, m in sms.BellekSmsSaglayici.gelen if t == ALI_TEL]

    # ---------------------------------------------------------------- açma

    def test_acilis_vaka_no_sms_zincir_ve_hedef_tarih(self):
        h = self.havale()
        sms.BellekSmsSaglayici.gelen.clear()
        v = itiraz.ac(h.id, "yetkisiz", ANLATIM, "Ali (telefon)")
        self.assertEqual((v.durum, v.neden, v.islem_id, v.hesap_id, v.no), ("ACIK", "YETKISIZ", h.id, h.hesap_id, f"IT-{v.id:06d}"))
        self.assertAlmostEqual((v.son_tarih - timezone.now()).days, 29, delta=1)          # ITIRAZ_SLA_GUN = 30
        mesaj, = self.sms_ali()
        self.assertIn(v.no, mesaj)
        self.assertIn("itirazınız alındı", mesaj)
        self.assertNotIn("tanımıyorum", mesaj)                                              # müşterinin anlatımı SMS'e girmez
        o = olaylar("itiraz_acildi")[0]
        self.assertEqual((o["itiraz_id"], o["islem_id"], o["neden"], o["tutar"]), (v.id, h.id, "YETKISIZ", "400.00"))
        self.assertTrue(zinciri_dogrula()["saglam"])
        self.assertTrue(Bildirim.objects.filter(olay="itiraz_acildi").exists())             # yetkililere bilgi

    def test_acma_kurallari(self):
        h = self.havale()
        for hata, kod, args in (
            ("neden", "neden", (h.id, "BILMEM", ANLATIM, "Ali")),
            ("kısa açıklama", "alan", (h.id, "YETKISIZ", "kısa", "Ali")),
            ("açan yok", "alan", (h.id, "YETKISIZ", ANLATIM, " ")),
            ("işlem yok", "islem", (999999, "YETKISIZ", ANLATIM, "Ali")),
        ):
            with self.assertRaises(ItirazHatasi, msg=hata) as e:
                itiraz.ac(*args)
            self.assertEqual(e.exception.kod, kod, hata)
        self.assertFalse(Itiraz.objects.exists())

    def test_yalniz_uygulanmis_para_islemine_itiraz_edilir(self):
        bekleyen = Islem.objects.get(id=services.islem_baslat(self.giris(), "CEKME", "60000")["islem_id"])   # onay bekliyor
        with self.assertRaises(ItirazHatasi) as e:
            itiraz.ac(bekleyen.id, "YETKISIZ", ANLATIM, "Ali")
        self.assertEqual(e.exception.kod, "islem")

    def test_ayni_islem_icin_tek_acik_vaka_ve_kapaninca_yenisi_acilabilir(self):
        h = self.havale()
        v = self.ac(h)
        with self.assertRaises(ItirazHatasi) as e:
            self.ac(h)
        self.assertEqual(e.exception.kod, "acik_vaka")
        with self.assertRaises(IntegrityError), transaction.atomic():                       # veritabanı da engeller
            Itiraz.objects.create(islem=h, hesap=h.hesap, neden="DIGER", aciklama="x" * 12, acan="a", son_tarih=timezone.now())
        itiraz.iptal(v.id, "Ayse Gorevli", "Müşteri vazgeçti")
        self.assertEqual(self.ac(h).durum, "ACIK")

    def test_itiraz_suresi_gecmis_ya_da_zaten_ters_kayitli_islem_kabul_edilmez(self):
        h = self.havale()
        Islem.objects.filter(id=h.id).update(tamamlanma=timezone.now() - datetime.timedelta(days=121))
        with self.assertRaises(ItirazHatasi) as e:
            self.ac(h)
        self.assertEqual(e.exception.kod, "sure")
        Islem.objects.filter(id=h.id).update(tamamlanma=timezone.now())
        r = services.islem_baslat(self.giris(), "CEKME", "100")
        services.teslim_bildir(r["islem_id"], "ARIZA")                                       # para verilmedi: zaten iade edildi
        with self.assertRaises(ItirazHatasi) as e:
            itiraz.ac(r["islem_id"], "PARA_VERILMEDI", ANLATIM, "Ali")
        self.assertEqual(e.exception.kod, "ters")

    # ---------------------------------------------------------------- inceleme ve ret

    def test_inceleme_analisti_yazar_not_eklenir_ve_karar_oncesi_inceleme_sart(self):
        v = self.ac()
        with self.assertRaises(ItirazHatasi) as e:
            itiraz.karar(v.id, "Deniz Analist", "RED", "Kayıtlar müşteriyi doğrulamıyor")
        self.assertEqual(e.exception.kod, "durum")
        v = itiraz.incele(v.id, "Deniz Analist", "Kayıtlar istendi")
        self.assertEqual((v.durum, v.analist), ("INCELEMEDE", "Deniz Analist"))
        self.assertIsNotNone(v.inceleme_zamani)
        v = itiraz.incele(v.id, "Cem Analist", "Terminal kaydı geldi")
        self.assertEqual(v.analist, "Deniz Analist")                                          # vakayı ilk alan kalır
        self.assertIn("Cem Analist: Terminal kaydı geldi", v.inceleme_notu)
        self.assertEqual([o["durum"] for o in olaylar("itiraz_incelemede")], ["INCELEMEDE"])
        self.assertEqual(len(olaylar("itiraz_notu")), 1)

    def test_ret_gerekceli_kapanir_para_oynamaz_musteriye_sms_gider(self):
        v = self.incelemede()
        bakiye = self.yenile(self.ali)
        sms.BellekSmsSaglayici.gelen.clear()
        v, talep = itiraz.karar(v.id, "Deniz Analist", "RED", "İşlem müşterinin kendi kartı ve PIN'iyle yapılmış")
        self.assertEqual((v.durum, talep, v.karar_veren), ("RED", None, "Deniz Analist"))
        self.assertIsNotNone(v.kapanma)
        self.assertEqual(self.yenile(self.ali), bakiye)
        self.assertIn("reddedildi", self.sms_ali()[0])
        self.assertNotIn("kendi kartı", self.sms_ali()[0])                                    # gerekçe SMS'e girmez
        self.assertEqual(olaylar("itiraz_reddedildi")[0]["analist"], "Deniz Analist")
        with self.assertRaises(ItirazHatasi):
            itiraz.karar(v.id, "Deniz Analist", "RED", "Tekrar karar verilemez")
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_gerekcesiz_ya_da_gecersiz_karar_reddedilir(self):
        v = self.incelemede()
        for sonuc, gerekce, kod in (("RED", "kısa", "alan"), ("BILMEM", "Yeterince uzun gerekçe", "sonuc")):
            with self.assertRaises(ItirazHatasi) as e:
                itiraz.karar(v.id, "Deniz Analist", sonuc, gerekce)
            self.assertEqual(e.exception.kod, kod)
        self.assertEqual(Itiraz.objects.get(id=v.id).durum, "INCELEMEDE")

    # ---------------------------------------------------------------- kabul (dört göz iade)

    def test_kabul_havaleyi_dort_goz_onayiyla_iade_eder_vaka_ancak_sonra_kabul_olur(self):
        h = self.havale("400")
        v = self.incelemede(h)
        sms.BellekSmsSaglayici.gelen.clear()
        v, talep = itiraz.karar(v.id, "Deniz Analist", "KABUL", "Kayıtlar müşteriyi doğruluyor", self.maker)
        self.assertEqual((v.durum, v.talep_id, talep.tur, talep.gereken_onay, talep.hedef), ("TERS_BEKLIYOR", talep.id, "ELLE_TERS_KAYIT", 2, f"ters_kayit:{h.id}"))
        self.assertIn(v.no, talep.gerekce)
        self.assertEqual(json.loads(talep.veri)["neden"], "MUSTERI_ITIRAZI")
        self.assertEqual((self.yenile(self.ali), self.yenile(self.zeynep)), (Decimal("999600.00"), Decimal("250400.00")))   # henüz para oynamadı
        self.assertEqual(self.sms_ali(), [])                                                   # sonuç bilinmeden SMS yok
        self.onayla(talep, self.c1)
        self.assertEqual(Itiraz.objects.get(id=v.id).durum, "TERS_BEKLIYOR")
        self.onayla(talep, self.c2)
        v = Itiraz.objects.get(id=v.id)
        ters = Islem.objects.get(ters_islem=h)
        self.assertEqual((v.durum, v.ters_islem_id), ("KABUL", ters.id))
        self.assertEqual((self.yenile(self.ali), self.yenile(self.zeynep)), (Decimal("1000000.00"), Decimal("250000.00")))
        self.assertTrue(any("kabul edildi" in m and v.no in m for m in self.sms_ali()))
        o = olaylar("itiraz_kapandi")[0]
        self.assertEqual((o["sonuc"], o["ters_islem_id"], o["tutar"]), ("KABUL", ters.id, "400.00"))
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertTrue(zinciri_dogrula()["saglam"])

    def test_kabul_icin_yonetim_kullanicisi_sart_ve_talep_acilamazsa_vaka_degismez(self):
        v = self.incelemede()
        with self.assertRaises(ItirazHatasi) as e:
            itiraz.karar(v.id, "Deniz Analist", "KABUL", "Kayıtlar müşteriyi doğruluyor")
        self.assertEqual(e.exception.kod, "kullanici")
        self.assertEqual(Itiraz.objects.get(id=v.id).durum, "INCELEMEDE")
        self.assertFalse(Itiraz.objects.get(id=v.id).talep_id)

    def test_iade_talebi_reddedilirse_vaka_incelemeye_doner_ve_yeniden_karar_verilir(self):
        v = self.incelemede()
        v, talep = itiraz.karar(v.id, "Deniz Analist", "KABUL", "Kayıtlar müşteriyi doğruluyor", self.maker)
        yonetim_talepleri.oy_ver(talep.id, self.c1, "RED")
        v = Itiraz.objects.get(id=v.id)
        self.assertEqual((v.durum, v.talep_id), ("INCELEMEDE", None))
        self.assertIn(f"Talep #{talep.id}", v.inceleme_notu)
        self.assertEqual(olaylar("itiraz_iade_sonuclanmadi")[0]["talep_durumu"], "REDDEDILDI")
        self.assertTrue(Bildirim.objects.filter(olay="itiraz_iade_sorunu").exists())
        v, _ = itiraz.karar(v.id, "Deniz Analist", "RED", "İkinci incelemede kayıtlar yetersiz")
        self.assertEqual(v.durum, "RED")

    def test_karsi_hesapta_para_harcanmissa_iade_uygulanamaz_vaka_incelemeye_doner(self):
        h = self.havale("400")
        v = self.incelemede(h)
        v, talep = itiraz.karar(v.id, "Deniz Analist", "KABUL", "Kayıtlar müşteriyi doğruluyor", self.maker)
        Hesap.objects.filter(hesap_no="100002").update(bakiye=Decimal("100.00"), acilis_bakiyesi=Decimal("100.00"))   # alıcı parayı harcadı
        yonetim_talepleri.oy_ver(talep.id, self.c1, "ONAY")
        t = yonetim_talepleri.oy_ver(talep.id, self.c2, "ONAY")
        self.assertEqual(t.durum, "BASARISIZ")
        v = Itiraz.objects.get(id=v.id)
        self.assertEqual((v.durum, v.ters_islem_id), ("INCELEMEDE", None))
        self.assertFalse(Islem.objects.filter(ters_islem=h).exists())

    def test_talep_sahibi_iade_talebini_geri_cekerse_vaka_incelemeye_doner(self):
        v = self.incelemede()
        v, talep = itiraz.karar(v.id, "Deniz Analist", "KABUL", "Kayıtlar müşteriyi doğruluyor", self.maker)
        yonetim_talepleri.iptal(talep.id, self.maker)
        self.assertEqual(Itiraz.objects.get(id=v.id).durum, "INCELEMEDE")

    def test_iade_talebi_suresi_dolarsa_vaka_incelemeye_doner(self):
        v = self.incelemede()
        v, talep = itiraz.karar(v.id, "Deniz Analist", "KABUL", "Kayıtlar müşteriyi doğruluyor", self.maker)
        YonetimTalebi.objects.filter(id=talep.id).update(son_tarih=timezone.now() - datetime.timedelta(hours=1))
        yonetim_talepleri.suresi_dolanlari_kapat()
        self.assertEqual(Itiraz.objects.get(id=v.id).durum, "INCELEMEDE")

    def test_yatirma_itirazi_da_elle_ters_kayitla_iade_edilir(self):
        y = Islem.objects.get(id=services.islem_baslat(self.giris(), "YATIRMA", "500")["islem_id"])
        v = self.incelemede(y)
        v, talep = itiraz.karar(v.id, "Deniz Analist", "KABUL", "Makbuz ile tutar uyuşmuyor", self.maker)
        self.onayla(talep, self.c1, self.c2)
        self.assertEqual(Itiraz.objects.get(id=v.id).durum, "KABUL")
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))

    # ---------------------------------------------------------------- nakit çekme

    def test_belirsiz_nakit_cekme_itirazi_nakit_cozuyle_iade_edilir(self):
        r = self.belirsiz_cekim("2000")
        cekme = Islem.objects.get(id=r["islem_id"])
        v = itiraz.ac(cekme.id, "PARA_VERILMEDI", "ATM parayı vermedi, ekran hata verdi", "Ali (telefon)")
        itiraz.incele(v.id, "Deniz Analist", "Terminal kaydı ve kaset sayımı bakıldı")
        v, talep = itiraz.karar(v.id, "Deniz Analist", "KABUL", "Dağıtıcı kaydı para çıkmadığını gösteriyor", self.maker)
        self.assertEqual((talep.tur, talep.gereken_onay), ("NAKIT_COZ", 2))
        self.assertEqual(self.yenile(self.ali), Decimal("998000.00"))
        self.onayla(talep, self.c1, self.c2)
        v = Itiraz.objects.get(id=v.id)
        self.assertEqual((v.durum, self.yenile(self.ali)), ("KABUL", Decimal("1000000.00")))
        self.assertEqual(v.ters_islem.tur, "TERS_KAYIT")
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_sonuclanmis_nakit_cekme_itirazi_kabul_edilemez_yalniz_reddedilir(self):
        r = self.cek("1000")
        services.teslim_bildir(r["islem_id"], "ALINDI")
        v = itiraz.ac(r["islem_id"], "PARA_VERILMEDI", "Para eksik çıktı diyorum", "Ali (telefon)")
        itiraz.incele(v.id, "Deniz Analist", "Teslim kaydı: para alındı")
        with self.assertRaises(ItirazHatasi) as e:
            itiraz.karar(v.id, "Deniz Analist", "KABUL", "Müşteriye inanıyoruz", self.maker)
        self.assertEqual(e.exception.kod, "nakit")
        self.assertEqual(Itiraz.objects.get(id=v.id).durum, "INCELEMEDE")
        self.assertFalse(Itiraz.objects.get(id=v.id).talep_id)
        self.assertEqual(itiraz.karar(v.id, "Deniz Analist", "RED", "Teslim kaydı parayı alındı gösteriyor")[0].durum, "RED")

    # ---------------------------------------------------------------- iptal, kart, geciken

    def test_musteri_vazgecerse_vaka_iptal_olur_ve_sms_gider(self):
        v = self.ac()
        sms.BellekSmsSaglayici.gelen.clear()
        v = itiraz.iptal(v.id, "Ayse Gorevli", "Müşteri vazgeçti, işlemi hatırladı")
        self.assertEqual((v.durum, v.karar_veren), ("IPTAL", "Ayse Gorevli"))
        self.assertIn("kapatıldı", self.sms_ali()[0])
        with self.assertRaises(ItirazHatasi):
            itiraz.iptal(v.id, "Ayse Gorevli", "Tekrar iptal edilemez")

    def test_yetkisiz_islem_itirazinda_kart_gecici_bloke_edilebilir(self):
        diger = self.havale("100")
        v = self.ac(karti_blokele=True)
        k = Kart.objects.get(uid="a0a0a001")
        self.assertEqual((k.bloke, k.durum), (True, "GECICI_BLOKE"))
        self.assertIn(v.no, olaylar("kart_yasam_bloke")[0]["aciklama"])
        with self.assertRaises(ItirazHatasi) as e:
            self.ac(diger, neden="HATALI_TUTAR", karti_blokele=True)                      # yalnızca yetkisiz işlemde istenebilir
        self.assertEqual(e.exception.kod, "kart")
        self.assertFalse(Itiraz.objects.filter(islem=diger).exists())                      # vaka da açılmaz

    def test_geciken_vakalar_listelenir(self):
        v = self.ac()
        self.assertEqual(list(itiraz.gecikenler()), [])
        Itiraz.objects.filter(id=v.id).update(son_tarih=timezone.now() - datetime.timedelta(days=1))
        self.assertEqual([g.id for g in itiraz.gecikenler()], [v.id])
        itiraz.iptal(v.id, "Ayse Gorevli", "Müşteri vazgeçti")
        self.assertEqual(list(itiraz.gecikenler()), [])                                   # kapanan vaka gecikmiş sayılmaz

    # ---------------------------------------------------------------- komut

    def test_komut_akisi(self):
        h = self.havale("400")
        c = io.StringIO()
        call_command("itiraz", "ac", str(h.id), "--neden", "YETKISIZ", "--acan", "Ali (telefon)", "--aciklama", ANLATIM, stdout=c)
        self.assertIn("açıldı", c.getvalue())
        v = Itiraz.objects.get()
        call_command("itiraz", "incele", str(v.id), "--analist", "Deniz Analist", "--notu", "Kayıtlar istendi", stdout=io.StringIO())
        c = io.StringIO()
        call_command("itiraz", "karar", str(v.id), "--sonuc", "KABUL", "--analist", "Deniz Analist", "--gerekce", "Kayıtlar müşteriyi doğruluyor",
                     "--talep-eden", "yonetim_talep", stdout=c)
        self.assertIn("Henüz hiçbir para hareketi yok", c.getvalue())
        c = io.StringIO()
        call_command("itiraz", "liste", stdout=c)
        self.assertIn(f"{v.no} [Kabul edildi, ters kayıt onayı bekliyor]", c.getvalue())
        c = io.StringIO()
        call_command("itiraz", "gecikenler", stdout=c)
        self.assertIn("Geciken itiraz vakası yok", c.getvalue())

    def test_komut_hatalari(self):
        with self.assertRaises(CommandError):
            call_command("itiraz", "incele", stdout=io.StringIO())                        # vaka no yok
        with self.assertRaises(CommandError):
            call_command("itiraz", "ac", "999999", "--neden", "DIGER", "--acan", "Ali", "--aciklama", ANLATIM)
        with self.assertRaises(CommandError):
            call_command("itiraz", "karar", "1", "--sonuc", "KABUL", "--analist", "A", "--gerekce", "Yeterince uzun gerekçe", "--talep-eden", "yok")
