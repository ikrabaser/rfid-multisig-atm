"""ML modelini veritabanındaki gerçek geçmişten eğitme: vektörler, pencereler, eğitim-sunum uyumu, komut ve kaynak kaydı."""
import io
import json
import math
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from . import baglam, dashboard_data, hashlog, ml_golge
from .ml_risk import ozellikler
from .models import HesapHareketi, Islem, Kart, LogKaydi
from .test_ml_golge import kucuk_model
from .tests import Yardimci

AN = timezone.make_aware(datetime(2026, 11, 20, 14, 0))
IDX = {k: i for i, k in enumerate(ozellikler.OZELLIK_KODLARI)}
UID = "a0a0a001"


@override_settings(MESAI_DISI_KURALI=False, RISK_MOTORU_AKTIF=False)
class _DbTabani(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()
        self.dizin = tempfile.TemporaryDirectory()
        self.addCleanup(self.dizin.cleanup)
        self.yol = str(Path(self.dizin.name) / "m.json")
        ml_golge._onbellek.clear()

    def islem(self, gun_once, tutar=100, tur="CEKME", sonra=900, hesap=None, durum=Islem.Durum.UYGULANDI,
              ledger=True, saat=14, terminal="ATM-01", hedef=None, uid=UID):
        hesap = hesap or self.ali
        zaman = (AN - timedelta(days=gun_once)).replace(hour=saat, minute=0)
        i = Islem.objects.create(hesap=hesap, hedef_hesap=hedef, tur=tur, tutar=Decimal(tutar), durum=durum,
                                 baslatan_uid=uid, terminal=terminal)
        Islem.objects.filter(id=i.id).update(olusturma=zaman)
        if ledger:
            HesapHareketi.objects.create(islem=i, hesap=hesap, yon=HesapHareketi.Yon.BORC, tutar=Decimal(tutar),
                                         bakiye_sonrasi=Decimal(sonra))
        return i

    def vektorler(self, **kw):
        return ml_golge.veritabanindan_vektorler(an=AN, **kw)


class VeritabanindanVektorTestleri(_DbTabani):
    def test_bos_veritabani_bos_sonuc(self):
        self.assertEqual(self.vektorler(), {"X": [], "olay": 0, "hesap": 0, "atlanan": 0})

    def test_vektor_uzunlugu_ve_hesap_sayisi(self):
        for g in (6, 5, 4, 3):
            self.islem(g)
        for g in (5, 4):
            self.islem(g, hesap=self.zeynep, uid="a0a0a002")
        v = self.vektorler()
        self.assertEqual((v["olay"], v["hesap"], v["atlanan"]), (6, 2, 0))
        self.assertTrue(all(len(x) == len(ozellikler.OZELLIK_KODLARI) for x in v["X"]))

    def test_yalniz_uygulanmis_cekme_ve_havale(self):
        self.islem(3)
        self.islem(2, tur="YATIRMA")
        self.islem(2, durum=Islem.Durum.ONAY_BEKLIYOR)
        self.islem(1, durum=Islem.Durum.REDDEDILDI)
        self.assertEqual(self.vektorler()["olay"], 1)

    def test_defter_satiri_olmayan_olay_atlanir_ve_sayilir(self):
        self.islem(3)
        self.islem(2, ledger=False)
        v = self.vektorler()
        self.assertEqual((v["olay"], v["atlanan"]), (1, 1))

    def test_oncesi_bakiye_defterden_bulunur(self):
        self.islem(2, tutar=100, sonra=900)                       # bakiye öncesi 1000
        x = self.vektorler()["X"][0]
        self.assertAlmostEqual(x[IDX["bakiye_orani"]], 0.1)

    def test_gecmis_yeterliyse_tutar_orani_olaganla_kiyaslanir(self):
        for g in (6, 5, 4):
            self.islem(g, tutar=100)
        self.islem(3, tutar=1000)
        x = self.vektorler()["X"]
        self.assertEqual([v[IDX["tutar_orani"]] for v in x[:3]], [0.0, 0.0, 0.0])         # 3'ten az geçmiş: nötr
        self.assertAlmostEqual(x[3][IDX["tutar_orani"]], math.log1p(1000) - math.log1p(100))

    def test_90_gunden_eski_gecmis_kullanilmaz(self):
        for g in (200, 199, 198):
            self.islem(g, tutar=100)
        self.islem(1, tutar=1000)
        x = self.vektorler()["X"]
        self.assertEqual(x[-1][IDX["tutar_orani"]], 0.0)                                  # geçmiş boş sayıldı

    def test_gun_secenegi_yalniz_son_donemi_ornek_alir_ama_gecmisi_korur(self):
        for g in (30, 25, 20):
            self.islem(g, tutar=100)
        self.islem(2, tutar=1000)
        self.islem(1, tutar=100)
        v = self.vektorler(gun=3)
        self.assertEqual(v["olay"], 2)
        self.assertAlmostEqual(v["X"][0][IDX["tutar_orani"]], math.log1p(1000) - math.log1p(100))    # eski geçmiş hâlâ kullanıldı

    def test_hatali_pin_30_dk_penceresiyle_sayilir(self):
        for g in (5, 4):
            self.islem(g)
        son = self.islem(3)
        zaman = Islem.objects.get(id=son.id).olusturma
        def pin_logu(kimlik, dakika_once):
            hashlog.kayit_ekle("pin_hatali", {"kimlik": kimlik})
            kayit = LogKaydi.objects.filter(olay_turu="pin_hatali").latest("sira")          # yalnızca az önce eklenen
            LogKaydi.objects.filter(pk=kayit.pk).update(zaman=zaman - timedelta(minutes=dakika_once))

        pin_logu(UID, 5)                                         # 5 dk önce: sayılır
        pin_logu(UID, 40)                                        # 40 dk önce: pencere dışı
        pin_logu("baskakart", 2)                                 # başka kartın hatası bu karta yazılmaz
        x = self.vektorler()["X"]
        self.assertEqual([v[IDX["pin_hata"]] for v in x], [0.0, 0.0, 1.0])

    def test_egitim_vektoru_canli_skorlamadaki_vektorle_birebir_ayni(self):
        """Eğitim-sunum uyumsuzluğu koruması: aynı durum için iki yol aynı özellikleri üretmeli."""
        Islem  # noqa
        for g in (6, 5, 4, 3, 2):
            self.islem(g, tutar=100 + g, terminal="ATM-01" if g % 2 else "ATM-02", saat=10 + g)
        Hesap = type(self.ali)
        Hesap.objects.filter(id=self.ali.id).update(bakiye=Decimal("1000"))
        self.islem(0, tutar=100, sonra=900, saat=14, terminal="ATM-01")          # AN anında; öncesi bakiye 1000
        egitimdeki = self.vektorler()["X"][-1]
        self.ali.refresh_from_db()
        with baglam.terminal_baglami("ATM-01"):
            olay, gecmis = ml_golge._olay_ve_gecmis(Kart.objects.get(uid=UID), self.ali, "CEKME", Decimal("100"), None, AN)
        # canlıda geçmiş "olusturma < an" ile sınırlıdır; AN'daki bu olay geçmişe girmez, eğitimde de kendisi geçmiş değildir
        self.assertEqual(ozellikler.ozellik_vektoru(olay, gecmis), egitimdeki)


class EgitimKomutuVeritabaniTestleri(_DbTabani):
    def calistir(self, *arg):
        cikti = io.StringIO()
        call_command("ml_risk_egit", "--yol", self.yol, "--agac", "5", *arg, stdout=cikti)
        return cikti.getvalue()

    def veri_ekle(self, n=12):
        for g in range(n):
            self.islem(30 - g, tutar=100 + (g % 3) * 50, saat=9 + g % 6)

    def test_yetersiz_gecmiste_acik_hata_verir_ve_dosya_yazmaz(self):
        self.veri_ekle(5)
        with self.assertRaises(CommandError) as h:
            self.calistir("--kaynak", "veritabani")                  # varsayılan en az 500
        self.assertIn("Yeterli geçmiş yok", str(h.exception))
        self.assertFalse(Path(self.yol).exists())
        self.assertEqual(LogKaydi.objects.filter(olay_turu=ml_golge.EGITIM_OLAYI).count(), 0)

    def test_veritabanindan_egitir_kaynagi_zincire_yazar_ve_dogrulama_gosterir(self):
        self.veri_ekle(12)
        cikti = self.calistir("--kaynak", "veritabani", "--en-az", "10")
        self.assertIn("12 gerçek olay", cikti)
        kayit = json.loads(LogKaydi.objects.filter(olay_turu=ml_golge.EGITIM_OLAYI).latest("sira").veri)
        self.assertEqual((kayit["kaynak"], kayit["olay_sayisi"]), ("veritabani", 12))
        dogrula = self.calistir("--dogrula")
        self.assertIn("kaynak veritabani (12 olay)", dogrula)

    def test_sentetik_kaynak_da_kaydedilir(self):
        self.calistir("--musteri", "20")
        kayit = json.loads(LogKaydi.objects.filter(olay_turu=ml_golge.EGITIM_OLAYI).latest("sira").veri)
        self.assertEqual(kayit["kaynak"], "sentetik")
        self.assertGreater(kayit["olay_sayisi"], 100)

    def test_atlanan_olaylar_raporda_gorunur(self):
        self.veri_ekle(11)
        self.islem(1, ledger=False)
        self.assertIn("1 atlandı", self.calistir("--kaynak", "veritabani", "--en-az", "10"))

    def test_gun_secenegi_komutta_calisir(self):
        self.veri_ekle(12)                                          # 30..19 gün önce
        with self.assertRaises(CommandError):
            self.calistir("--kaynak", "veritabani", "--gun", "5", "--en-az", "1")     # son 5 günde olay yok

    def test_dogrula_json_gecerli_model(self):
        self.veri_ekle(12)
        self.calistir("--kaynak", "veritabani", "--en-az", "10")
        veri = json.loads(self.calistir("--dogrula", "--json"))
        self.assertTrue(veri["gecerli"])
        self.assertEqual((veri["kaynak"], veri["olay_sayisi"], veri["agac"]), ("veritabani", 12, 5))
        self.assertEqual(len(veri["muhur"]), 64)

    def test_dogrula_json_gecersiz_modelde_json_yazar_ve_hata_verir(self):
        cikti = io.StringIO()
        with self.assertRaises(CommandError):
            call_command("ml_risk_egit", "--yol", self.yol, "--dogrula", "--json", stdout=cikti)        # model dosyası yok
        veri = json.loads(cikti.getvalue())
        self.assertFalse(veri["gecerli"])
        self.assertIn("model dosyası yok", veri["sebep"])

    def test_json_tek_basina_kullanilamaz(self):
        with self.assertRaises(CommandError):
            self.calistir("--json")

    def test_kuru_calistirma_hicbir_sey_yazmaz_ama_ozet_verir(self):
        self.veri_ekle(12)
        once = LogKaydi.objects.count()
        cikti = self.calistir("--kaynak", "veritabani", "--kuru", "--en-az", "10")
        self.assertIn("yazılan bir şey yok", cikti)
        self.assertIn("12 eğitim olayı", cikti)
        self.assertIn("yeterli", cikti)
        self.assertIn("tutar_orani", cikti)
        self.assertFalse(Path(self.yol).exists())
        self.assertEqual(LogKaydi.objects.count(), once)

    def test_kuru_calistirma_yetersiz_veriyi_hata_vermeden_bildirir(self):
        self.veri_ekle(5)
        cikti = self.calistir("--kaynak", "veritabani", "--kuru")      # varsayılan en az 500
        self.assertIn("YETERSİZ", cikti)
        self.assertFalse(Path(self.yol).exists())

    def test_kuru_sentetik_de_dosya_yazmaz(self):
        cikti = self.calistir("--kuru", "--musteri", "10")
        self.assertIn("sentetik müşteriler", cikti)
        self.assertFalse(Path(self.yol).exists())
        self.assertEqual(LogKaydi.objects.filter(olay_turu=ml_golge.EGITIM_OLAYI).count(), 0)


class KaynakPanelTestleri(_DbTabani):
    def test_panel_verisi_egitim_kaynagini_zincirden_okur(self):
        ayarlar = override_settings(ML_RISK_MODEL_YOLU=self.yol, ML_RISK_MODU="golge")
        ayarlar.enable()
        self.addCleanup(ayarlar.disable)
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "veritabani", "olay_sayisi": 321})
        veri = dashboard_data.ml_karsilastirma()
        self.assertEqual((veri["kaynak"], veri["egitim_olay"]), ("veritabani", 321))

    def test_eski_kayitlarda_kaynak_belirtilmemis_sayilir(self):
        ayarlar = override_settings(ML_RISK_MODEL_YOLU=self.yol, ML_RISK_MODU="golge")
        ayarlar.enable()
        self.addCleanup(ayarlar.disable)
        ml_golge.modeli_yaz(kucuk_model(), self.yol)
        veri = dashboard_data.ml_karsilastirma()
        self.assertEqual((veri["kaynak"], veri["egitim_olay"]), ("belirtilmemiş", None))

    def test_dosyadaki_bilgi_degistirilse_zincirdeki_kaynak_gecerlidir(self):
        ayarlar = override_settings(ML_RISK_MODEL_YOLU=self.yol, ML_RISK_MODU="golge")
        ayarlar.enable()
        self.addCleanup(ayarlar.disable)
        ml_golge.modeli_yaz(kucuk_model(), self.yol, {"kaynak": "sentetik", "olay_sayisi": 10})
        veri = json.loads(Path(self.yol).read_text(encoding="utf-8"))
        veri["bilgi"] = {"kaynak": "veritabani", "olay_sayisi": 99999}          # sahte kaynak iddiası
        Path(self.yol).write_text(json.dumps(veri), encoding="utf-8")
        ml_golge._onbellek.clear()
        self.assertEqual(dashboard_data.ml_karsilastirma()["kaynak"], "sentetik")
