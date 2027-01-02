"""Çevrimdışı (stand-in) mod, SUNUCU tarafı: belge, ayrılan limit (provizyon), yüklenen çevrimdışı çekmelerin yeniden doğrulanması
ve deftere işlenmesi; köprüyle uçtan uca (sunucu kesilir, geri gelir)."""
import importlib.util
import io
import json
import sys
import tempfile
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import baglam, kart_imzasi, ledger, provizyon, services, sms, standin, terminal as terminal_modulu, ucret
from .hashlog import zinciri_dogrula
from .models import (Bildirim, Hesap, Islem, Kart, LogKaydi, Provizyon, StandInBelgesi, StandInIslemi, StandInKart)
from .tests import Yardimci

KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK / "bridge"))
import serial_bridge                      # noqa: E402
import standin as kopru_standin           # noqa: E402  (köprü tarafı modülü)

ANAHTAR = "gelistirme-kopru-anahtari"
ALI = "a0a0a001"


def olaylar(ad):
    return [json.loads(k.veri) for k in LogKaydi.objects.filter(olay_turu=ad)]


class StandInSunucuYardimcisi(Yardimci):
    def yenile_hesap(self, h):
        h.refresh_from_db()
        return h

    def setUp(self):
        self.hazirla()
        self.zaman = timezone.now()
        Kart.objects.filter(uid=ALI).update(imza_sayaci=1, imza_zamani=self.zaman)          # imzalı okutma yapmış kart
        Kart.objects.filter(uid="a0a0a002").update(imza_sayaci=1, imza_zamani=self.zaman - timedelta(minutes=1))

    def belge(self, kod="ATM-01"):
        return standin.belge_uret(kod)

    def satir(self, belge, uid=ALI, sayac=2, tutar="300", mac=None, kayit_id=None, zaman=None, belge_id=None):
        kayit_id = kayit_id or uuid.uuid4().hex
        veri = {"belge": belge_id or belge["belge_id"], "uid": uid, "tutar": tutar, "sayac": str(sayac),
                "mac": mac if mac is not None else kart_imzasi.mac_hesapla(uid, sayac)}
        return kayit_id, veri

    def yukle(self, belge, terminal="ATM-01", zaman=None, **kw):
        kayit_id, veri = self.satir(belge, **kw)
        return standin.gunluk_olayi("standin_islem", kayit_id, zaman or timezone.now(), veri, terminal), kayit_id


@override_settings(MESAI_DISI_KURALI=False, STANDIN_ACIK=True)
class BelgeTestleri(StandInSunucuYardimcisi, TestCase):
    def test_kapaliyken_belge_verilmez(self):
        with override_settings(STANDIN_ACIK=False):
            with self.assertRaises(standin.StandInHatasi) as e:
                self.belge()
        self.assertEqual(e.exception.kod, "standin_kapali")

    def test_belge_limitler_kartlar_ve_dogrulayicilar(self):
        b = self.belge()
        self.assertEqual((b["islem_limiti"], b["kart_limiti"], b["terminal_limiti"], b["tutar_kati"]), ("500.00", "1000.00", "3000.00", 10))
        self.assertEqual(set(b["kartlar"]), {ALI, "a0a0a002"})
        ali = b["kartlar"][ALI]
        self.assertEqual(ali["limit"], "1000.00")
        self.assertEqual(sorted(ali["sayaclar"], key=int), ["2", "3", "4", "5", "6", "7"])      # kayıtlı sayaç 1: sonraki 6
        mac = kart_imzasi.mac_hesapla(ALI, 3)
        self.assertEqual(ali["sayaclar"]["3"], standin.dogrulayici(b["belge_id"], ALI, 3, mac))
        self.assertNotIn(mac, json.dumps(b))                                                     # belgede MAC (anahtar) yok
        self.assertNotIn("imza_anahtari", json.dumps(b).lower())

    def test_sunucu_ve_kopru_ayni_dogrulayiciyi_uretir(self):
        self.assertEqual(standin.dogrulayici("b1", ALI, 5, "ab" * 8), kopru_standin.dogrulayici("b1", ALI, 5, "ab" * 8))

    def test_kartlar_icin_hesapta_provizyon_ayrilir(self):
        self.belge()
        ps = Provizyon.objects.filter(tur="STANDIN")
        self.assertEqual(ps.count(), 2)
        self.assertEqual({p.tutar for p in ps}, {Decimal("1000.00")})
        self.assertEqual(provizyon.kullanilabilir(self.yenile_hesap(self.ali)), Decimal("999000.00"))
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))                           # bakiye/defter değişmez
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_imzasiz_ve_bloke_kartlar_alinmaz(self):
        Kart.objects.filter(uid="a0a0a002").update(imza_sayaci=0)
        Kart.objects.filter(uid=ALI).update(bloke=True)
        self.assertEqual(self.belge()["kartlar"], {})

    def test_kullanilabilir_bakiye_kadar_ayrilir(self):
        Hesap.objects.filter(hesap_no="100002").update(bakiye=Decimal("255.00"))
        b = self.belge()
        self.assertEqual(b["kartlar"]["a0a0a002"]["limit"], "250.00")                            # 10 TL'nin katına iner
        Hesap.objects.filter(hesap_no="100002").update(bakiye=Decimal("5.00"))
        self.assertNotIn("a0a0a002", self.belge()["kartlar"])

    def test_yeni_belge_oncekini_gecersiz_kilar_ve_limitleri_serbest_birakir(self):
        eski = self.belge()
        yeni = self.belge()
        self.assertEqual(StandInBelgesi.objects.get(belge_id=eski["belge_id"]).durum, "YERINE_GECTI")
        self.assertEqual(StandInBelgesi.objects.filter(durum="AKTIF").count(), 1)
        self.assertEqual(Provizyon.objects.filter(tur="STANDIN", durum="AKTIF").count(), 2)      # eskiler serbest, yeniler aktif
        self.assertEqual(provizyon.kullanilabilir(self.yenile_hesap(self.ali)), Decimal("999000.00"))
        self.assertNotEqual(eski["belge_id"], yeni["belge_id"])

    def test_belge_sunucuya_kaydedilir_ve_zincire_yazilir(self):
        b = self.belge()
        kayit = StandInBelgesi.objects.get(belge_id=b["belge_id"])
        self.assertEqual((kayit.terminal.kod, kayit.kartlar.count()), ("ATM-01", 2))
        self.assertEqual(olaylar("standin_belgesi_verildi")[0]["kart_sayisi"], 2)
        self.assertTrue(zinciri_dogrula()["saglam"])

    def test_api_anahtar_ister_ve_kapaliyken_hata_doner(self):
        c = Client()
        h = {"X-Kopru-Anahtari": ANAHTAR, "X-Terminal-Id": "ATM-01"}
        self.assertEqual(c.post("/api/standin/belge/", data="{}", content_type="application/json").status_code, 401)
        r = c.post("/api/standin/belge/", data="{}", content_type="application/json", headers=h).json()
        self.assertTrue(r["ok"] and r["belge"]["terminal"] == "ATM-01")
        with override_settings(STANDIN_ACIK=False):
            r = c.post("/api/standin/belge/", data="{}", content_type="application/json", headers=h)
        self.assertEqual((r.status_code, r.json()["kod"]), (400, "standin_kapali"))


@override_settings(MESAI_DISI_KURALI=False, STANDIN_ACIK=True)
class YuklemeTestleri(StandInSunucuYardimcisi, TestCase):
    def test_gecerli_cekme_deftere_islenir_provizyondan_dusulur_ve_sms_gider(self):
        b = self.belge()
        sms.BellekSmsSaglayici.gelen.clear()
        kayit, kid = self.yukle(b, tutar="300", sayac=2)
        self.assertEqual((kayit.durum, kayit.uyarilar), ("UYGULANDI", ""))
        islem = kayit.islem
        self.assertEqual((islem.tur, islem.tutar, islem.durum, islem.terminal, islem.baslatan_uid), ("CEKME", Decimal("300.00"), "UYGULANDI", "ATM-01", ALI))
        self.assertEqual(self.yenile(self.ali), Decimal("999700.00"))
        self.assertEqual(provizyon.kullanilabilir(self.yenile_hesap(self.ali)), Decimal("999000.00"))   # 700 hâlâ ayrılı (1000 - 300)
        sk = StandInKart.objects.get(belge__belge_id=b["belge_id"], kart__uid=ALI)
        self.assertEqual(sk.kullanilan, Decimal("300.00"))
        self.assertEqual(Kart.objects.get(uid=ALI).imza_sayaci, 2)                                        # sayaç ilerledi
        self.assertTrue(any("300,00 TL çekildi" in m for _, m in sms.BellekSmsSaglayici.gelen))
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertTrue(zinciri_dogrula()["saglam"])

    def test_ayni_satir_iki_kez_yuklenirse_bir_kez_islenir(self):
        b = self.belge()
        kayit_id, veri = self.satir(b, tutar="300")
        for _ in range(2):
            standin.gunluk_olayi("standin_islem", kayit_id, timezone.now(), veri, "ATM-01")
        self.assertEqual(StandInIslemi.objects.count(), 1)
        self.assertEqual(self.yenile(self.ali), Decimal("999700.00"))

    def test_imzasi_gecersiz_islem_reddedilir_borclandirilmaz(self):
        b = self.belge()
        kayit, _ = self.yukle(b, mac="0" * 16)
        self.assertEqual((kayit.durum, kayit.neden), ("REDDEDILDI", "imza geçersiz"))
        self.assertIsNone(kayit.islem_id)
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))
        self.assertEqual(Kart.objects.get(uid=ALI).imza_sayaci, 1)
        self.assertTrue(olaylar("standin_imza_gecersiz"))

    def test_sayac_tekrari_reddedilir(self):
        b = self.belge()
        self.assertEqual(self.yukle(b, sayac=2)[0].durum, "UYGULANDI")
        kayit, _ = self.yukle(b, sayac=2, tutar="100")                                                   # aynı okutma, ikinci çekme
        self.assertEqual((kayit.durum, kayit.neden.startswith("sayaç tekrarı")), ("REDDEDILDI", True))
        self.assertEqual(self.yenile(self.ali), Decimal("999700.00"))
        self.assertTrue(olaylar("standin_sayac_tekrar"))

    def test_bilinmeyen_belge_baska_terminal_ve_kart(self):
        b = self.belge()
        self.assertEqual(self.yukle(b, belge_id="f" * 32)[0].neden, "belge tanımsız ya da başka terminalin")
        self.assertEqual(self.yukle(b, terminal="ATM-02")[0].neden, "belge tanımsız ya da başka terminalin")
        self.assertEqual(self.yukle(b, uid="cccccccc")[0].neden, "kart tanımsız")
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))

    def test_limit_asimi_islenir_ama_uyari_ve_bildirim_uretir(self):
        b = self.belge()
        kayit, _ = self.yukle(b, tutar="800")                                                            # işlem limiti 500
        self.assertEqual(kayit.durum, "UYGULANDI")                                                        # para verildi: borçlandırılır
        self.assertIn("islem_limiti_asildi", kayit.uyarilar)
        self.assertEqual(self.yenile(self.ali), Decimal("999200.00"))
        self.assertTrue(Bildirim.objects.filter(olay="standin_uyari").exists())

    def test_kart_ve_terminal_toplam_asimi_uyarilir(self):
        b = self.belge()
        self.assertEqual(self.yukle(b, sayac=2, tutar="500")[0].uyarilar, "")
        self.assertEqual(self.yukle(b, sayac=3, tutar="500")[0].uyarilar, "")
        kayit, _ = self.yukle(b, sayac=4, tutar="500")                                                    # kart toplamı 1500 > 1000
        self.assertIn("kart_limiti_asildi", kayit.uyarilar)

    def test_sure_disi_zaman_uyarilir(self):
        b = self.belge()
        kayit, _ = self.yukle(b, zaman=timezone.now() + timedelta(hours=5))
        self.assertIn("sure_disi", kayit.uyarilar)

    def test_bakiye_yetmezse_risk_ustlenilir_ve_yoneticilere_bildirilir(self):
        b = self.belge()
        Provizyon.objects.filter(tur="STANDIN").update(durum="SERBEST")                                   # limit süresi dolmuş/kapanmış
        Hesap.objects.filter(hesap_no="100001").update(bakiye=Decimal("100.00"))
        kayit, _ = self.yukle(b, tutar="300")
        self.assertEqual(kayit.durum, "RISK_USTLENILDI")
        self.assertEqual(kayit.islem.durum, "BASARISIZ")
        self.assertEqual(self.yenile(self.ali), Decimal("100.00"))                                        # borçlandırılamadı, eksiye düşmedi
        self.assertTrue(Bildirim.objects.filter(olay="standin_uyari", metin__contains="RİSK ÜSTLENİLDİ").exists())

    def test_risk_ustlenilen_nakit_zarar_hesabina_gercek_kayit_olur(self):
        b = self.belge()
        Provizyon.objects.filter(tur="STANDIN").update(durum="SERBEST")
        Hesap.objects.filter(hesap_no="100001").update(bakiye=Decimal("100.00"), acilis_bakiyesi=Decimal("100.00"))
        kayit, _ = self.yukle(b, tutar="300")
        self.assertEqual(kayit.durum, "RISK_USTLENILDI")
        z = Islem.objects.get(tur="ZARAR")
        self.assertEqual((z.kaynak_islem_id, z.tutar, z.durum), (kayit.islem_id, Decimal("300.00"), "UYGULANDI"))
        self.assertEqual(sorted((h.hesap.tur, h.yon) for h in z.hareketler.all()), [("KASA", "ALACAK"), ("ZARAR", "BORC")])
        self.assertEqual(self.yenile(Hesap.objects.get(tur="ZARAR")), Decimal("300.00"))
        self.assertEqual(self.yenile(self.kasa), Decimal("9999700.00"))                                   # nakit gerçekten çıktı
        self.assertEqual(self.yenile(self.ali), Decimal("100.00"))                                        # müşteri borçlandırılmadı
        m = ledger.mutabakat()
        self.assertTrue(m["saglam"], m)
        self.assertEqual(m["zarar"], "300.00")
        self.assertEqual(json.loads(LogKaydi.objects.filter(olay_turu="zarar_kaydi").last().veri)["tutar"], "300.00")

    def test_zarar_kaydi_ayni_islem_icin_bir_kez_yazilir(self):
        b = self.belge()
        Provizyon.objects.filter(tur="STANDIN").update(durum="SERBEST")
        Hesap.objects.filter(hesap_no="100001").update(bakiye=Decimal("100.00"), acilis_bakiyesi=Decimal("100.00"))
        kayit, _ = self.yukle(b, tutar="300")
        self.assertIsNone(ucret.zarar_yaz(Islem.objects.get(id=kayit.islem_id), "tekrar"))
        self.assertEqual(Islem.objects.filter(tur="ZARAR").count(), 1)

    def test_basarili_standin_cekmede_zarar_yazilmaz(self):
        b = self.belge()
        self.yukle(b, tutar="300")
        self.assertFalse(Islem.objects.filter(tur="ZARAR").exists())

    def test_gecersiz_tutar_reddedilir(self):
        b = self.belge()
        for tutar in ("abc", "0", "-5"):
            self.assertEqual(self.yukle(b, tutar=tutar)[0].durum, "REDDEDILDI", tutar)

    def test_teslim_alindi_ve_alinmadi(self):
        b = self.belge()
        kayit, kid = self.yukle(b, sayac=2, tutar="300")
        standin.gunluk_olayi("standin_teslim", uuid.uuid4().hex, timezone.now(), {"kayit": kid, "durum": "ALINDI"}, "ATM-01")
        self.assertEqual(Islem.objects.get(id=kayit.islem_id).teslim, "ALINDI")
        kayit2, kid2 = self.yukle(b, sayac=3, tutar="200")
        self.assertEqual(self.yenile(self.ali), Decimal("999500.00"))
        standin.gunluk_olayi("standin_teslim", uuid.uuid4().hex, timezone.now(), {"kayit": kid2, "durum": "ALINMADI"}, "ATM-01")
        self.assertEqual(Islem.objects.get(id=kayit2.islem_id).teslim, "GERI_ALINDI")
        self.assertEqual(self.yenile(self.ali), Decimal("999700.00"))                                     # 200 ters kayıtla iade
        self.assertTrue(ledger.mutabakat()["saglam"])

    def test_bilinmeyen_kayda_teslim_yoksayilir(self):
        self.assertIsNone(standin.gunluk_olayi("standin_teslim", uuid.uuid4().hex, timezone.now(), {"kayit": "x" * 32, "durum": "ALINDI"}, "ATM-01"))

    def test_gunluk_yukle_standin_satirlarini_isler_ve_tekrari_yoksayar(self):
        b = self.belge()
        kid, veri = self.satir(b, tutar="300")
        girdi = {"id": kid, "zaman": timezone.now().isoformat(), "olay": "standin_islem", "veri": veri}
        with baglam.terminal_baglami("ATM-01"):
            self.assertEqual(terminal_modulu.gunluk_yukle([girdi], "ATM-01"), {"kabul": 1, "tekrar": 0, "red": 0})
            self.assertEqual(terminal_modulu.gunluk_yukle([girdi], "ATM-01"), {"kabul": 0, "tekrar": 1, "red": 0})
        self.assertEqual(self.yenile(self.ali), Decimal("999700.00"))
        self.assertEqual(StandInIslemi.objects.get().kayit_id, kid)

    def test_isleme_hatasi_yuklemeyi_bozmaz(self):
        from unittest import mock
        with mock.patch.object(standin, "_islem_isle", side_effect=RuntimeError("beklenmedik")), self.assertLogs("banka.standin", "ERROR"):
            self.assertIsNone(standin.gunluk_olayi("standin_islem", uuid.uuid4().hex, timezone.now(), {}, "ATM-01"))
        self.assertTrue(olaylar("standin_isleme_hatasi"))


@override_settings(MESAI_DISI_KURALI=False, STANDIN_ACIK=True)
class IptalVeKomutTestleri(StandInSunucuYardimcisi, TestCase):
    def test_iptal_limitleri_serbest_birakir(self):
        b = self.belge()
        standin.iptal(b["belge_id"][:8], "Ayse Gorevli", "Terminal calindi")
        self.assertEqual(StandInBelgesi.objects.get().durum, "IPTAL")
        self.assertEqual(Provizyon.objects.filter(tur="STANDIN", durum="AKTIF").count(), 0)
        self.assertEqual(provizyon.kullanilabilir(self.yenile_hesap(self.ali)), Decimal("1000000.00"))
        for fonk in (lambda: standin.iptal(b["belge_id"][:8], "Ayse", "ikinci iptal"), lambda: standin.iptal("zzzz", "Ayse", "olmayan belge"),
                     lambda: standin.iptal(b["belge_id"][:8], "", "kısa")):
            with self.assertRaises(standin.StandInHatasi):
                fonk()

    def test_iptal_sonrasi_yuklenen_islem_uyari_alir(self):
        b = self.belge()
        standin.iptal(b["belge_id"], "Ayse Gorevli", "Terminal calindi")
        kayit, _ = self.yukle(b, tutar="300")
        self.assertIn("belge_iptal", kayit.uyarilar)

    def test_provizyon_suresi_dolunca_stand_in_limiti_kapanir(self):
        self.belge()
        Provizyon.objects.filter(tur="STANDIN").update(son_tarih=timezone.now() - timedelta(minutes=1))
        self.assertEqual(provizyon.suresi_dolanlari_kapat(), 2)
        self.assertEqual(Provizyon.objects.filter(tur="STANDIN", durum="SURESI_DOLDU").count(), 2)

    def test_stand_in_provizyonu_provizyon_komutuyla_kapatilamaz(self):
        self.belge()
        pid = Provizyon.objects.filter(tur="STANDIN").first().id
        with self.assertRaises(provizyon.ProvizyonHatasi) as e:
            provizyon.serbest_birak(pid, "Ayse", "elle kapatma denemesi")
        self.assertEqual(e.exception.kod, "tur")

    def test_komut_liste_ve_iptal(self):
        b = self.belge()
        self.yukle(b, tutar="800")
        cikti = io.StringIO()
        call_command("standin", "liste", stdout=cikti)
        self.assertIn(b["belge_id"][:8], cikti.getvalue())
        self.assertIn("800.00", cikti.getvalue())
        cikti = io.StringIO()
        call_command("standin", "liste", "--risk", stdout=cikti)
        self.assertIn("islem_limiti_asildi", cikti.getvalue())
        cikti = io.StringIO()
        call_command("standin", "iptal", b["belge_id"][:8], "--yapan", "Ayse Gorevli", "--neden", "Terminal calindi", stdout=cikti)
        self.assertIn("iptal edildi", cikti.getvalue())
        for args in (("iptal",), ("iptal", "yok", "--yapan", "A", "--neden", "olmayan belge")):
            with self.assertRaises(CommandError):
                call_command("standin", *args, stdout=io.StringIO())


# ------------------------------------------------------------------ uçtan uca: gerçek köprü + gerçek API, sunucu kesilip açılır

class DjangoOturum:
    """requests.Session yerine geçer: istekleri Django test istemcisine yollar; `kapali` iken bağlantı hatası verir."""

    def __init__(self, istemci):
        self.istemci, self.kapali, self.headers, self.verify = istemci, False, {}, None

    def post(self, url, json=None, timeout=None):
        if self.kapali:
            raise requests.exceptions.ConnectionError("sunucu kesildi")
        yol = url.replace("http://sunucu.test", "")
        r = self.istemci.post(yol, data=__import__("json").dumps(json or {}), content_type="application/json",
                              headers={"X-Kopru-Anahtari": ANAHTAR, "X-Terminal-Id": "ATM-01"})

        class Yanit:
            status_code = r.status_code

            def json(_):
                return r.json()
        return Yanit()


@override_settings(MESAI_DISI_KURALI=False, STANDIN_ACIK=True)
class UctanUcaTestleri(StandInSunucuYardimcisi, TestCase):
    def setUp(self):
        super().setUp()
        self.gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self.gecici.cleanup)
        self.kopru = serial_bridge.Kopru("http://sunucu.test", ANAHTAR, terminal="ATM-01", kuyruk_yolu=Path(self.gecici.name) / "k.jsonl",
                                         standin_yolu=Path(self.gecici.name) / "s.json")
        self.oturum = DjangoOturum(Client())
        self.kopru.oturum = self.oturum
        for ad, deger in (("CEVRIMDISI_BEKLEME_SN", 0), ("BOSALT_ARALIK_SN", 0)):
            eski = getattr(serial_bridge, ad)
            setattr(serial_bridge, ad, deger)
            self.addCleanup(setattr, serial_bridge, ad, eski)

    def mac(self, n, uid=ALI):
        return kart_imzasi.mac_hesapla(uid, n)

    def musteri_oturumu(self, n, uid=ALI):
        self.assertEqual(self.kopru.isle(f"KART|{uid}|{n}|{self.mac(n, uid)}"), "TIP|MUSTERI")
        cevap = self.kopru.isle(f"PIN|{uid}|1234|{n}|{self.mac(n, uid)}")
        self.assertTrue(cevap.startswith("GIRIS|"), cevap)
        return cevap.split("|")[1]

    def test_sunucu_kesilir_cekme_yapilir_sunucu_gelince_deftere_islenir(self):
        # 1) çevrimiçi: belge köprüye iner, hesapta limit ayrılır
        self.assertEqual(self.kopru.isle(f"KART|{ALI}"), "TIP|MUSTERI")
        self.assertIsNotNone(self.kopru.standin.belge())
        self.assertEqual(Provizyon.objects.filter(tur="STANDIN", durum="AKTIF").count(), 2)
        # 2) sunucu kesilir: imzalı kartla çevrimdışı çekme
        self.oturum.kapali = True
        self.assertEqual(self.kopru.isle("BEKLEYEN"), "HATA|Sunucu kapali")                      # çevrimdışı yalnızca kart/PIN/çekme
        token = self.musteri_oturumu(2)
        self.assertTrue(token.startswith("SI"))
        self.assertEqual(self.kopru.isle(f"BAKIYE|{token}"), "HATA|Cevrimdisi bakiye yok")
        cevap = self.kopru.isle(f"ISLEM|{token}|C|300||anahtar-1")
        self.assertRegex(cevap, r"^TAMAM\|Cevrimdisi\|10000000\d\d\|$")
        yerel = cevap.split("|")[2]
        self.assertEqual(self.kopru.isle(f"TESLIM|{yerel}|A"), "TESLIM|ALINDI|0.00")
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))                            # sunucu henüz bilmiyor
        # 3) sunucu geri gelir: ilk istekte günlük yüklenir
        self.oturum.kapali = False
        self.assertEqual(self.kopru.isle("KART|a0a0a002"), "TIP|MUSTERI")
        self.assertEqual(self.yenile(self.ali), Decimal("999700.00"))
        kayit = StandInIslemi.objects.get()
        self.assertEqual((kayit.durum, kayit.uyarilar, kayit.tutar), ("UYGULANDI", "", Decimal("300.00")))
        self.assertEqual(kayit.islem.teslim, "ALINDI")
        self.assertEqual(Kart.objects.get(uid=ALI).imza_sayaci, 2)
        self.assertTrue(self.kopru.kuyruk.bos_mu())
        self.assertTrue(ledger.mutabakat()["saglam"])
        self.assertTrue(zinciri_dogrula()["saglam"])
        # günlükte PIN, token ve bakiye yoktur
        ham = "".join(l.veri for l in LogKaydi.objects.filter(olay_turu="terminal_gunlugu"))
        self.assertNotIn("1234", ham)
        self.assertNotIn(token, ham)

    def test_para_alinmazsa_cevrimdisi_cekme_ters_kaydedilir(self):
        self.kopru.isle(f"KART|{ALI}")
        self.oturum.kapali = True
        token = self.musteri_oturumu(2)
        yerel = self.kopru.isle(f"ISLEM|{token}|C|200||a2").split("|")[2]
        self.assertEqual(self.kopru.isle(f"TESLIM|{yerel}|H"), "TESLIM|GERI|200.00")
        self.oturum.kapali = False
        self.kopru.isle("KART|a0a0a002")
        self.assertEqual(self.yenile(self.ali), Decimal("1000000.00"))                            # düşüldü ve iade edildi
        self.assertEqual(StandInIslemi.objects.get().islem.teslim, "GERI_ALINDI")

    def test_kopru_tutulan_limitleri_asan_islemi_baslamadan_reddeder(self):
        self.kopru.isle(f"KART|{ALI}")
        self.oturum.kapali = True
        token = self.musteri_oturumu(2)
        self.assertEqual(self.kopru.isle(f"ISLEM|{token}|C|600||"), "HATA|Cevrimdisi islem limiti")
        self.assertEqual(self.kopru.isle(f"ISLEM|{token}|C|25||"), "HATA|Tutar 10 TL kati olmali")
        self.assertEqual(self.kopru.isle(f"ISLEM|{token}|H|100|100002|"), "HATA|Cevrimdisi sadece cekme")
        self.oturum.kapali = False
        self.kopru.isle("KART|a0a0a002")
        self.assertFalse(StandInIslemi.objects.exists())                                           # hiçbiri günlüğe girmedi

    def test_yerel_token_sunucu_geri_gelse_de_yerelde_biter(self):
        self.kopru.isle(f"KART|{ALI}")
        self.oturum.kapali = True
        token = self.musteri_oturumu(2)
        self.oturum.kapali = False
        self.assertRegex(self.kopru.isle(f"ISLEM|{token}|C|100||"), r"^TAMAM\|Cevrimdisi\|")       # sunucuya gitmez
        self.kopru.isle("KART|a0a0a002")
        self.assertEqual(self.yenile(self.ali), Decimal("999900.00"))

    def test_standin_kapaliyken_kopru_cevrimdisi_islem_yapmaz(self):
        with override_settings(STANDIN_ACIK=False):
            self.kopru.isle(f"KART|{ALI}")
        self.assertIsNone(self.kopru.standin.belge())
        self.oturum.kapali = True
        self.assertEqual(self.kopru.isle(f"KART|{ALI}|2|{self.mac(2)}"), "HATA|Sunucu kapali")

    def test_belge_yenileme_cevrimdisiyken_ve_gunluk_doluyken_yapilmaz(self):
        self.kopru.isle(f"KART|{ALI}")
        ilk = self.kopru.standin.belge()["belge_id"]
        self.kopru.isle(f"KART|{ALI}")                                                              # belge taze: yeniden istenmez
        self.assertEqual(self.kopru.standin.belge()["belge_id"], ilk)
        self.assertEqual(StandInBelgesi.objects.count(), 1)
