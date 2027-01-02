import re
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import models


class Rol(models.IntegerChoices):
    GOREVLI = 1, "Görevli"
    MUDUR_YRD = 2, "Müdür yardımcısı"
    MUDUR = 3, "Müdür"


def uid_duzelt(uid):
    """UID'yi her yerde ayni bicime getirir: kucuk harf, bosluksuz."""
    return (uid or "").strip().lower().replace(" ", "")


class PinliKimlik(models.Model):
    """Kart + PIN ile dogrulanan kayitlar icin ortak alanlar."""

    pin_hash = models.CharField("PIN (hash)", max_length=128)
    hatali_deneme = models.PositiveSmallIntegerField("Hatalı PIN sayısı", default=0)
    bloke = models.BooleanField("Bloke", default=False)
    imza_sayaci = models.BigIntegerField("Son kart imza sayacı", default=0,
                                         help_text="İmzalı kart (kart_imzasi.py): kabul edilen en büyük okutma sayacı.")
    imza_zamani = models.DateTimeField("Son imzalı okutma", null=True, blank=True)

    class Meta:
        abstract = True

    def pin_ayarla(self, pin):
        if not re.fullmatch(r"\d{4}", str(pin or "")):
            raise ValidationError("PIN tam olarak 4 rakam olmalı.")
        self.pin_hash = make_password(str(pin))
        self.hatali_deneme = 0

    def pin_dogru_mu(self, pin):
        return bool(self.pin_hash) and check_password(str(pin or ""), self.pin_hash)


class Musteri(models.Model):
    ad = models.CharField(max_length=80)
    telefon = models.CharField(
        max_length=20, blank=True, default="",
        help_text="Kart PIN'i yalnızca bu numaraya SMS ile gider. Yalnızca 'Müşteri telefonu' talebiyle değişir.",
    )
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Müşteri"
        verbose_name_plural = "Müşteriler"

    def __str__(self):
        return self.ad


class Hesap(models.Model):
    """Hesap bakiyesi `bakiye` alaninda onbellek olarak durur; gercek kaynak defter
    hareketleridir (HesapHareketi). Fark olursa gun_sonu_mutabakat komutu yakalar."""

    class Tur(models.TextChoices):
        MUSTERI = "MUSTERI", "Müşteri hesabı"
        KASA = "KASA", "Banka nakit kasası"
        GELIR = "GELIR", "Banka gelir hesabı (ücretler)"
        ZARAR = "ZARAR", "Banka zarar hesabı (üstlenilen risk)"

    musteri = models.ForeignKey(Musteri, on_delete=models.PROTECT, related_name="hesaplar")
    hesap_no = models.CharField("Hesap no", max_length=6, unique=True)
    tur = models.CharField(max_length=8, choices=Tur.choices, default=Tur.MUSTERI)
    acilis_bakiyesi = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    bakiye = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    gunluk_limit = models.DecimalField(
        "Günlük çekme/havale limiti", max_digits=14, decimal_places=2, default=Decimal("1000000.00")
    )

    class Meta:
        verbose_name = "Hesap"
        verbose_name_plural = "Hesaplar"
        constraints = [
            models.CheckConstraint(condition=models.Q(bakiye__gte=0), name="bakiye_negatif_olamaz"),
        ]

    def __str__(self):
        return f"{self.hesap_no} ({self.musteri})"


class Kart(PinliKimlik):
    class Durum(models.TextChoices):
        AKTIF = "AKTIF", "Aktif"
        GECICI_BLOKE = "GECICI_BLOKE", "Geçici blokaj (müşteri talebi)"
        KAYIP = "KAYIP", "Kayıp bildirildi"
        CALINTI = "CALINTI", "Çalıntı bildirildi"
        YENILENDI = "YENILENDI", "Yenilendi (yerine yeni kart verildi)"

    uid = models.CharField("Kart UID", max_length=20, unique=True)
    hesap = models.ForeignKey(Hesap, on_delete=models.PROTECT, related_name="kartlar")
    durum = models.CharField("Yaşam döngüsü durumu", max_length=12, choices=Durum.choices, default=Durum.AKTIF,
                             help_text="Yalnızca kart_yasam servisi değiştirir. Kayıp/çalıntı/yenilenmiş kartın blokesi kaldırılamaz.")
    durum_zamani = models.DateTimeField("Durum zamanı", null=True, blank=True)
    son_kullanma = models.DateField("Son kullanma tarihi", null=True, blank=True,
                                    help_text="Boşsa süresiz. Bu günden sonra kart terminalde ve stand-in belgesinde kabul edilmez.")
    yenileyen_kart = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="yenilediklerim",
                                       verbose_name="Yerine verilen kart")
    mac = models.CharField(
        "Bütünlük mührü", max_length=64, blank=True, default="",
        help_text="HMAC(anahtar, uid + hesap no + PIN hash özeti). Yalnızca onaylı işlemler üretir; anahtar veritabanında değildir.",
    )

    class Meta:
        verbose_name = "Müşteri kartı"
        verbose_name_plural = "Müşteri kartları"

    def save(self, *args, **kwargs):
        self.uid = uid_duzelt(self.uid)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.uid} → {self.hesap.hesap_no}"


class Personel(PinliKimlik):
    ad = models.CharField(max_length=80)
    kart_uid = models.CharField("Kart UID", max_length=20, unique=True)
    rol = models.PositiveSmallIntegerField(choices=Rol.choices, default=Rol.GOREVLI)
    aktif = models.BooleanField(default=True)
    eposta = models.EmailField(blank=True)
    telefon = models.CharField(max_length=20, blank=True)

    class Meta:
        verbose_name = "Personel (yetkili)"
        verbose_name_plural = "Personel (yetkililer)"

    def save(self, *args, **kwargs):
        self.kart_uid = uid_duzelt(self.kart_uid)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ad} ({self.get_rol_display()})"


class Politika(models.Model):
    """Tutar araligina gore kac onay ve en az hangi rol gerektigini soyler.

    Aralik: alt_limit < tutar <= ust_limit  (ust_limit bos ise sinirsiz).
    gereken_onay = 0 ise islem onaysiz gecer.
    en_az_rol: onaylayanlardan EN AZ BIRI bu role (veya ustune) sahip olmali.
    """

    alt_limit = models.DecimalField(max_digits=14, decimal_places=2)
    ust_limit = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    gereken_onay = models.PositiveSmallIntegerField(default=0)
    en_az_rol = models.PositiveSmallIntegerField(choices=Rol.choices, default=Rol.GOREVLI)
    aciklama = models.CharField(max_length=120, blank=True)

    class Meta:
        verbose_name = "Onay politikası"
        verbose_name_plural = "Onay politikaları"
        ordering = ["alt_limit"]

    def __str__(self):
        ust = "∞" if self.ust_limit is None else self.ust_limit
        return f"{self.alt_limit} – {ust}: {self.gereken_onay} onay (≥ {self.get_en_az_rol_display()})"


class Islem(models.Model):
    class Tur(models.TextChoices):
        CEKME = "CEKME", "Para çekme"
        YATIRMA = "YATIRMA", "Para yatırma"
        HAVALE = "HAVALE", "Havale"
        KASA_ACMA = "KASA_ACMA", "Kasa dairesi açma"
        TERS_KAYIT = "TERS_KAYIT", "Ters kayıt"
        UCRET = "UCRET", "İşlem ücreti"
        UCRET_IADE = "UCRET_IADE", "Ücret iadesi"
        ZARAR = "ZARAR", "Zarar kaydı (para verildi, borçlandırılamadı)"

    class Teslim(models.TextChoices):
        """Nakit çekmede paranın müşteriye fiilen teslimi (dağıtıcı/sensör olayı)."""
        BEKLIYOR = "BEKLIYOR", "Teslim bekleniyor"
        ALINDI = "ALINDI", "Para alındı"
        GERI_ALINDI = "GERI_ALINDI", "Geri alındı (ters kayıt)"
        KISMI = "KISMI", "Eksik verildi (fark iade edildi)"
        BELIRSIZ = "BELIRSIZ", "Teslim belirsiz (operatör sayımı bekliyor)"

    class Durum(models.TextChoices):
        HAZIR = "HAZIR", "Hazır"
        ONAY_BEKLIYOR = "ONAY_BEKLIYOR", "Onay bekliyor"
        UYGULANDI = "UYGULANDI", "Uygulandı"
        REDDEDILDI = "REDDEDILDI", "Reddedildi"
        SURESI_DOLDU = "SURESI_DOLDU", "Süresi doldu"
        BASARISIZ = "BASARISIZ", "Başarısız"

    hesap = models.ForeignKey(Hesap, on_delete=models.PROTECT, related_name="islemler")
    hedef_hesap = models.ForeignKey(
        Hesap, on_delete=models.PROTECT, null=True, blank=True, related_name="gelen_islemler"
    )
    tur = models.CharField(max_length=10, choices=Tur.choices)
    tutar = models.DecimalField(max_digits=14, decimal_places=2)
    durum = models.CharField(max_length=15, choices=Durum.choices, default=Durum.HAZIR)
    baslatan_uid = models.CharField(max_length=20)
    anahtar = models.CharField(
        "Idempotency anahtarı", max_length=40, null=True, blank=True
    )
    terminal = models.CharField("İşlemin başladığı terminal", max_length=20, blank=True, default="")
    teslim = models.CharField(max_length=12, choices=Teslim.choices, blank=True, default="")
    ters_islem = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="tersi",
        verbose_name="Ters kaydedilen işlem",
    )
    ters_neden = models.CharField(max_length=20, blank=True, default="")
    kaynak_islem = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="turevleri",
        verbose_name="Türetildiği işlem",
        help_text="Ücret: ücretin alındığı işlem; ücret iadesi: iade edilen ücret; zarar kaydı: borçlandırılamayan işlem")
    risk_skoru = models.PositiveSmallIntegerField("Risk skoru", default=0, help_text="Satır içi risk motoru (risk.py)")
    risk_notu = models.CharField("Risk gerekçesi", max_length=200, blank=True, default="")
    ml_puan = models.PositiveSmallIntegerField(
        "ML risk puanı (gölge)", null=True, blank=True,
        help_text="0-100; ml_golge.py. Karara girmez, yalnızca kural skoruyla karşılaştırmak için saklanır (boşsa hesaplanmadı)")
    ml_gerekce = models.CharField("ML gerekçesi", max_length=200, blank=True, default="")
    dagitim_plani = models.CharField(
        "Dağıtım planı", max_length=80, blank=True, default="",
        help_text="Nakit çekmede planlanan banknotlar, örn. 200x8+100x2",
    )
    verilen_plani = models.CharField("Fiilen verilen banknotlar", max_length=80, blank=True, default="")
    iade_tutari = models.DecimalField(
        "Ters kayıtla iade edilen", max_digits=14, decimal_places=2, default=Decimal("0.00"),
        help_text="Eksik vermede yalnızca fark; tam iadede 0 (işlem tutarı ters kaydın kendisindedir).",
    )
    olusturma = models.DateTimeField(auto_now_add=True)
    tamamlanma = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "İşlem"
        verbose_name_plural = "İşlemler"
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hesap", "anahtar"],
                condition=models.Q(anahtar__isnull=False),
                name="islem_anahtari_tekil",
            ),
            models.UniqueConstraint(
                fields=["ters_islem"],
                condition=models.Q(ters_islem__isnull=False),
                name="tek_ters_kayit",
            ),
            models.UniqueConstraint(
                fields=["kaynak_islem", "tur"],
                condition=models.Q(kaynak_islem__isnull=False),
                name="tek_turev_islem",
            ),
        ]

    def __str__(self):
        return f"#{self.id} {self.tur} {self.tutar} [{self.durum}]"


class HesapHareketi(models.Model):
    """Çift taraflı defter satırı. Her işlemde borç toplamı = alacak toplamı.

    Müşteri hesabı (yükümlülük): alacak bakiyeyi artırır, borç azaltır.
    Kasa hesabı (varlık)       : borç bakiyeyi artırır, alacak azaltır.
    Eklenir, değiştirilmez, silinmez.
    """

    class Yon(models.TextChoices):
        BORC = "BORC", "Borç"
        ALACAK = "ALACAK", "Alacak"

    islem = models.ForeignKey(Islem, on_delete=models.PROTECT, related_name="hareketler")
    hesap = models.ForeignKey(Hesap, on_delete=models.PROTECT, related_name="hareketler")
    yon = models.CharField(max_length=6, choices=Yon.choices)
    tutar = models.DecimalField(max_digits=14, decimal_places=2)
    bakiye_sonrasi = models.DecimalField(max_digits=14, decimal_places=2)
    zaman = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Defter hareketi"
        verbose_name_plural = "Defter hareketleri"
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(tutar__gt=0), name="hareket_tutari_pozitif"),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValidationError("Defter hareketleri değiştirilemez.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Defter hareketleri silinemez.")

    def __str__(self):
        return f"işlem #{self.islem_id} {self.hesap.hesap_no} {self.yon} {self.tutar}"


class Provizyon(models.Model):
    """Ön provizyon (hold): paranın bakiyeden düşmeden HARCANAMAZ ayrılması. Defterde satır üretmez; bakiye aynı kalır,
    KULLANILABİLİR bakiye (bakiye - aktif provizyonlar) düşer. Kapanınca ya serbest kalır ya da tahsil edilir."""

    class Tur(models.TextChoices):
        ONAY_BEKLEYEN = "ONAY_BEKLEYEN", "Onay bekleyen işlem"
        MANUEL = "MANUEL", "Elle açılan provizyon"
        STANDIN = "STANDIN", "Çevrimdışı (stand-in) limit ayırma"

    class Durum(models.TextChoices):
        AKTIF = "AKTIF", "Aktif"
        SERBEST = "SERBEST", "Serbest bırakıldı"
        TAHSIL = "TAHSIL", "Tahsil edildi"
        SURESI_DOLDU = "SURESI_DOLDU", "Süresi doldu"

    hesap = models.ForeignKey(Hesap, on_delete=models.PROTECT, related_name="provizyonlar")
    tutar = models.DecimalField(max_digits=14, decimal_places=2)
    tur = models.CharField(max_length=14, choices=Tur.choices)
    durum = models.CharField(max_length=14, choices=Durum.choices, default=Durum.AKTIF)
    islem = models.ForeignKey(Islem, on_delete=models.PROTECT, null=True, blank=True, related_name="provizyonlar",
                              help_text="Onay bekleyen işlemde o işlem; elle açılanda boş")
    tahsil_islem = models.ForeignKey(Islem, on_delete=models.PROTECT, null=True, blank=True, related_name="tahsil_edilen",
                                     help_text="Elle açılan provizyon tahsil edilince yazılan havale")
    aciklama = models.CharField(max_length=80, blank=True, default="")
    yapan = models.CharField(max_length=40, blank=True, default="")
    son_tarih = models.DateTimeField(null=True, blank=True)
    olusturma = models.DateTimeField(auto_now_add=True)
    kapanma = models.DateTimeField(null=True, blank=True)
    tahsil_tutari = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        verbose_name = "Provizyon"
        verbose_name_plural = "Provizyonlar"
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(tutar__gt=0), name="provizyon_tutar_pozitif"),
            models.UniqueConstraint(
                fields=["islem"], condition=models.Q(tur="ONAY_BEKLEYEN"), name="tek_onay_provizyonu"),
        ]

    def __str__(self):
        return f"Provizyon #{self.id} {self.hesap_id} {self.tutar} [{self.durum}]"


class StandInBelgesi(models.Model):
    """Terminale çevrimiçiyken verilen, kısa ömürlü çevrimdışı (stand-in) yetki. Limitler ve süre burada durur; terminal
    (köprü) belgenin kendi kopyasına güvenir ama çevrimdışı yapılan her işlem yüklenirken SUNUCUDAKİ bu kayda karşı
    yeniden doğrulanır."""

    class Durum(models.TextChoices):
        AKTIF = "AKTIF", "Aktif"
        YERINE_GECTI = "YERINE_GECTI", "Yenisi verildi"
        IPTAL = "IPTAL", "İptal edildi"

    belge_id = models.CharField(max_length=32, unique=True)
    terminal = models.ForeignKey("Terminal", on_delete=models.PROTECT, related_name="standin_belgeleri")
    baslangic = models.DateTimeField()
    bitis = models.DateTimeField()
    islem_limiti = models.DecimalField(max_digits=10, decimal_places=2)
    kart_limiti = models.DecimalField(max_digits=10, decimal_places=2)
    terminal_limiti = models.DecimalField(max_digits=12, decimal_places=2)
    durum = models.CharField(max_length=14, choices=Durum.choices, default=Durum.AKTIF)
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Stand-in belgesi"
        verbose_name_plural = "Stand-in belgeleri"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.terminal.kod} {self.belge_id[:8]} [{self.durum}]"


class StandInKart(models.Model):
    """Belgeye alınan kart: kart başına çevrimdışı limit ve bu limiti hesapta tutan provizyon."""

    belge = models.ForeignKey(StandInBelgesi, on_delete=models.PROTECT, related_name="kartlar")
    kart = models.ForeignKey(Kart, on_delete=models.PROTECT, related_name="standin_kayitlari")
    limit = models.DecimalField(max_digits=10, decimal_places=2)
    kullanilan = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    provizyon = models.ForeignKey(Provizyon, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Stand-in kartı"
        verbose_name_plural = "Stand-in kartları"
        constraints = [models.UniqueConstraint(fields=["belge", "kart"], name="standin_belge_kart_tekil")]


class StandInIslemi(models.Model):
    """Terminalin çevrimdışıyken yaptığı ve sunucuya yüklenen bir nakit çekme. `kayit_id` köprü günlüğünün benzersiz kimliğidir
    (aynı satır iki kez yüklense de bir kez işlenir)."""

    class Durum(models.TextChoices):
        UYGULANDI = "UYGULANDI", "Deftere işlendi"
        RISK_USTLENILDI = "RISK_USTLENILDI", "Risk üstlenildi (para verildi, borçlandırılamadı)"
        REDDEDILDI = "REDDEDILDI", "Reddedildi (imza/belge geçersiz)"

    kayit_id = models.CharField(max_length=32, unique=True)
    belge = models.ForeignKey(StandInBelgesi, on_delete=models.PROTECT, null=True, blank=True, related_name="islemler")
    kart_uid = models.CharField(max_length=20, blank=True, default="")
    hesap = models.ForeignKey(Hesap, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    tutar = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    terminal_zamani = models.DateTimeField()
    durum = models.CharField(max_length=16, choices=Durum.choices)
    neden = models.CharField(max_length=120, blank=True, default="")
    uyarilar = models.CharField(max_length=120, blank=True, default="")
    islem = models.ForeignKey(Islem, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Stand-in işlemi"
        verbose_name_plural = "Stand-in işlemleri"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.kayit_id[:8]} {self.kart_uid} {self.tutar} [{self.durum}]"


class OnayTalebi(models.Model):
    class Durum(models.TextChoices):
        BEKLIYOR = "BEKLIYOR", "Bekliyor"
        ONAYLANDI = "ONAYLANDI", "Onaylandı"
        UYGULANDI = "UYGULANDI", "Uygulandı"
        REDDEDILDI = "REDDEDILDI", "Reddedildi"
        SURESI_DOLDU = "SURESI_DOLDU", "Süresi doldu"
        BASARISIZ = "BASARISIZ", "Başarısız"

    islem = models.OneToOneField(Islem, on_delete=models.PROTECT, related_name="talep")
    gereken_onay = models.PositiveSmallIntegerField()
    en_az_rol = models.PositiveSmallIntegerField(choices=Rol.choices)
    son_tarih = models.DateTimeField()
    durum = models.CharField(max_length=15, choices=Durum.choices, default=Durum.BEKLIYOR)
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Onay talebi"
        verbose_name_plural = "Onay talepleri"
        ordering = ["-id"]

    def __str__(self):
        return f"Talep #{self.id} → işlem #{self.islem_id} [{self.durum}]"


class Onay(models.Model):
    class Karar(models.TextChoices):
        ONAY = "ONAY", "Onay"
        RED = "RED", "Red"

    talep = models.ForeignKey(OnayTalebi, on_delete=models.PROTECT, related_name="onaylar")
    personel = models.ForeignKey(Personel, on_delete=models.PROTECT, related_name="onaylari")
    karar = models.CharField(max_length=5, choices=Karar.choices)
    zaman = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Onay oyu"
        verbose_name_plural = "Onay oyları"
        constraints = [
            models.UniqueConstraint(fields=["talep", "personel"], name="her_yetkili_bir_oy"),
        ]

    def __str__(self):
        return f"{self.personel.ad}: {self.karar} (talep #{self.talep_id})"


class LogKaydi(models.Model):
    """Hash zincirli denetim kaydi. Eklenir, degistirilmez, silinmez."""

    sira = models.PositiveBigIntegerField(unique=True)
    zaman = models.DateTimeField()
    olay_turu = models.CharField(max_length=40)
    veri = models.TextField()
    onceki_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)

    class Meta:
        verbose_name = "Denetim kaydı"
        verbose_name_plural = "Denetim kayıtları"
        ordering = ["sira"]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValidationError("Denetim kayıtları değiştirilemez.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Denetim kayıtları silinemez.")

    def __str__(self):
        return f"#{self.sira} {self.olay_turu}"


class Terminal(models.Model):
    """Kayıtlı terminal (ATM). Köprü her istekte X-Terminal-Id başlığıyla kim olduğunu söyler."""

    kod = models.CharField(max_length=20, unique=True)
    ad = models.CharField(max_length=60)
    enlem = models.FloatField(null=True, blank=True)
    boylam = models.FloatField(null=True, blank=True)
    aktif = models.BooleanField(default=True)
    son_gorulme = models.DateTimeField(
        "Son heartbeat", null=True, blank=True,
        help_text="Köprüden gelen son heartbeat ya da API isteği. Boşsa terminal henüz hiç bağlanmamıştır.",
    )
    nakit_dagitimi = models.BooleanField(
        "Para dağıtıcı açık", default=True,
        help_text="Sıkışma/eksik verme sonrası otomatik kapanır; teknik servisten sonra 'dagitici_ac' komutuyla açılır.",
    )

    class Meta:
        verbose_name = "Terminal"
        verbose_name_plural = "Terminaller"
        ordering = ["kod"]

    def __str__(self):
        return f"{self.kod} ({self.ad})"


class ArizaVakasi(models.Model):
    """Terminal izlemesinin otomatik açtığı vaka (şimdilik yalnızca bağlantı kesintisi). Terminal geri gelince çözülür."""

    class Tur(models.TextChoices):
        BAGLANTI = "BAGLANTI", "Bağlantı kesintisi"

    class Durum(models.TextChoices):
        ACIK = "ACIK", "Açık"
        COZULDU = "COZULDU", "Çözüldü"

    terminal = models.ForeignKey(Terminal, on_delete=models.PROTECT, related_name="ariza_vakalari")
    tur = models.CharField(max_length=12, choices=Tur.choices, default=Tur.BAGLANTI)
    durum = models.CharField(max_length=8, choices=Durum.choices, default=Durum.ACIK)
    acilis = models.DateTimeField(auto_now_add=True)
    son_gorulme = models.DateTimeField(null=True, blank=True, help_text="Kesintiden önceki son heartbeat")
    atanan = models.ForeignKey("Personel", null=True, blank=True, on_delete=models.SET_NULL, related_name="ariza_vakalari")
    kapanis = models.DateTimeField(null=True, blank=True)
    sure_sn = models.PositiveIntegerField(null=True, blank=True, help_text="Kesinti süresi (son heartbeat'ten geri dönüşe)")
    aciklama = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "Arıza vakası"
        verbose_name_plural = "Arıza vakaları"
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(fields=["terminal", "tur"], condition=models.Q(durum="ACIK"),
                                    name="terminal_tur_tek_acik_vaka"),
        ]

    def __str__(self):
        return f"Vaka #{self.id} {self.terminal.kod} [{self.durum}]"


class Kaset(models.Model):
    """Terminaldeki banknot kaseti (banknot cinsi başına bir satır).

    adet        : kasette duran banknot (rezerve edilenler DAHİL)
    rezerve     : planlanmış ama teslim sonucu henüz gelmemiş banknot (kullanılabilir = adet - rezerve)
    iade_kutusu : geri çekilen ya da sıkışan banknot (kasete geri konmaz; teknik servis sayar)
    Stok yalnızca servis katmanı ve yönetim komutlarıyla (kaset_doldur) değişir, admin'den değil.
    """

    terminal = models.ForeignKey(Terminal, on_delete=models.PROTECT, related_name="kasetler")
    nominal = models.PositiveSmallIntegerField("Banknot değeri (TL)")
    adet = models.PositiveIntegerField("Kasetteki banknot", default=0)
    rezerve = models.PositiveIntegerField("Rezerve", default=0)
    iade_kutusu = models.PositiveIntegerField("Geri çekilen / sıkışan", default=0)

    class Meta:
        verbose_name = "Kaset"
        verbose_name_plural = "Kasetler"
        ordering = ["terminal_id", "-nominal"]
        constraints = [
            models.UniqueConstraint(fields=["terminal", "nominal"], name="kaset_terminal_nominal_tekil"),
            models.CheckConstraint(condition=models.Q(adet__gte=models.F("rezerve")), name="kaset_rezerve_stogu_asamaz"),
        ]

    def kullanilabilir(self):
        return self.adet - self.rezerve

    def __str__(self):
        return f"{self.terminal.kod} · {self.nominal} TL × {self.adet}"


class TerminalGunlukKaydi(models.Model):
    """Terminalin çevrimdışıyken biriktirip sonradan yüklediği günlük satırı (store-and-forward).

    `terminal_zamani` terminalin KENDİ beyanıdır, sunucu zamanı değildir; güvenilir
    sayılmaz. Para işlemi yetkilendirmek için asla kullanılmaz, yalnızca denetim içindir.
    """

    kayit_id = models.CharField(max_length=32, unique=True)
    terminal = models.CharField(max_length=20)
    terminal_zamani = models.DateTimeField()
    olay = models.CharField(max_length=40)
    veri = models.TextField(blank=True)
    guvenilir_zaman = models.BooleanField(default=True)
    yuklenme = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Terminal günlüğü"
        verbose_name_plural = "Terminal günlükleri"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.terminal} {self.olay} {self.terminal_zamani:%d.%m %H:%M:%S}"


class Bildirim(models.Model):
    """Yetkililere gönderilen (ya da simüle edilen) e-posta/SMS kaydı."""

    class Kanal(models.TextChoices):
        EPOSTA = "EPOSTA", "E-posta"
        SMS = "SMS", "SMS (simülasyon)"

    class Durum(models.TextChoices):
        GONDERILDI = "GONDERILDI", "Gönderildi"
        SIMULASYON = "SIMULASYON", "Simüle edildi"
        BASARISIZ = "BASARISIZ", "Başarısız"

    kanal = models.CharField(max_length=8, choices=Kanal.choices)
    durum = models.CharField(max_length=12, choices=Durum.choices)
    alici = models.CharField(max_length=80)
    adres = models.CharField(max_length=120)
    konu = models.CharField(max_length=120)
    metin = models.TextField()
    olay = models.CharField(max_length=40)
    talep_id = models.PositiveIntegerField(null=True, blank=True)
    hata = models.CharField(max_length=200, blank=True)
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Bildirim"
        verbose_name_plural = "Bildirimler"
        ordering = ["-id"]

    def __str__(self):
        return f"{self.kanal} → {self.alici}: {self.konu}"


class PolitikaDegisikligi(models.Model):
    """Onay politikasında değişiklik talebi (maker-checker / dört göz).

    Politika tablosu doğrudan düzenlenemez. Bir kullanıcı talep açar (maker), en az
    `gereken_onay` başka kullanıcı onaylar (checker); son onayda değişiklik uygulanır.
    """

    class Islem(models.TextChoices):
        EKLE = "EKLE", "Aralık ekle"
        GUNCELLE = "GUNCELLE", "Aralığı güncelle"
        SIL = "SIL", "Aralığı sil"

    class Durum(models.TextChoices):
        BEKLIYOR = "BEKLIYOR", "Bekliyor"
        UYGULANDI = "UYGULANDI", "Uygulandı"
        REDDEDILDI = "REDDEDILDI", "Reddedildi"
        IPTAL = "IPTAL", "İptal edildi"
        SURESI_DOLDU = "SURESI_DOLDU", "Süresi doldu"
        BASARISIZ = "BASARISIZ", "Uygulanamadı"

    islem = models.CharField("Değişiklik türü", max_length=8, choices=Islem.choices)
    hedef_id = models.PositiveIntegerField("Hedef politika no", null=True, blank=True)
    yeni_alt_limit = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    yeni_gereken_onay = models.PositiveSmallIntegerField(null=True, blank=True)
    yeni_en_az_rol = models.PositiveSmallIntegerField(choices=Rol.choices, null=True, blank=True)
    yeni_aciklama = models.CharField(max_length=120, blank=True)
    gerekce = models.TextField("Gerekçe")
    talep_eden = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="politika_taleplerim"
    )
    gereken_onay = models.PositiveSmallIntegerField()
    durum = models.CharField(max_length=12, choices=Durum.choices, default=Durum.BEKLIYOR)
    son_tarih = models.DateTimeField()
    olusturma = models.DateTimeField(auto_now_add=True)
    kapanma = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Politika değişikliği talebi"
        verbose_name_plural = "Politika değişikliği talepleri"
        ordering = ["-id"]
        permissions = [
            ("politika_talep_et", "Politika değişikliği talep edebilir (maker)"),
            ("politika_onayla", "Politika değişikliği talebini onaylayabilir (checker)"),
        ]

    def __str__(self):
        return f"Politika talebi #{self.id} ({self.get_islem_display()}) [{self.durum}]"


class PolitikaDegisiklikOyu(models.Model):
    class Karar(models.TextChoices):
        ONAY = "ONAY", "Onay"
        RED = "RED", "Red"

    talep = models.ForeignKey(PolitikaDegisikligi, on_delete=models.PROTECT, related_name="oylar")
    kullanici = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="politika_oylarim")
    karar = models.CharField(max_length=5, choices=Karar.choices)
    zaman = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Politika oyu"
        verbose_name_plural = "Politika oyları"
        constraints = [
            models.UniqueConstraint(fields=["talep", "kullanici"], name="politika_her_kullanici_bir_oy"),
        ]

    def __str__(self):
        return f"{self.kullanici} → {self.karar} (talep #{self.talep_id})"


class YonetimTalebi(models.Model):
    """Hassas yönetim işlemi için talep (maker-checker / dört göz).

    Yetkili ekleme, rol/aktiflik değişikliği, PIN sıfırlama, bloke kaldırma, günlük limit ve terminal
    durumu doğrudan admin'den değiştirilemez; bir kullanıcı talep açar, işlemin ağırlığına göre 1-3
    BAŞKA kullanıcı onaylar, son onayda uygulanır. `veri` normalleştirilmiş JSON'dur ve SIR İÇERMEZ.
    """

    class Tur(models.TextChoices):
        PERSONEL_EKLE = "PERSONEL_EKLE", "Yetkili ekle"
        PERSONEL_ROL = "PERSONEL_ROL", "Yetkili rolünü değiştir"
        PERSONEL_DURUM = "PERSONEL_DURUM", "Yetkiliyi aktif/pasif yap"
        PERSONEL_PIN_SIFIRLA = "PERSONEL_PIN_SIFIRLA", "Yetkili PIN'ini sıfırla"
        BLOKE_KALDIR = "BLOKE_KALDIR", "Bloke kaldır"
        GUNLUK_LIMIT = "GUNLUK_LIMIT", "Günlük limiti değiştir"
        TERMINAL_DURUM = "TERMINAL_DURUM", "Terminali aç/kapat"
        KART_TANIMLA = "KART_TANIMLA", "Müşteriye kart tanımla"
        KART_PIN_SIFIRLA = "KART_PIN_SIFIRLA", "Müşteri kartının PIN'ini sıfırla"
        MUSTERI_TELEFON = "MUSTERI_TELEFON", "Müşteri telefonunu değiştir"
        NAKIT_COZ = "NAKIT_COZ", "Belirsiz nakit teslimini sonuçlandır"
        ELLE_TERS_KAYIT = "ELLE_TERS_KAYIT", "Havale/yatırmayı elle ters kaydet"
        KART_YENILE = "KART_YENILE", "Müşteri kartını yenile (eskisi iptal)"

    class Durum(models.TextChoices):
        BEKLIYOR = "BEKLIYOR", "Bekliyor"
        UYGULANDI = "UYGULANDI", "Uygulandı"
        REDDEDILDI = "REDDEDILDI", "Reddedildi"
        IPTAL = "IPTAL", "İptal edildi"
        SURESI_DOLDU = "SURESI_DOLDU", "Süresi doldu"
        BASARISIZ = "BASARISIZ", "Uygulanamadı"

    tur = models.CharField(max_length=20, choices=Tur.choices)
    veri = models.TextField()
    ozet = models.CharField(max_length=200)
    hedef = models.CharField(max_length=60, help_text="Aynı hedef için tek bekleyen talep olabilsin diye")
    gerekce = models.TextField("Gerekçe")
    talep_eden = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="yonetim_taleplerim"
    )
    gereken_onay = models.PositiveSmallIntegerField()
    durum = models.CharField(max_length=12, choices=Durum.choices, default=Durum.BEKLIYOR)
    son_tarih = models.DateTimeField()
    olusturma = models.DateTimeField(auto_now_add=True)
    kapanma = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Yönetim talebi"
        verbose_name_plural = "Yönetim talepleri"
        ordering = ["-id"]
        permissions = [
            ("yonetim_talep_et", "Hassas yönetim işlemi talep edebilir (maker)"),
            ("yonetim_onayla", "Hassas yönetim işlemini onaylayabilir (checker)"),
        ]

    def __str__(self):
        return f"Yönetim talebi #{self.id} ({self.get_tur_display()}) [{self.durum}]"


class YonetimOyu(models.Model):
    class Karar(models.TextChoices):
        ONAY = "ONAY", "Onay"
        RED = "RED", "Red"

    talep = models.ForeignKey(YonetimTalebi, on_delete=models.PROTECT, related_name="oylar")
    kullanici = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="yonetim_oylarim")
    karar = models.CharField(max_length=5, choices=Karar.choices)
    zaman = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Yönetim oyu"
        verbose_name_plural = "Yönetim oyları"
        constraints = [
            models.UniqueConstraint(fields=["talep", "kullanici"], name="yonetim_her_kullanici_bir_oy"),
        ]

    def __str__(self):
        return f"{self.kullanici} → {self.karar} (talep #{self.talep_id})"


class SimulatorKartCipi(models.Model):
    """YALNIZCA SİMÜLATÖR: kartın çipinin kendi okutma sayacı (gerçek kartta çipin içindedir, sunucuda değil).

    Sunucunun doğrulama durumu `Kart.imza_sayaci`dır; bu tablo kartı taklit eden tarafın durumudur. Üretimde yoktur.
    """

    uid = models.CharField(max_length=20, unique=True)
    sayac = models.BigIntegerField(default=0)

    class Meta:
        verbose_name = "Simülatör kart çipi"
        verbose_name_plural = "Simülatör kart çipleri"


class SimulasyonKosusu(models.Model):
    """Banka operasyon simülasyonunun bir koşusu (kontrol düzlemi kaydı; ana veritabanında).

    Yük, ayrı bir sandbox veritabanında çalışır (operasyon/sandbox.py); buraya yalnızca parametreler, canlı durum ve
    nihai özet yazılır. Gerçek müşteri, kasa, hash zinciri ve bildirimlere dokunulmaz.
    """

    class Durum(models.TextChoices):
        BEKLIYOR = "BEKLIYOR", "Kuyrukta"
        CALISIYOR = "CALISIYOR", "Çalışıyor"
        TAMAMLANDI = "TAMAMLANDI", "Tamamlandı"
        HATA = "HATA", "Hata"
        IPTAL = "IPTAL", "İptal edildi"

    olusturan = models.CharField(max_length=150)
    parametreler = models.JSONField(default=dict)
    durum = models.CharField(max_length=12, choices=Durum.choices, default=Durum.BEKLIYOR)
    olusturma = models.DateTimeField(auto_now_add=True)
    baslangic = models.DateTimeField(null=True, blank=True)
    bitis = models.DateTimeField(null=True, blank=True)
    asama = models.CharField(max_length=20, blank=True, default="")
    son_durum = models.JSONField("Son canlı ölçüm", default=dict, blank=True)
    ozet = models.JSONField("Nihai rapor", default=dict, blank=True)
    hata = models.TextField(blank=True, default="")
    iptal_istendi = models.BooleanField(default=False)
    gorev_id = models.BigIntegerField("Procrastinate iş no", null=True, blank=True)

    class Meta:
        verbose_name = "Simülasyon koşusu"
        verbose_name_plural = "Simülasyon koşuları"
        ordering = ["-id"]

    def __str__(self):
        return f"Koşu #{self.id} [{self.durum}]"


class Itiraz(models.Model):
    """Müşterinin bir işleme itirazı (dispute): açılır, incelenir, sonuçlanır. Defter satırı üretmez; kabulde para, mevcut
    dört göz akışıyla (ELLE_TERS_KAYIT / NAKIT_COZ talebi) geri yazılır ve vaka ancak o talep uygulanınca KABUL olur."""

    class Neden(models.TextChoices):
        YETKISIZ = "YETKISIZ", "Yetkisiz / tanımadığım işlem"
        HATALI_TUTAR = "HATALI_TUTAR", "Tutar hatalı"
        CIFT_ISLEM = "CIFT_ISLEM", "İşlem iki kez yapılmış"
        PARA_VERILMEDI = "PARA_VERILMEDI", "ATM parayı vermedi"
        DIGER = "DIGER", "Diğer"

    class Durum(models.TextChoices):
        ACIK = "ACIK", "Açık (inceleme bekliyor)"
        INCELEMEDE = "INCELEMEDE", "İncelemede"
        TERS_BEKLIYOR = "TERS_BEKLIYOR", "Kabul edildi, ters kayıt onayı bekliyor"
        KABUL = "KABUL", "Kabul edildi (iade yapıldı)"
        RED = "RED", "Reddedildi"
        IPTAL = "IPTAL", "Müşteri vazgeçti"

    ACIK_DURUMLAR = ("ACIK", "INCELEMEDE", "TERS_BEKLIYOR")

    islem = models.ForeignKey(Islem, on_delete=models.PROTECT, related_name="itirazlar")
    hesap = models.ForeignKey(Hesap, on_delete=models.PROTECT, related_name="itirazlar")
    neden = models.CharField(max_length=16, choices=Neden.choices)
    aciklama = models.TextField("Müşterinin anlatımı")
    acan = models.CharField("Vakayı açan", max_length=60)
    durum = models.CharField(max_length=14, choices=Durum.choices, default=Durum.ACIK)
    olusturma = models.DateTimeField(auto_now_add=True)
    son_tarih = models.DateTimeField("Sonuçlandırma hedefi")
    analist = models.CharField(max_length=60, blank=True, default="")
    inceleme_zamani = models.DateTimeField(null=True, blank=True)
    inceleme_notu = models.TextField(blank=True, default="")
    karar_veren = models.CharField(max_length=60, blank=True, default="")
    karar_gerekcesi = models.TextField(blank=True, default="")
    kapanma = models.DateTimeField(null=True, blank=True)
    talep = models.ForeignKey(YonetimTalebi, on_delete=models.PROTECT, null=True, blank=True, related_name="itirazlar")
    ters_islem = models.ForeignKey(Islem, on_delete=models.PROTECT, null=True, blank=True, related_name="itiraz_iadeleri")

    class Meta:
        verbose_name = "İtiraz vakası"
        verbose_name_plural = "İtiraz vakaları"
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(fields=["islem"], condition=models.Q(durum__in=["ACIK", "INCELEMEDE", "TERS_BEKLIYOR"]),
                                    name="islem_basina_tek_acik_itiraz"),
        ]

    @property
    def no(self):
        return f"IT-{self.id:06d}"

    def __str__(self):
        return f"{self.no} [{self.durum}] işlem #{self.islem_id}"
