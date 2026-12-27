"""ML eşik kalibrasyonu: saf analiz (kalibrasyon.py) ve ml_risk_esik komutu."""
import io
import json
from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from .ml_risk import kalibrasyon
from .models import Islem
from .tests import Yardimci


class KalibrasyonAnalizTestleri(SimpleTestCase):
    def test_beklenen_oran_yuzdelik_tanimindan_gelir(self):
        self.assertAlmostEqual(kalibrasyon.beklenen_oran(99), 0.015)
        self.assertAlmostEqual(kalibrasyon.beklenen_oran(100), 0.005)
        self.assertAlmostEqual(kalibrasyon.beklenen_oran(90), 0.105)
        self.assertEqual(kalibrasyon.beklenen_oran(0), 1.0)                         # üst sınırlanır

    def test_yuzdelik_en_yakin_sira(self):
        sirali = list(range(1, 101))
        self.assertEqual([kalibrasyon.yuzdelik(sirali, q) for q in (1, 50, 90, 99, 100)], [1, 50, 90, 99, 100])
        self.assertEqual(kalibrasyon.yuzdelik([7], 50), 7)
        with self.assertRaises(ValueError):
            kalibrasyon.yuzdelik(sirali, 0)

    def test_bos_veri(self):
        s = kalibrasyon.analiz([], [], 40)
        self.assertEqual((s["n"], s["adaylar"], s["oneri"], s["uyarilar"]), (0, [], None, []))

    def test_uzunluk_uyumsuzlugu_reddedilir(self):
        with self.assertRaises(ValueError):
            kalibrasyon.analiz([1, 2], [1], 40)

    def test_adaylarda_sayim_ve_kuralla_ortusme(self):
        ml = [100, 100, 99, 95, 50, 10, 10, 10, 10, 10]
        kural = [0, 50, 0, 0, 0, 0, 0, 0, 0, 0]
        s = kalibrasyon.analiz(ml, kural, 40, esikler=(99, 95, 100))
        a = {x["esik"]: x for x in s["adaylar"]}
        self.assertEqual((a[100]["isaretli"], a[100]["ikisi"], a[100]["yalniz_ml"]), (2, 1, 1))
        self.assertEqual((a[99]["isaretli"], a[99]["yalniz_ml"]), (3, 2))
        self.assertEqual(a[95]["isaretli"], 4)
        self.assertAlmostEqual(a[95]["oran"], 0.4)

    def test_oneri_hedef_orani_asmayan_en_kucuk_esiktir(self):
        ml = list(range(1, 101))                                                    # puan = sıra
        s = kalibrasyon.analiz(ml, [0] * 100, 40, hedef_oran=0.05)
        self.assertEqual(s["oneri"], 96)                                            # >=96: 5 işlem = %5
        self.assertEqual(kalibrasyon.analiz(ml, [0] * 100, 40, hedef_oran=0.01)["oneri"], 100)

    def test_hedefe_inilemiyorsa_oneri_yok_ve_uyari(self):
        s = kalibrasyon.analiz([100] * 120, [0] * 120, 40, hedef_oran=0.02)
        self.assertIsNone(s["oneri"])
        self.assertTrue(any("100 puanda bile" in u for u in s["uyarilar"]))

    def test_az_ornekte_guvenilmez_uyarisi(self):
        s = kalibrasyon.analiz([1, 2, 3], [0, 0, 0], 40)
        self.assertTrue(any("güvenilir değil" in u for u in s["uyarilar"]))
        self.assertFalse(any("güvenilir değil" in u for u in kalibrasyon.analiz(list(range(1, 201)), [0] * 200, 40)["uyarilar"]))

    def test_kayma_yalniz_yeterli_isaretli_ve_buyuk_oranda_uyarilir(self):
        normal = list(range(1, 201))                                                # tekdüze: beklenene yakın
        self.assertFalse(any(a["kayma"] for a in kalibrasyon.analiz([p // 2 + 1 for p in normal], [0] * 200, 40)["adaylar"]))
        kaymis = [100] * 40 + [20] * 160                                            # %20'si 100: beklenen %0,5
        s = kalibrasyon.analiz(kaymis, [0] * 200, 40, esikler=(99, 100))
        self.assertTrue(all(a["kayma"] for a in s["adaylar"]))
        self.assertTrue(any("kaymış" in u for u in s["uyarilar"]))
        az = kalibrasyon.analiz([100] * 3 + [20] * 197, [0] * 200, 40, esikler=(100,))      # 3 işaretli: küçük örnek, kayma sayılmaz
        self.assertFalse(az["adaylar"][0]["kayma"])


@override_settings(MESAI_DISI_KURALI=False, RISK_MOTORU_AKTIF=True, RISK_EK_ONAY_ESIGI=40, ML_RISK_ISARET_PUANI=99)
class EsikKomutuTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()

    def islem(self, kural, ml, tur="CEKME", gun_once=0):
        i = Islem.objects.create(hesap=self.ali, tur=tur, tutar=100, baslatan_uid="a0a0a001", risk_skoru=kural, ml_puan=ml)
        if gun_once:
            Islem.objects.filter(id=i.id).update(olusturma=timezone.now() - timedelta(days=gun_once))
        return i

    def calistir(self, *arg):
        cikti = io.StringIO()
        call_command("ml_risk_esik", *arg, stdout=cikti)
        return cikti.getvalue()

    def test_veri_yokken_nazik_mesaj(self):
        self.assertIn("skorlanan işlem yok", self.calistir())

    def test_rapor_tablo_oneri_ve_not_icerir(self):
        for p in range(1, 61):
            self.islem(0, p)
        self.islem(50, 100)
        cikti = self.calistir("--hedef", "0.05")
        self.assertIn("61 skorlanan çekme/havale", cikti)
        self.assertIn("ML eşiği", cikti)
        self.assertIn("ML_RISK_ISARET_PUANI=", cikti)
        self.assertIn("etiket olmadığı için", cikti)
        self.assertIn("UYARI: Yalnızca 61 skorlanan işlem", cikti)                  # 100'den az

    def test_yalniz_secilen_gun_penceresi_ve_cekme_havale_kullanilir(self):
        self.islem(0, 50)
        self.islem(0, 50, tur="YATIRMA")
        self.islem(0, 50, gun_once=20)
        self.assertIn("1 skorlanan çekme/havale", self.calistir("--gun", "7"))
        self.assertIn("2 skorlanan çekme/havale", self.calistir("--gun", "30"))

    def test_hatali_secenekler_reddedilir(self):
        for arg in (("--gun", "0"), ("--hedef", "0"), ("--hedef", "1.5")):
            with self.assertRaises(CommandError):
                self.calistir(*arg)

    def test_kayma_hata_secenegi_kayma_varsa_hata_verir_yoksa_vermez(self):
        for _ in range(60):
            self.islem(0, 99)                                        # hepsi uç puan: beklenenin çok üstünde
        with self.assertRaises(CommandError) as h:
            self.calistir("--kayma-hata")
        self.assertIn("beklenenin çok üstünde", str(h.exception))
        self.calistir()                                              # seçenek yoksa yalnızca rapor, hata yok

    def test_kayma_hata_secenegi_saglikli_veride_ve_bos_veride_hata_vermez(self):
        self.calistir("--kayma-hata")                                # veri yok
        for p in range(1, 101):
            self.islem(0, p)                                         # düzgün dağılım: gözlenen ≈ beklenen
        self.assertIn("100 skorlanan", self.calistir("--kayma-hata"))

    def test_json_cikti_veri_yokken(self):
        self.assertEqual(json.loads(self.calistir("--json")), {"gun": 7, "n": 0})

    def test_json_cikti_rapor_alanlarini_icerir_ve_yalniz_sayilardir(self):
        for p in range(1, 101):
            self.islem(0, p)
        ham = self.calistir("--json", "--hedef", "0.05")
        veri = json.loads(ham)
        self.assertEqual((veri["n"], veri["gun"], veri["hedef"]), (100, 7, 0.05))
        self.assertEqual(veri["yuzdelikler"]["100"], 100)
        self.assertEqual([a["esik"] for a in veri["adaylar"]], [80, 90, 95, 98, 99, 100])
        self.assertIn("oneri", veri)
        self.assertEqual(veri["ml_esik"], 99)
        self.assertNotIn("etiket olmadığı", ham)                       # insan okur metin karışmaz
        self.assertEqual(ham.count("\n"), 1)                          # tek JSON satırı (+ satır sonu)

    def test_json_ile_kayma_hata_yine_hata_verir(self):
        for _ in range(60):
            self.islem(0, 99)
        with self.assertRaises(CommandError):
            self.calistir("--json", "--kayma-hata")

    def egitim_zamani_ayarla(self, gun_once, muhur="x" * 64):
        from . import hashlog, ml_golge
        from .models import LogKaydi
        hashlog.kayit_ekle(ml_golge.EGITIM_OLAYI, {"muhur": muhur, "ozellikler": [], "agac": 1, "tohum": 1})
        LogKaydi.objects.filter(olay_turu=ml_golge.EGITIM_OLAYI).update(zaman=timezone.now() - timedelta(days=gun_once))

    def test_son_egitimden_once_skorlanan_islemler_uyarilir(self):
        for p in range(1, 11):
            self.islem(0, p, gun_once=5)                       # eğitimden önce (5 gün önce)
        for p in range(1, 6):
            self.islem(0, p, gun_once=1)                       # eğitimden sonra
        self.egitim_zamani_ayarla(gun_once=3)
        cikti = self.calistir()
        self.assertIn("10 işlem son model eğitiminden", cikti)
        self.assertIn("başka bir modelle", cikti)

    def test_egitimden_once_islem_yoksa_bu_uyari_yoktur(self):
        for p in range(1, 6):
            self.islem(0, p, gun_once=1)
        self.egitim_zamani_ayarla(gun_once=3)
        self.assertNotIn("son model eğitiminden", self.calistir())

    def test_egitim_kaydi_yoksa_bu_uyari_yoktur(self):
        self.islem(0, 50, gun_once=5)
        self.assertNotIn("son model eğitiminden", self.calistir())

    def test_json_onceki_model_sayisi_ve_egitim_zamani(self):
        self.islem(0, 50, gun_once=5)
        self.egitim_zamani_ayarla(gun_once=3)
        veri = json.loads(self.calistir("--json"))
        self.assertEqual(veri["onceki_model_skoru"], 1)
        self.assertIsNotNone(veri["son_egitim"])
        self.assertTrue(any("son model eğitiminden" in u for u in veri["uyarilar"]))

    def test_json_egitim_kaydi_yokken_alanlar_bos(self):
        self.islem(0, 50)
        veri = json.loads(self.calistir("--json"))
        self.assertEqual((veri["onceki_model_skoru"], veri["son_egitim"]), (0, None))

    def test_son_modelle_yalniz_egitimden_sonraki_islemleri_kullanir(self):
        for p in range(1, 11):
            self.islem(0, p, gun_once=5)                       # eski model
        for p in range(1, 6):
            self.islem(0, p, gun_once=1)                       # son model
        self.egitim_zamani_ayarla(gun_once=3)
        karisik = self.calistir("--gun", "30")
        self.assertIn("15 skorlanan", karisik)
        self.assertIn("başka bir modelle", karisik)
        temiz = self.calistir("--gun", "30", "--son-modelle")
        self.assertIn("5 skorlanan", temiz)
        self.assertIn("yalnızca son model eğitiminden", temiz)
        self.assertNotIn("başka bir modelle", temiz)           # eski skorlar dışarıda: karışık uyarısı da yok

    def test_son_modelle_gun_penceresi_egitimden_darsa_gun_penceresi_gecerli(self):
        self.islem(0, 50, gun_once=5)                          # 5 gün önce; ama --gun 2 penceresinin dışında
        self.islem(0, 60, gun_once=1)
        self.egitim_zamani_ayarla(gun_once=10)                 # eğitim pencereden de eski: pencere belirleyici
        self.assertIn("1 skorlanan", self.calistir("--gun", "2", "--son-modelle"))

    def test_son_modelle_egitim_kaydi_yoksa_acik_hata_verir(self):
        self.islem(0, 50)
        with self.assertRaises(CommandError) as h:
            self.calistir("--son-modelle")
        self.assertIn("ml_risk_egit", str(h.exception))

    def test_son_modelle_json_bayragi_ve_sayilar(self):
        self.islem(0, 50, gun_once=5)
        self.islem(0, 60, gun_once=1)
        self.egitim_zamani_ayarla(gun_once=3)
        veri = json.loads(self.calistir("--json", "--gun", "30", "--son-modelle"))
        self.assertEqual((veri["n"], veri["son_modelle"], veri["onceki_model_skoru"]), (1, True, 0))
        self.assertFalse(json.loads(self.calistir("--json", "--gun", "30"))["son_modelle"])

    def zincirli_islem(self, ml, muhur, gun_once=1):
        """Gölge kaydı zincire yazılmış (hangi modelle skorlandığı bilinen) işlem."""
        from . import ml_golge
        i = self.islem(0, ml, gun_once=gun_once)
        ml_golge.kayit_yaz(i, {"puan": ml, "skor": 0.5, "gerekce": [], "muhur": muhur}, {"skor": 0, "karar": "GEC"})
        return i

    def test_zincir_kaydi_tarihten_once_gelir_ve_kesin_sayilir(self):
        for p in range(1, 4):
            self.zincirli_islem(p, "a" * 16)                    # eski modelle skorlandı, ama TARİHİ eğitimden sonra
        for p in range(1, 3):
            self.zincirli_islem(p, "b" * 16)                    # son modelle
        self.egitim_zamani_ayarla(gun_once=10, muhur="b" * 64)  # tarih tek başına hiçbirini "eski" saymazdı
        cikti = self.calistir()
        self.assertIn("3 işlem, zincir kaydına göre son eğitilen modelden farklı", cikti)
        self.assertNotIn("büyük olasılıkla", cikti)
        veri = json.loads(self.calistir("--json"))
        self.assertEqual((veri["n"], veri["onceki_model_skoru"], veri["onceki_model_kesin"]), (5, 3, 3))

    def test_zincir_son_modeli_gosteriyorsa_tarih_eski_olsa_da_eski_sayilmaz(self):
        self.zincirli_islem(40, "b" * 16, gun_once=5)           # eğitimden 2 gün ÖNCE ama zaten son modelle skorlanmış
        self.egitim_zamani_ayarla(gun_once=3, muhur="b" * 64)
        self.assertNotIn("başka bir modelle", self.calistir("--gun", "30"))

    def test_son_modelle_zincire_gore_eski_modelin_islemlerini_disarida_birakir(self):
        for p in range(1, 4):
            self.zincirli_islem(p, "a" * 16)
        for p in range(1, 3):
            self.zincirli_islem(p, "b" * 16)
        self.egitim_zamani_ayarla(gun_once=10, muhur="b" * 64)
        veri = json.loads(self.calistir("--json", "--son-modelle"))
        self.assertEqual((veri["n"], veri["disarida_birakilan"], veri["onceki_model_skoru"]), (2, 3, 0))
        self.assertIn("2 skorlanan", self.calistir("--son-modelle"))

    def test_zincirli_ve_zincirsiz_islemler_ayri_sayilir(self):
        self.zincirli_islem(10, "a" * 16)                       # kesin: eski model
        self.islem(0, 20, gun_once=5)                           # izi yok, tarihi eğitimden önce: tahmin
        self.islem(0, 30, gun_once=1)                           # izi yok, tarihi eğitimden sonra: yeni
        self.egitim_zamani_ayarla(gun_once=3, muhur="b" * 64)
        cikti = self.calistir("--gun", "30")
        self.assertIn("1 işlem, zincir kaydına göre", cikti)
        self.assertIn("1 işlem son model eğitiminden", cikti)
        self.assertIn("büyük olasılıkla", cikti)
        self.assertEqual(json.loads(self.calistir("--json", "--gun", "30"))["onceki_model_skoru"], 2)

    def test_karisim_hata_secenegi_baska_modelle_skorlanan_varsa_hata_verir(self):
        for p in range(1, 4):
            self.zincirli_islem(p, "a" * 16)
        self.zincirli_islem(5, "b" * 16)
        self.egitim_zamani_ayarla(gun_once=10, muhur="b" * 64)
        self.assertIn("4 skorlanan", self.calistir())                         # seçenek yokken yalnız uyarı, hata yok
        with self.assertRaises(CommandError) as hata:
            self.calistir("--karisim-hata")
        self.assertIn("3 işlem", str(hata.exception))
        with self.assertRaises(CommandError):
            self.calistir("--json", "--karisim-hata")

    def test_karisim_hata_secenegi_karisim_yoksa_ya_da_son_modelle_ile_hata_vermez(self):
        self.calistir("--karisim-hata")                                       # veri yok
        for p in range(1, 4):
            self.zincirli_islem(p, "a" * 16)
        self.zincirli_islem(5, "b" * 16)
        self.egitim_zamani_ayarla(gun_once=10, muhur="b" * 64)
        self.assertIn("1 skorlanan", self.calistir("--son-modelle", "--karisim-hata"))   # eski model dışarıda bırakıldı
        from . import ml_golge
        for i in Islem.objects.all():
            ml_golge.kayit_yaz(i, {"puan": 1, "skor": 0.1, "gerekce": [], "muhur": "b" * 16}, {"skor": 0, "karar": "GEC"})
        self.calistir("--karisim-hata")                                       # son kayıtlar hep son modelden: karışım yok

    def test_hicbir_sey_degismez(self):
        i = self.islem(0, 90)
        once = Islem.objects.filter(id=i.id).values("ml_puan", "risk_skoru", "durum").get()
        self.calistir()
        self.assertEqual(Islem.objects.filter(id=i.id).values("ml_puan", "risk_skoru", "durum").get(), once)
