"""Kart yaşam döngüsü: kayıp/çalıntı/geçici blokaj, son kullanma, yenileme (dört göz), bloke bütünlüğü ve stand-in negatif listesi."""
import datetime
import io
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import bloke_butunlugu, kart_yasam, ledger, services, sms, standin, yonetim_talepleri
from .hashlog import zinciri_dogrula
from .kart_yasam import KartYasamHatasi
from .models import Bildirim, Kart, LogKaydi, Provizyon
from .services import IslemHatasi
from .test_standin import ALI, ANAHTAR, StandInSunucuYardimcisi
from .tests import Yardimci

GEREKCE = "Müşteri kartını kaybettiğini bildirdi"
ALI_TEL = "+905551000001"


def olaylar(ad):
    return [json.loads(k.veri) for k in LogKaydi.objects.filter(olay_turu=ad)]


@override_settings(MESAI_DISI_KURALI=False)
class KartYasamTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        U = get_user_model()
        self.maker = U.objects.get(username="yonetim_talep")
        self.c1, self.c2 = (U.objects.get(username=f"yonetim_onay{i}") for i in (1, 2))

    def kart(self, uid=ALI):
        return Kart.objects.get(uid=uid)

    def bildir(self, neden="KAYIP", uid=ALI):
        return kart_yasam.bloke_et(uid, neden, "Ayse Gorevli", "Musteri aradi")

    def talep(self, tur, ham):
        return yonetim_talepleri.talep_olustur(self.maker, tur, ham, GEREKCE)

    def onayla(self, t, *kullanicilar):
        for k in kullanicilar:
            t = yonetim_talepleri.oy_ver(t.id, k, "ONAY")
        return t

    # ---------------------------------------------------------------- blokaj

    def test_kayip_bildirimi_karti_aninda_bloke_eder_zincire_yazar_ve_sms_gonderir(self):
        sms.BellekSmsSaglayici.gelen.clear()
        k = self.bildir("KAYIP")
        self.assertEqual((k.bloke, k.durum), (True, "KAYIP"))
        self.assertIsNotNone(k.durum_zamani)
        o = olaylar("kart_yasam_bloke")[0]
        self.assertEqual((o["kimlik"], o["bloke"], o["neden"], o["yapan"]), (ALI, True, "KAYIP", "Ayse Gorevli"))
        mesaj, = [m for t, m in sms.BellekSmsSaglayici.gelen if t == ALI_TEL]
        self.assertIn("**a001 sonlu kartınız kayıp bildirimi", mesaj)
        self.assertNotIn(ALI, mesaj)                                                # tam kart numarası SMS'e girmez
        self.assertEqual(Bildirim.objects.filter(olay="kart_yasam").count(), 1)
        self.assertTrue(zinciri_dogrula()["saglam"])

    def test_bloke_kart_giris_yapamaz_acik_oturum_da_duser(self):
        token = self.giris()
        self.bildir("CALINTI")
        with self.assertRaises(IslemHatasi) as e:
            services.musteri_giris(ALI, "1234")
        self.assertEqual(e.exception.kod, "bloke")
        self.assertEqual(services.kart_tipi(ALI), "BLOKE")
        with self.assertRaises(IslemHatasi) as e:
            services.islem_baslat(token, "CEKME", "100")                           # açık oturumla para çekilemez
        self.assertEqual(e.exception.kod, "oturum")

    def test_veritabanindan_sessizce_kaldirilan_bloke_kapali_kalir_ve_sapma_raporlanir(self):
        self.bildir("KAYIP")
        Kart.objects.filter(uid=ALI).update(bloke=False)
        self.assertTrue(bloke_butunlugu.beklenen_bloke_mu("kart", self.kart().id, ALI))
        with self.assertRaises(IslemHatasi) as e:
            services.musteri_giris(ALI, "1234")
        self.assertEqual(e.exception.kod, "bloke")
        self.assertEqual([s["uid"] for s in bloke_butunlugu.sapmalar()], [ALI])
        self.assertFalse(ledger.mutabakat()["saglam"])

    def test_normal_blokaj_mutabakati_bozmaz(self):
        self.bildir("KAYIP")
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_gecici_blokaj_bloke_kaldir_talebiyle_acilir(self):
        self.bildir("GECICI")
        self.assertEqual(self.kart().durum, "GECICI_BLOKE")
        t = self.talep("BLOKE_KALDIR", {"hedef": "kart", "id": self.kart().id})
        self.assertEqual(self.onayla(t, self.c1).durum, "UYGULANDI")               # kart bloke kaldırma: 1 onay
        k = self.kart()
        self.assertEqual((k.bloke, k.durum), (False, "AKTIF"))
        self.assertTrue(services.musteri_giris(ALI, "1234")["token"])

    def test_kayip_ve_calinti_kartin_blokesi_hicbir_talepyle_acilmaz(self):
        for neden in ("KAYIP", "CALINTI"):
            Kart.objects.filter(uid=ALI).update(bloke=False, durum="AKTIF")
            self.bildir(neden)
            with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
                self.talep("BLOKE_KALDIR", {"hedef": "kart", "id": self.kart().id})
            self.assertEqual(e.exception.kod, "kalici")

    def test_gecersiz_bildirimler_reddedilir(self):
        with self.assertRaises(KartYasamHatasi) as e:
            kart_yasam.bloke_et(ALI, "BILMIYORUM", "Ayse", "Musteri aradi")
        self.assertEqual(e.exception.kod, "neden")
        with self.assertRaises(KartYasamHatasi) as e:
            kart_yasam.bloke_et(ALI, "KAYIP", "Ayse", "yok")
        self.assertEqual(e.exception.kod, "aciklama")
        with self.assertRaises(KartYasamHatasi) as e:
            kart_yasam.bloke_et("ffffffff", "KAYIP", "Ayse", "Musteri aradi")
        self.assertEqual(e.exception.kod, "yok")
        self.assertFalse(self.kart().bloke)

    def test_ayni_bildirim_iki_kez_ve_kayiptan_geciciye_donusum_olmaz(self):
        self.bildir("KAYIP")
        with self.assertRaises(KartYasamHatasi) as e:
            self.bildir("KAYIP")
        self.assertEqual(e.exception.kod, "zaten")
        with self.assertRaises(KartYasamHatasi) as e:
            self.bildir("GECICI")
        self.assertEqual(e.exception.kod, "kalici")
        self.bildir("CALINTI")                                                     # geçici olmayan kalıcı nedene geçilebilir
        self.assertEqual(self.kart().durum, "CALINTI")

    def test_pin_ile_bloke_olmus_kart_kayip_bildirilebilir(self):
        for _ in range(3):
            with self.assertRaises(IslemHatasi):
                services.musteri_giris(ALI, "0000")
        self.assertEqual((self.kart().bloke, self.kart().durum), (True, "AKTIF"))
        self.assertEqual(self.bildir("KAYIP").durum, "KAYIP")

    # ---------------------------------------------------------------- son kullanma

    def test_suresi_dolan_kart_girisi_ve_terminal_tanimasi_reddedilir(self):
        Kart.objects.filter(uid=ALI).update(son_kullanma=kart_yasam.bugun() - datetime.timedelta(days=1))
        with self.assertRaises(IslemHatasi) as e:
            services.musteri_giris(ALI, "1234")
        self.assertEqual(e.exception.kod, "kart_suresi")
        self.assertEqual(services.kart_tipi(ALI), "BLOKE")
        self.assertEqual(self.kart().hatali_deneme, 0)                             # PIN sayacı kurcalanmaz
        self.assertEqual(olaylar("kart_suresi_dolmus")[0]["uid"], ALI)

    def test_son_kullanma_gunu_dahil_gecerlidir_ve_bos_tarih_suresizdir(self):
        Kart.objects.filter(uid=ALI).update(son_kullanma=kart_yasam.bugun())
        self.assertTrue(services.musteri_giris(ALI, "1234")["token"])
        Kart.objects.filter(uid=ALI).update(son_kullanma=None)
        self.assertFalse(kart_yasam.suresi_doldu_mu(self.kart()))

    def test_oturum_acikken_suresi_dolan_kartin_tokeni_gecersiz_olur(self):
        token = self.giris()
        Kart.objects.filter(uid=ALI).update(son_kullanma=kart_yasam.bugun() - datetime.timedelta(days=1))
        with self.assertRaises(IslemHatasi) as e:
            services.bakiye_sorgula(token)
        self.assertEqual(e.exception.kod, "oturum")

    def test_yeni_kartlar_son_kullanma_tarihi_alir(self):
        self.assertEqual(self.kart().son_kullanma, kart_yasam.yeni_son_kullanma())
        self.assertEqual(kart_yasam.yeni_son_kullanma(datetime.date(2028, 2, 29)), datetime.date(2031, 2, 28))
        with override_settings(KART_GECERLILIK_YIL=5):
            self.assertEqual(kart_yasam.yeni_son_kullanma(datetime.date(2027, 1, 2)), datetime.date(2032, 1, 2))

    def test_yaklasan_sure_dolumu_listesi(self):
        Kart.objects.filter(uid=ALI).update(son_kullanma=kart_yasam.bugun() + datetime.timedelta(days=20))
        self.assertEqual([k.uid for k in kart_yasam.yaklasan_sure_dolumu(30)], [ALI])
        self.assertEqual(list(kart_yasam.yaklasan_sure_dolumu(10)), [])

    # ---------------------------------------------------------------- yenileme

    def yenile_talebi(self, yeni="a0a0a0f1"):
        return self.talep("KART_YENILE", {"kart_id": self.kart().id, "yeni_uid": yeni})

    def test_yenileme_dort_goz_onayiyla_yeni_kart_cikarir_eskisini_kalici_iptal_eder(self):
        t = self.yenile_talebi()
        self.assertEqual((t.gereken_onay, t.hedef), (2, f"kart_yenile:{self.kart().id}"))
        self.assertIn("+905*******01", t.ozet)                                      # onaylayıcı numarayı maskeli görür
        self.onayla(t, self.c1)
        self.assertFalse(Kart.objects.filter(uid="a0a0a0f1").exists())             # henüz hiçbir şey değişmedi
        self.assertFalse(self.kart().bloke)
        sms.BellekSmsSaglayici.gelen.clear()
        self.assertEqual(self.onayla(t, self.c2).durum, "UYGULANDI")
        eski, yeni = self.kart(), Kart.objects.get(uid="a0a0a0f1")
        self.assertEqual((eski.bloke, eski.durum, eski.yenileyen_kart_id), (True, "YENILENDI", yeni.id))
        self.assertEqual((yeni.hesap_id, yeni.bloke, yeni.durum, yeni.son_kullanma), (eski.hesap_id, False, "AKTIF", kart_yasam.yeni_son_kullanma()))
        pin = self.son_pin(ALI_TEL)                                                # yeni PIN yalnızca müşterinin telefonuna
        self.assertTrue(services.musteri_giris("a0a0a0f1", pin)["token"])
        with self.assertRaises(IslemHatasi):
            services.musteri_giris(ALI, "1234")                                    # eski kart artık geçmez
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertEqual(olaylar("kart_yasam_bloke")[-1]["neden"], "YENILENDI")

    def test_yenilenen_kartin_blokesi_acilamaz_ve_iki_kez_yenilenemez(self):
        self.onayla(self.yenile_talebi(), self.c1, self.c2)
        with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
            self.talep("BLOKE_KALDIR", {"hedef": "kart", "id": self.kart().id})
        self.assertEqual(e.exception.kod, "kalici")
        with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
            self.yenile_talebi("a0a0a0f2")
        self.assertEqual(e.exception.kod, "gecersiz")

    def test_yenilemede_var_olan_uid_ve_gecersiz_uid_reddedilir(self):
        for uid, kod in (("a0a0a002", "cakisma"), ("b0b0b001", "cakisma"), ("xyz", "gecersiz")):
            with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
                self.yenile_talebi(uid)
            self.assertEqual(e.exception.kod, kod, uid)

    def test_kayip_kart_yenilenebilir(self):
        self.bildir("KAYIP")
        self.onayla(self.yenile_talebi(), self.c1, self.c2)
        self.assertEqual(self.kart().durum, "YENILENDI")

    def test_iptal_kartlar_hesap_basina_kart_sinirina_sayilmaz(self):
        with override_settings(MAKS_KART_SAYISI=1):
            self.onayla(self.yenile_talebi(), self.c1, self.c2)                     # 1 eski (iptal) + 1 yeni
            with self.assertRaises(yonetim_talepleri.YonetimHatasi) as e:
                self.talep("KART_TANIMLA", {"hesap_no": "100001", "kart_uid": "a0a0a0f3"})   # aktif kart zaten 1
            self.assertEqual(e.exception.kod, "limit")
        with override_settings(MAKS_KART_SAYISI=2):
            self.assertEqual(self.onayla(self.talep("KART_TANIMLA", {"hesap_no": "100001", "kart_uid": "a0a0a0f3"}), self.c1, self.c2).durum,
                             "UYGULANDI")

    def test_yeni_kart_yetkisiz_kullanicinin_kendi_talebiyle_yenilenemez(self):
        t = self.yenile_talebi()
        with self.assertRaises(yonetim_talepleri.YonetimHatasi):
            yonetim_talepleri.oy_ver(t.id, self.maker, "ONAY")                      # talep eden kendi talebini onaylayamaz

    # ---------------------------------------------------------------- komut

    def test_komutlar(self):
        cikti = io.StringIO()
        call_command("kart_yasam", "bildir", ALI, "--neden", "KAYIP", "--yapan", "Ayse Gorevli", "--aciklama", "Musteri aradi", stdout=cikti)
        self.assertIn("bloke edildi (Kayıp bildirildi)", cikti.getvalue())
        cikti = io.StringIO()
        call_command("kart_yasam", "negatif", stdout=cikti)
        self.assertIn("(0 kart)", cikti.getvalue())                                 # imzalı okutma yapmamış kart listede değil
        Kart.objects.filter(uid=ALI).update(imza_sayaci=3)
        cikti = io.StringIO()
        call_command("kart_yasam", "negatif", stdout=cikti)
        self.assertIn(f"(1 kart): {ALI}", cikti.getvalue())
        cikti = io.StringIO()
        call_command("kart_yasam", "liste", "--hesap", "100001", stdout=cikti)
        self.assertIn("[Kayıp bildirildi] bloke", cikti.getvalue())
        with self.assertRaises(CommandError):
            call_command("kart_yasam", "bildir", ALI, "--neden", "KAYIP", "--yapan", "Ayse", "--aciklama", "Musteri aradi")
        cikti = io.StringIO()
        call_command("kart_yasam", "yenile", str(self.kart().id), "a0a0a0f4", "--talep-eden", "yonetim_talep", "--gerekce", GEREKCE, stdout=cikti)
        self.assertIn("2 onay gerekli", cikti.getvalue())
        self.assertIn("Henüz hiçbir şey değişmedi", cikti.getvalue())


@override_settings(MESAI_DISI_KURALI=False, STANDIN_ACIK=True)
class NegatifListeTestleri(StandInSunucuYardimcisi, TestCase):
    def test_bloke_kart_belgeye_girmez_negatif_listede_gorunur(self):
        kart_yasam.bloke_et(ALI, "KAYIP", "Ayse Gorevli", "Musteri aradi")
        b = self.belge()
        self.assertNotIn(ALI, b["kartlar"])
        self.assertIn("a0a0a002", b["kartlar"])
        self.assertEqual(b["negatif"], [ALI])

    def test_suresi_dolmus_kart_belgeye_girmez_ve_negatif_listededir(self):
        Kart.objects.filter(uid=ALI).update(son_kullanma=kart_yasam.bugun() - datetime.timedelta(days=1))
        b = self.belge()
        self.assertNotIn(ALI, b["kartlar"])
        self.assertEqual(b["negatif"], [ALI])

    def test_imzali_okutma_yapmamis_kart_listeye_girmez(self):
        Kart.objects.filter(uid=ALI).update(imza_sayaci=0)
        kart_yasam.bloke_et(ALI, "GECICI", "Ayse Gorevli", "Musteri aradi")
        self.assertEqual(standin.negatif()["negatif"], [])

    def test_blokaj_belge_icin_ayrilan_limiti_serbest_birakir(self):
        self.belge()
        p = Provizyon.objects.get(tur="STANDIN", hesap__hesap_no="100001")
        self.assertEqual(p.durum, "AKTIF")
        kart_yasam.bloke_et(ALI, "CALINTI", "Ayse Gorevli", "Musteri aradi")
        p.refresh_from_db()
        self.assertEqual(p.durum, "SERBEST")
        self.assertEqual(Provizyon.objects.get(tur="STANDIN", hesap__hesap_no="100002").durum, "AKTIF")   # diğer müşteri etkilenmez

    def test_api_negatif_listeyi_verir(self):
        c = Client()
        h = {"X-Kopru-Anahtari": ANAHTAR, "X-Terminal-Id": "ATM-01"}
        self.assertEqual(c.post("/api/standin/negatif/", data="{}", content_type="application/json").status_code, 401)
        kart_yasam.bloke_et(ALI, "KAYIP", "Ayse Gorevli", "Musteri aradi")
        r = c.post("/api/standin/negatif/", data="{}", content_type="application/json", headers=h).json()
        self.assertEqual((r["ok"], r["negatif"]), (True, [ALI]))
        with override_settings(STANDIN_ACIK=False):
            r = c.post("/api/standin/negatif/", data="{}", content_type="application/json", headers=h)
        self.assertEqual((r.status_code, r.json()["kod"]), (400, "standin_kapali"))

    def test_blokajdan_sonra_yuklenen_cevrimdisi_cekme_islenir_ama_uyari_alir(self):
        b = self.belge()                                                            # terminal belgeyi aldı, sonra kart kayıp bildirildi
        kart_yasam.bloke_et(ALI, "KAYIP", "Ayse Gorevli", "Musteri aradi")
        kayit, _ = self.yukle(b, tutar="300", sayac=2, zaman=timezone.now() + datetime.timedelta(minutes=1))
        self.assertIn("bloke_kart", kayit.uyarilar)
        self.assertIn("iptal_edilmis_kart", kayit.uyarilar)
        self.assertIn("bloke_sonrasi_islem", kayit.uyarilar)
        self.assertEqual(kayit.durum, "UYGULANDI")                                  # para verildi: müşteri borçlandırılır
        self.assertTrue(Bildirim.objects.filter(olay="standin_uyari", metin__contains="iptal_edilmis_kart").exists())

    def test_suresi_dolmus_kartla_yapilan_cevrimdisi_cekme_uyari_alir(self):
        b = self.belge()
        Kart.objects.filter(uid=ALI).update(son_kullanma=kart_yasam.bugun() - datetime.timedelta(days=1))
        kayit, _ = self.yukle(b, tutar="300", sayac=2)
        self.assertIn("kart_suresi_dolmus", kayit.uyarilar)

    def test_blokesi_kalkan_kart_negatif_listeden_cikar(self):
        kart_yasam.bloke_et(ALI, "GECICI", "Ayse Gorevli", "Musteri aradi")
        self.assertEqual(standin.negatif()["negatif"], [ALI])
        U = get_user_model()
        t = yonetim_talepleri.talep_olustur(U.objects.get(username="yonetim_talep"), "BLOKE_KALDIR",
                                            {"hedef": "kart", "id": Kart.objects.get(uid=ALI).id}, GEREKCE)
        yonetim_talepleri.oy_ver(t.id, U.objects.get(username="yonetim_onay1"), "ONAY")
        self.assertEqual(standin.negatif()["negatif"], [])
