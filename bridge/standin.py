"""Köprü tarafında çevrimdışı (stand-in) işlem: sunucu kapalıyken, sunucunun önceden verdiği belge içinde nakit çekme.

Bu modül ağ/seri hat bilmez; yalnızca belge, limit ve sayaç kurallarını uygular (serial_bridge.Kopru kullanır).

  * Belge: sunucu çevrimiçiyken `/api/standin/belge/` ile verir (süre, işlem/kart/terminal limitleri, uygun kartlar).
  * Kart imzası çevrimdışı doğrulanır: belgede kart ANAHTARI yoktur; her kart için bir sonraki birkaç sayacın doğrulayıcısı
    (SHA-256) vardır. Aynı okutma KART ve PIN adımlarında yeniden sunulabilir (90 sn); sayaç tek kullanımlıktır.
  * PIN çevrimdışıyken DOĞRULANAMAZ (doğrulayıcı yalnızca sunucuda); girilir ama denetlenmez. Bu yüzden yalnızca imzalı kart ve
    düşük limit geçerlidir. Gerçek çözüm EMV çevrimdışı PIN'dir.
  * Yalnızca nakit çekme, tutar belge katının (10 TL) katı ve limitler içinde. Bakiye çevrimdışı bilinmez.
  * Negatif liste: sunucu bloke/iptal (kayıp, çalıntı, yenilenmiş)/süresi dolmuş kartları bildirir (belgeyle ve çevrimiçiyken sık sık);
    listedeki kart belgede olsa bile çevrimdışı REDDEDİLİR. Liste dosyada kalır: sunucu kesilince son bilinen liste geçerlidir.
  * Her çevrimdışı çekme günlüğe ("standin_islem", sonra "standin_teslim") yazılır ve sunucu dönünce yüklenir; sunucu yeniden doğrular.
Dosyada PIN ve token tutulmaz; belgede kart UID'leri ve doğrulayıcılar vardır (kart anahtarı yok).
"""
import datetime
import hashlib
import hmac
import json
import secrets
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

YEREL_TOKEN_ONEKI = "SI"
YEREL_ID_TABANI = 1_000_000_000      # sunucu işlem numaralarından ayrışsın (firmware işlem no alanı 11 karakter)
IMZA_PENCERESI_SN = 90               # aynı okutmanın imzası KART/PIN adımlarında yeniden kabul edilir (sunucuyla aynı)
OTURUM_SN = 120
DURUM_VARSAYILAN = Path(__file__).with_name("standin_belge.json")


def dogrulayici(belge_id, uid, sayac, mac):
    """Sunucudaki standin.dogrulayici ile AYNI formül."""
    return hashlib.sha256(f"{belge_id}|{uid}|{int(sayac)}|{mac}".encode("utf-8")).hexdigest()


def _dec(x):
    try:
        return Decimal(str(x))
    except InvalidOperation:
        return Decimal("0")


def _zaman(metin):
    return datetime.datetime.fromisoformat(metin)


def plan_tutari(plan):
    """'200x8+100x1' -> 1700 (geçersizse None)."""
    try:
        return sum(int(n) * int(a) for n, a in (p.split("x") for p in plan.split("+")))
    except (ValueError, AttributeError):
        return None


class StandIn:
    def __init__(self, yol=DURUM_VARSAYILAN, simdi=None):
        self.yol = Path(yol)
        self._simdi = simdi or (lambda: datetime.datetime.now(datetime.timezone.utc))
        self._mono = time.monotonic
        self.durum = self._oku()
        self.oturumlar = {}          # yerel token -> (uid, bitis_monotonic)   (bellekte; yeniden başlatınca oturumlar düşer)
        self.kart_oturumu = {}       # uid -> (sayac, monotonic, mac)           aynı okutmanın KART/PIN adımları

    # ------------------------------------------------------------ durum dosyası

    def _oku(self):
        try:
            d = json.loads(self.yol.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("belge", None)
                d.setdefault("kullanim", {"toplam": "0", "kart": {}, "son_sayac": {}})
                d.setdefault("yerel_no", 0)
                d.setdefault("islemler", {})
                d.setdefault("anahtarlar", {})
                d.setdefault("negatif", [])
                return d
        except (OSError, ValueError):
            pass
        return {"belge": None, "kullanim": {"toplam": "0", "kart": {}, "son_sayac": {}}, "yerel_no": 0, "islemler": {}, "anahtarlar": {},
                "negatif": []}

    def _yaz(self):
        gecici = self.yol.with_suffix(".tmp")
        gecici.write_text(json.dumps(self.durum, ensure_ascii=False), encoding="utf-8")
        gecici.replace(self.yol)

    # ------------------------------------------------------------ belge

    def belge_kaydet(self, belge):
        """Yeni belge: limitler sıfırlanır (köprü belge istemeden önce günlüğü boşaltır; kullanılan sayaçlar korunur)."""
        son = dict(self.durum["kullanim"].get("son_sayac", {}))
        self.durum["belge"] = belge
        self.durum["kullanim"] = {"toplam": "0", "kart": {}, "son_sayac": son}
        if isinstance(belge.get("negatif"), list):
            self.durum["negatif"] = sorted({str(u).lower() for u in belge["negatif"]})
        self._yaz()

    def negatif_kaydet(self, liste):
        """Sunucunun güncel negatif listesi (yalnızca geçerli bir liste kabul edilir; son bilinen liste kalır)."""
        if not isinstance(liste, list):
            return False
        yeni = sorted({str(u).lower() for u in liste})
        if yeni != self.durum.get("negatif"):
            self.durum["negatif"] = yeni
            self._yaz()
        return True

    def negatif_mi(self, uid):
        return str(uid).lower() in self.durum.get("negatif", [])

    def belge(self):
        return self.durum.get("belge")

    def gecerli_mi(self):
        b = self.belge()
        if not b:
            return False
        try:
            return _zaman(b["baslangic"]) <= self._simdi() <= _zaman(b["bitis"])
        except (KeyError, ValueError):
            return False

    def yenilenmeli_mi(self):
        """Belge yok, bitti ya da ömrünün yarısı geçti."""
        b = self.belge()
        if not b or not self.gecerli_mi():
            return True
        try:
            bas, bit = _zaman(b["baslangic"]), _zaman(b["bitis"])
        except (KeyError, ValueError):
            return True
        return self._simdi() >= bas + (bit - bas) / 2

    # ------------------------------------------------------------ kart ve oturum

    def kart_dogrula(self, uid, sayac, mac):
        """Belgedeki kart + imza çevrimdışı doğrulanır. Döner: True ya da None (kabul edilemez -> 'Sunucu kapali')."""
        if not self.gecerli_mi() or not sayac or not mac:
            return None
        b = self.belge()
        if self.negatif_mi(uid):
            return None                                   # bloke/iptal/süresi dolmuş: belgede olsa bile çevrimdışı kabul edilmez
        kart = (b.get("kartlar") or {}).get(uid)
        if not kart:
            return None
        try:
            n = int(sayac)
        except ValueError:
            return None
        beklenen = (kart.get("sayaclar") or {}).get(str(n))
        if not beklenen or not hmac.compare_digest(beklenen, dogrulayici(b["belge_id"], uid, n, str(mac).lower())):
            return None
        simdi = self._mono()
        eski = self.kart_oturumu.get(uid)
        if eski and eski[0] == n and simdi - eski[1] <= IMZA_PENCERESI_SN:
            return True                                   # aynı okutma, aynı akış (KART -> PIN)
        if n <= int(self.durum["kullanim"]["son_sayac"].get(uid, 0)):
            return None                                   # kullanılmış sayaç: tekrar oynatma
        self.durum["kullanim"]["son_sayac"][uid] = n
        self.kart_oturumu[uid] = (n, simdi, str(mac).lower())
        self._yaz()
        return True

    def giris(self, uid):
        token = YEREL_TOKEN_ONEKI + secrets.token_hex(4)
        self.oturumlar[token] = (uid, self._mono() + OTURUM_SN)
        return token

    def yerel_token_mu(self, token):
        return str(token).startswith(YEREL_TOKEN_ONEKI) and len(str(token)) == 2 + 8

    def _oturum(self, token):
        o = self.oturumlar.get(token)
        if not o or self._mono() > o[1]:
            return None
        return o[0]

    # ------------------------------------------------------------ çekme

    def cekme(self, token, tutar, anahtar=""):
        """Döner: ("tamam", yerel_id, kayit) | ("tekrar", yerel_id, None) | ("hata", mesaj, None). `kayit`: günlüğe yazılacak sözlük."""
        if anahtar and anahtar in self.durum["anahtarlar"]:
            return "tekrar", self.durum["anahtarlar"][anahtar], None         # Arduino cevabı almadan yeniden denedi
        uid = self._oturum(token)
        if uid is None:
            return "hata", "Oturum gecersiz", None
        if not self.gecerli_mi():
            return "hata", "Cevrimdisi sure doldu", None
        b = self.belge()
        t = _dec(tutar)
        kati = int(b.get("tutar_kati", 10))
        if t <= 0 or t % kati != 0:
            return "hata", f"Tutar {kati} TL katı olmali", None
        if t > _dec(b["islem_limiti"]):
            return "hata", "Cevrimdisi islem limiti", None
        kart = b["kartlar"][uid]
        kart_kalan = min(_dec(kart["limit"]), _dec(b["kart_limiti"])) - _dec(self.durum["kullanim"]["kart"].get(uid, "0"))
        if t > kart_kalan:
            return "hata", "Cevrimdisi kart limiti", None
        if t > _dec(b["terminal_limiti"]) - _dec(self.durum["kullanim"]["toplam"]):
            return "hata", "Cevrimdisi ATM limiti", None
        son = self.kart_oturumu.get(uid)
        if not son:
            return "hata", "Kart imzasi yok", None
        self.durum["yerel_no"] += 1
        yerel = YEREL_ID_TABANI + self.durum["yerel_no"]
        kayit = {"belge": b["belge_id"], "uid": uid, "tutar": f"{t:.2f}", "sayac": str(son[0]), "mac": son[2]}
        self.durum["kullanim"]["toplam"] = str(_dec(self.durum["kullanim"]["toplam"]) + t)
        self.durum["kullanim"]["kart"][uid] = str(_dec(self.durum["kullanim"]["kart"].get(uid, "0")) + t)
        self.durum["islemler"][str(yerel)] = {"tutar": f"{t:.2f}", "uid": uid, "kayit": ""}
        if anahtar:
            self.durum["anahtarlar"][anahtar] = yerel
        self.kart_oturumu.pop(uid, None)                  # bir imza = bir çekme: ikincisi için kart yeniden okutulur
        self.oturumlar.pop(token, None)
        self._yaz()
        return "tamam", yerel, kayit

    def kayit_baglandi(self, yerel, kayit_id):
        """Günlük satırının kimliği (sunucudaki `kayit_id`) bilindi: teslim satırı buna bağlanır."""
        self.durum["islemler"][str(yerel)]["kayit"] = kayit_id
        self._yaz()

    # ------------------------------------------------------------ teslim

    def teslim(self, yerel, durum, verilen=""):
        """Döner: ("tamam", kayit_id, (sonuc, iade_metni)) ya da ("hata", mesaj, None). Teslim olmadıysa limit geri açılır."""
        i = self.durum["islemler"].get(str(yerel))
        if i is None:
            return "hata", "Islem bulunamadi", None
        tutar = _dec(i["tutar"])
        if durum == "A":
            sonuc, iade = "ALINDI", Decimal("0.00")
        elif durum in ("H", "S"):
            sonuc, iade = "GERI", tutar
            self._limit_geri_ac(i["uid"], tutar)
        elif durum == "K":
            verilen_tutar = plan_tutari(verilen)
            if verilen_tutar is None or not (0 < verilen_tutar < tutar):
                return "hata", "Gecersiz eksik verme", None
            sonuc, iade = "KISMI", tutar - Decimal(verilen_tutar)
            self._limit_geri_ac(i["uid"], iade)
        else:
            return "hata", "Gecersiz teslim", None
        return "tamam", i["kayit"], (sonuc, f"{iade:.2f}")

    def _limit_geri_ac(self, uid, tutar):
        k = self.durum["kullanim"]
        k["toplam"] = str(max(Decimal("0"), _dec(k["toplam"]) - tutar))
        k["kart"][uid] = str(max(Decimal("0"), _dec(k["kart"].get(uid, "0")) - tutar))
        self._yaz()
