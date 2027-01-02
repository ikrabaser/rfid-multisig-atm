"""Köprünün çevrimdışı (stand-in) modu: belge, imza doğrulayıcıları, limitler, tek kullanımlık sayaç ve köprü entegrasyonu.
Sunucu yok: kuyruğa yazılanlar (sunucunun yükleyeceği satırlar) ve cevaplar denetlenir."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

import serial_bridge
import standin

UID = "a0a0a001"
SIMDI = datetime.datetime(2027, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)


def mac(n):
    return f"{n:016x}"                      # test MAC'i: doğrulayıcı yalnızca (belge, uid, sayaç, mac) özetine bakar


def belge(**ek):
    b = {
        "belge_id": "b" * 32, "terminal": "ATM-01", "baslangic": SIMDI.isoformat(), "bitis": (SIMDI + datetime.timedelta(hours=1)).isoformat(),
        "islem_limiti": "500.00", "kart_limiti": "1000.00", "terminal_limiti": "3000.00", "tutar_kati": 10,
        "kartlar": {UID: {"limit": "1000.00",
                          "sayaclar": {str(n): standin.dogrulayici("b" * 32, UID, n, mac(n)) for n in range(2, 8)}}},
    }
    b.update(ek)
    return b


class StandInTestleri(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self.gecici.cleanup)
        self.yol = Path(self.gecici.name) / "s.json"
        self.an = [SIMDI + datetime.timedelta(minutes=1)]
        self.s = standin.StandIn(self.yol, simdi=lambda: self.an[0])
        self.s.belge_kaydet(belge())

    def giris(self, n=2):
        self.assertTrue(self.s.kart_dogrula(UID, n, mac(n)))
        return self.s.giris(UID)

    def test_belge_yokken_ve_sure_disinda_kabul_yok(self):
        bos = standin.StandIn(Path(self.gecici.name) / "bos.json", simdi=lambda: self.an[0])
        self.assertIsNone(bos.kart_dogrula(UID, 2, mac(2)))
        self.an[0] = SIMDI + datetime.timedelta(hours=2)
        self.assertFalse(self.s.gecerli_mi())
        self.assertIsNone(self.s.kart_dogrula(UID, 2, mac(2)))

    def test_imza_dogrulayicisiyla_kontrol_edilir(self):
        self.assertIsNone(self.s.kart_dogrula(UID, 2, mac(3)))                    # yanlış MAC
        self.assertIsNone(self.s.kart_dogrula(UID, 99, mac(99)))                   # pencere dışı sayaç
        self.assertIsNone(self.s.kart_dogrula("a0a0a099", 2, mac(2)))              # belgede olmayan kart
        self.assertIsNone(self.s.kart_dogrula(UID, "", ""))                        # imzasız kart
        self.assertTrue(self.s.kart_dogrula(UID, 2, mac(2)))

    def test_ayni_okutma_kart_ve_pin_adiminda_gecer_sayac_tek_kullanimlik(self):
        self.assertTrue(self.s.kart_dogrula(UID, 2, mac(2)))                       # KART
        self.assertTrue(self.s.kart_dogrula(UID, 2, mac(2)))                       # PIN (aynı okutma)
        self.assertIsNone(self.s.kart_dogrula(UID, 1, mac(1)))                     # eski sayaç
        self.s.kart_oturumu.clear()                                                # oturum düştü (ör. yeniden başlatma/süre)
        self.assertIsNone(self.s.kart_dogrula(UID, 2, mac(2)))                     # aynı sayaç bir daha geçmez
        self.assertTrue(self.s.kart_dogrula(UID, 3, mac(3)))

    def test_cekme_limitleri(self):
        token = self.giris()
        self.assertEqual(self.s.cekme(token, "600")[:2], ("hata", "Cevrimdisi islem limiti"))
        self.assertEqual(self.s.cekme(token, "25")[0], "hata")
        self.assertEqual(self.s.cekme(token, "0")[0], "hata")
        self.assertEqual(self.s.cekme("SIdeadbeef", "100")[:2], ("hata", "Oturum gecersiz"))
        durum, yerel, kayit = self.s.cekme(token, "300")
        self.assertEqual(durum, "tamam")
        self.assertEqual(yerel, standin.YEREL_ID_TABANI + 1)
        self.assertEqual(kayit, {"belge": "b" * 32, "uid": UID, "tutar": "300.00", "sayac": "2", "mac": mac(2)})
        self.assertEqual(self.s.cekme(token, "100")[:2], ("hata", "Oturum gecersiz"))   # bir imza = bir çekme

    def test_kart_ve_terminal_toplam_limiti(self):
        for n, tutar in ((2, "500"), (3, "500")):
            self.assertEqual(self.s.cekme(self.giris(n), tutar)[0], "tamam")
        self.assertEqual(self.s.cekme(self.giris(4), "10")[:2], ("hata", "Cevrimdisi kart limiti"))   # 1000 doldu

    def test_terminal_toplam_limiti(self):
        b = belge(terminal_limiti="400.00")
        self.s.belge_kaydet(b)
        self.assertEqual(self.s.cekme(self.giris(), "300")[0], "tamam")
        self.assertEqual(self.s.cekme(self.giris(3), "200")[:2], ("hata", "Cevrimdisi ATM limiti"))

    def test_ayni_anahtar_yeniden_denemesi_ayni_sonucu_verir(self):
        token = self.giris()
        d1, yerel, _ = self.s.cekme(token, "200", "anahtar-1")
        d2, yerel2, kayit2 = self.s.cekme(token, "200", "anahtar-1")
        self.assertEqual((d1, d2, yerel2, kayit2), ("tamam", "tekrar", yerel, None))
        self.assertEqual(self.s.durum["kullanim"]["toplam"], "200")                  # iki kez sayılmadı

    def test_teslim_sonuclari_ve_limitin_geri_acilmasi(self):
        token = self.giris()
        _, yerel, _ = self.s.cekme(token, "300")
        self.s.kayit_baglandi(yerel, "k" * 32)
        self.assertEqual(self.s.teslim(yerel, "A"), ("tamam", "k" * 32, ("ALINDI", "0.00")))
        self.assertEqual(self.s.durum["kullanim"]["toplam"], "300")
        self.assertEqual(self.s.teslim(yerel, "H")[2], ("GERI", "300.00"))
        self.assertEqual(self.s.durum["kullanim"]["toplam"], "0")                    # para verilmedi: limit geri açıldı
        self.assertEqual(self.s.teslim(yerel, "K", "100x2")[2], ("KISMI", "100.00"))
        self.assertEqual(self.s.teslim(yerel, "K", "100x9")[0], "hata")              # eksik verme tutardan büyük olamaz
        self.assertEqual(self.s.teslim(999, "A")[0], "hata")
        self.assertEqual(self.s.teslim(yerel, "Z")[0], "hata")

    def test_durum_dosyadan_geri_yuklenir_sayac_yeniden_acilmaz(self):
        self.giris(2)
        yeni = standin.StandIn(self.yol, simdi=lambda: self.an[0])
        self.assertIsNone(yeni.kart_dogrula(UID, 2, mac(2)))                         # yeniden başlatma sayacı sıfırlamaz
        self.assertTrue(yeni.kart_dogrula(UID, 3, mac(3)))

    def test_yeni_belge_limitleri_sifirlar_ama_kullanilan_sayaclari_korur(self):
        self.s.cekme(self.giris(2), "400")
        self.s.belge_kaydet(belge(belge_id="c" * 32))
        self.assertEqual(self.s.durum["kullanim"]["toplam"], "0")
        self.assertEqual(self.s.durum["kullanim"]["son_sayac"][UID], 2)

    def test_yenilenmeli_mi(self):
        self.assertFalse(self.s.yenilenmeli_mi())                                    # ömrünün başında
        self.an[0] = SIMDI + datetime.timedelta(minutes=35)
        self.assertTrue(self.s.yenilenmeli_mi())                                     # yarısı geçti
        self.an[0] = SIMDI + datetime.timedelta(hours=3)
        self.assertTrue(self.s.yenilenmeli_mi())

    def test_bozuk_durum_dosyasi_bos_baslatir(self):
        self.yol.write_text("{bozuk", encoding="utf-8")
        self.assertIsNone(standin.StandIn(self.yol).belge())

    def test_negatif_listedeki_kart_belgede_olsa_da_reddedilir(self):
        self.assertTrue(self.s.negatif_kaydet([UID.upper()]))
        self.assertTrue(self.s.negatif_mi(UID))
        self.assertIsNone(self.s.kart_dogrula(UID, 2, mac(2)))                    # imza doğru, ama kart iptal/bloke
        self.assertTrue(self.s.negatif_kaydet([]))                                 # blokesi kalkan kart listeden çıkar
        self.assertTrue(self.s.kart_dogrula(UID, 2, mac(2)))

    def test_belgedeki_negatif_liste_saklanir_ve_gecersiz_liste_eskisini_bozmaz(self):
        self.s.belge_kaydet(belge(negatif=["A0A0A0FF", "a0a0a0ee"]))
        self.assertEqual(self.s.durum["negatif"], ["a0a0a0ee", "a0a0a0ff"])
        self.assertFalse(self.s.negatif_kaydet("bozuk"))                           # liste değil: son bilinen liste kalır
        self.assertFalse(self.s.negatif_kaydet(None))
        yeniden = standin.StandIn(self.yol, simdi=lambda: self.an[0])
        self.assertTrue(yeniden.negatif_mi("a0a0a0ff"))                            # dosyadan geri yüklenir

    def test_plan_tutari(self):
        self.assertEqual(standin.plan_tutari("200x8+100x1"), 1700)
        self.assertIsNone(standin.plan_tutari("abc"))


class KopruStandInTestleri(unittest.TestCase):
    """serial_bridge.Kopru: sunucu kapalıyken Arduino komutları ve günlüğe yazılanlar."""

    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.addCleanup(self.gecici.cleanup)
        d = Path(self.gecici.name)
        self.kopru = serial_bridge.Kopru("http://sunucu.test", "anahtar", terminal="ATM-01", kuyruk_yolu=d / "k.jsonl", standin_yolu=d / "s.json")
        self.kopru.standin._simdi = lambda: SIMDI + datetime.timedelta(minutes=1)
        self.kopru.standin.belge_kaydet(belge())
        yok = mock.patch.object(self.kopru.oturum, "post", side_effect=requests.exceptions.ConnectionError("yok"))
        yok.start()
        self.addCleanup(yok.stop)

    def kuyruk(self):
        return self.kopru.kuyruk._oku()

    def test_sunucu_kapaliyken_imzali_kart_cekme_teslim(self):
        self.assertEqual(self.kopru.isle(f"KART|{UID}|2|{mac(2)}"), "TIP|MUSTERI")
        giris = self.kopru.isle(f"PIN|{UID}|1234|2|{mac(2)}")
        self.assertRegex(giris, r"^GIRIS\|SI[0-9a-f]{8}\|Musteri$")
        token = giris.split("|")[1]
        cevap = self.kopru.isle(f"ISLEM|{token}|C|300||abc")
        self.assertEqual(cevap, f"TAMAM|Cevrimdisi|{standin.YEREL_ID_TABANI + 1}|")
        self.assertEqual(self.kopru.isle(f"TESLIM|{standin.YEREL_ID_TABANI + 1}|A"), "TESLIM|ALINDI|0.00")
        satirlar = [g for g in self.kuyruk() if g["olay"].startswith("standin_")]
        self.assertEqual([g["olay"] for g in satirlar], ["standin_islem", "standin_teslim"])
        self.assertEqual(satirlar[0]["veri"], {"belge": "b" * 32, "uid": UID, "tutar": "300.00", "sayac": "2", "mac": mac(2)})
        self.assertEqual(satirlar[1]["veri"], {"kayit": satirlar[0]["id"], "durum": "ALINDI"})      # teslim, çekme satırına bağlı
        ham = json.dumps(self.kuyruk())
        self.assertNotIn("1234", ham)                                                             # PIN günlüğe girmez
        self.assertNotIn(token, ham)

    def test_negatif_liste_cevrimdisiyken_de_gecerlidir_ve_sik_sik_istenmez(self):
        cevap = {"ok": True, "negatif": [UID]}
        with mock.patch.object(self.kopru, "_post", return_value=cevap) as post:
            self.kopru._negatif_yenile()
            self.kopru._negatif_yenile()                                           # aralık dolmadan ikinci istek yok
        self.assertEqual([c.args[0] for c in post.call_args_list], ["/api/standin/negatif/"])
        self.assertEqual(self.kopru.isle(f"KART|{UID}|2|{mac(2)}"), "HATA|Sunucu kapali")   # sunucu yok + negatif listede

    def test_negatif_liste_alinamazsa_eskisi_kalir(self):
        self.kopru.standin.negatif_kaydet([UID])
        with mock.patch.object(self.kopru, "_post", return_value={"ok": False, "hata": "Sunucu kapali"}):
            self.kopru._negatif_yenile()
        self.assertTrue(self.kopru.standin.negatif_mi(UID))

    def test_belgede_olmayan_kart_ya_da_imzasiz_kart_kapali_cevabi_alir(self):
        self.assertEqual(self.kopru.isle("KART|a0a0a099|2|" + mac(2)), "HATA|Sunucu kapali")
        self.assertEqual(self.kopru.isle(f"KART|{UID}"), "HATA|Sunucu kapali")
        self.assertEqual(self.kopru.isle(f"KART|{UID}|2|{mac(3)}"), "HATA|Sunucu kapali")

    def test_cevrimdisi_yalnizca_cekme_ve_diger_komutlar_kapali(self):
        self.kopru.isle(f"KART|{UID}|2|{mac(2)}")
        token = self.kopru.isle(f"PIN|{UID}|1234|2|{mac(2)}").split("|")[1]
        self.assertEqual(self.kopru.isle(f"BAKIYE|{token}"), "HATA|Cevrimdisi bakiye yok")
        self.assertEqual(self.kopru.isle(f"ISLEM|{token}|H|100|100002|x"), "HATA|Cevrimdisi sadece cekme")
        self.assertEqual(self.kopru.isle(f"PINDEGIS|{token}|1234|5678"), "HATA|Cevrimdisi PIN degismez")
        for komut in ("BEKLEYEN", "DURUM|1", "KASAAC|b0b0b003|3333"):
            self.assertEqual(self.kopru.isle(komut), "HATA|Sunucu kapali", komut)

    def test_stand_in_kapaliysa_davranis_degismez(self):
        d = Path(self.gecici.name)
        kopru = serial_bridge.Kopru("http://sunucu.test", "anahtar", kuyruk_yolu=d / "k2.jsonl")
        self.assertIsNone(kopru.standin)
        with mock.patch.object(kopru.oturum, "post", side_effect=requests.exceptions.ConnectionError("yok")):
            self.assertEqual(kopru.isle(f"KART|{UID}|2|{mac(2)}"), "HATA|Sunucu kapali")

    def test_belge_suresi_dolunca_cevrimdisi_islem_yok(self):
        self.kopru.standin._simdi = lambda: SIMDI + datetime.timedelta(hours=3)
        self.assertEqual(self.kopru.isle(f"KART|{UID}|2|{mac(2)}"), "HATA|Sunucu kapali")

    def test_teslim_yerel_olmayan_islem_sunucuya_gider(self):
        self.assertEqual(self.kopru.isle("TESLIM|42|A"), "HATA|Sunucu kapali")                   # gerçek işlem no: yerelde ele alınmaz

    def test_cevrimdisi_cekme_gunlugu_yuklenmeden_kuyruktan_silinmez(self):
        self.kopru.isle(f"KART|{UID}|2|{mac(2)}")
        token = self.kopru.isle(f"PIN|{UID}|1234|2|{mac(2)}").split("|")[1]
        self.kopru.isle(f"ISLEM|{token}|C|100||")
        self.assertTrue(self.kopru._standin_dolu)
        self.kopru._kuyrugu_bosalt(zorla=True)                                                    # sunucu hâlâ yok: satırlar durur
        self.assertTrue(any(g["olay"] == "standin_islem" for g in self.kuyruk()))
        self.assertTrue(self.kopru._standin_dolu)

    def test_kuyruktaki_eski_stand_in_satiri_acilista_bilinir(self):
        self.kopru.isle(f"KART|{UID}|2|{mac(2)}")
        token = self.kopru.isle(f"PIN|{UID}|1234|2|{mac(2)}").split("|")[1]
        self.kopru.isle(f"ISLEM|{token}|C|100||")
        d = Path(self.gecici.name)
        yeniden = serial_bridge.Kopru("http://sunucu.test", "anahtar", kuyruk_yolu=d / "k.jsonl", standin_yolu=d / "s.json")
        self.assertTrue(yeniden._standin_dolu)


if __name__ == "__main__":
    unittest.main()
