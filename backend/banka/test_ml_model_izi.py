"""Skorun hangi modelle üretildiği hash zincirinden okunur (`ml_risk_golge` kaydındaki model mührü): sözlük ve son eğitim mührü."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from . import hashlog, ml_golge
from .models import Islem, LogKaydi
from .tests import Yardimci


class ModelIziTestleri(Yardimci, TestCase):
    def setUp(self):
        self.hazirla()

    def islem(self):
        return Islem.objects.create(hesap=self.ali, tur="CEKME", tutar=10, baslatan_uid="a0a0a001", ml_puan=50, risk_skoru=0)

    def golge_kaydi(self, islem, muhur="a" * 16):
        ml_golge.kayit_yaz(islem, {"puan": 50, "skor": 0.5, "gerekce": [], "muhur": muhur}, {"skor": 0, "karar": "GEC"})

    def test_islem_kendi_modelinin_muhruyle_eslesir(self):
        i1, i2 = self.islem(), self.islem()
        self.golge_kaydi(i1, "a" * 16)
        self.golge_kaydi(i2, "b" * 16)
        self.assertEqual(ml_golge.skor_modelleri([i1.id, i2.id]), {i1.id: "a" * 16, i2.id: "b" * 16})

    def test_kaydi_olmayan_islem_sozlukte_yoktur(self):
        i1, i2 = self.islem(), self.islem()
        self.golge_kaydi(i1)
        self.assertEqual(list(ml_golge.skor_modelleri([i1.id, i2.id])), [i1.id])

    def test_istenmeyen_islemler_ve_baska_olaylar_karismaz(self):
        i1, i2 = self.islem(), self.islem()
        self.golge_kaydi(i1)
        self.golge_kaydi(i2)
        hashlog.kayit_ekle("baska_olay", {"islem_id": i1.id, "model": "z" * 16})
        self.assertEqual(ml_golge.skor_modelleri([i1.id]), {i1.id: "a" * 16})

    def test_bos_istek_bos_sonuc(self):
        self.assertEqual(ml_golge.skor_modelleri([]), {})

    def test_en_erken_zincir_kayitlarini_zamana_gore_daraltir(self):
        i1 = self.islem()
        self.golge_kaydi(i1)
        self.assertEqual(ml_golge.skor_modelleri([i1.id], en_erken=timezone.now() - timedelta(hours=1)), {i1.id: "a" * 16})
        self.assertEqual(ml_golge.skor_modelleri([i1.id], en_erken=timezone.now() + timedelta(hours=1)), {})

    def test_bozuk_zincir_verisi_atlanir(self):
        i1 = self.islem()
        self.golge_kaydi(i1)
        hashlog.kayit_ekle(ml_golge.GOLGE_OLAYI, {"islem_id": i1.id})            # model alanı yok
        self.assertEqual(ml_golge.skor_modelleri([i1.id]), {i1.id: "a" * 16})

    def test_son_egitim_muhuru_en_son_kayittan_gelir(self):
        self.assertIsNone(ml_golge.son_egitim_muhuru())
        hashlog.kayit_ekle(ml_golge.EGITIM_OLAYI, {"muhur": "1" * 64, "ozellikler": [], "agac": 1, "tohum": 1})
        self.assertEqual(ml_golge.son_egitim_muhuru(), "1" * 16)
        hashlog.kayit_ekle(ml_golge.EGITIM_OLAYI, {"muhur": "2" * 64, "ozellikler": [], "agac": 1, "tohum": 1})
        self.assertEqual(ml_golge.son_egitim_muhuru(), "2" * 16)

    def test_skorla_ile_ayni_bicim(self):
        """`skorla` mührün ilk 16 hanesini döndürür; `son_egitim_muhuru` ile karşılaştırılabilmeli."""
        from .test_ml_golge import kucuk_model
        model = kucuk_model()
        hashlog.kayit_ekle(ml_golge.EGITIM_OLAYI, {"muhur": model.muhur(), "ozellikler": [], "agac": 1, "tohum": 1})
        self.assertEqual(ml_golge.son_egitim_muhuru(), model.muhur()[:16])

    def test_model_dagilimi_son_baska_ve_izsizi_ayirir(self):
        i1, i2, i3, i4 = (self.islem() for _ in range(4))
        self.golge_kaydi(i1, "b" * 16)
        self.golge_kaydi(i2, "b" * 16)
        self.golge_kaydi(i3, "a" * 16)          # i4'ün zincir kaydı yok
        self.assertEqual(ml_golge.model_dagilimi([i1.id, i2.id, i3.id, i4.id], "b" * 16),
                         {"son_model": 2, "baska_model": 1, "izsiz": 1})

    def test_model_dagilimi_bos_istekte_sifir_doner(self):
        self.assertEqual(ml_golge.model_dagilimi([], "b" * 16), {"son_model": 0, "baska_model": 0, "izsiz": 0})

    def test_model_dagilimi_hicbir_sey_yazmaz(self):
        i = self.islem()
        self.golge_kaydi(i)
        onceki = LogKaydi.objects.count()
        ml_golge.model_dagilimi([i.id], "a" * 16)
        self.assertEqual(LogKaydi.objects.count(), onceki)
