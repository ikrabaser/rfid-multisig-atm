"""Koprunun (bridge) konustugu JSON API. Hepsi POST, hepsi X-Kopru-Anahtari ister."""
import hmac
import json
from functools import wraps

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import baglam, izleme, services, standin, terminal as terminal_modulu
from .hashlog import zinciri_dogrula
from .services import IslemHatasi


def _hata(mesaj, kod="hata", http=400, **ekstra):
    return JsonResponse({"ok": False, "hata": mesaj, "kod": kod, **ekstra}, status=http)


def kopru_endpoint(fn):
    @csrf_exempt
    @require_http_methods(["POST"])
    @wraps(fn)
    def sarmal(request, *args, **kwargs):
        if settings.API_SADECE_HTTPS and not request.is_secure():
            return _hata("HTTPS gerekli", "https", 403)
        anahtar = request.headers.get("X-Kopru-Anahtari", "")
        if not hmac.compare_digest(anahtar, settings.KOPRU_API_ANAHTARI):
            return _hata("Yetkisiz", "yetkisiz", 401)
        try:
            govde = json.loads(request.body or b"{}")
            if not isinstance(govde, dict):
                raise ValueError
        except ValueError:
            return _hata("Geçersiz JSON", "json")
        try:
            terminal = terminal_modulu.terminal_coz(request.headers.get("X-Terminal-Id"))
        except IslemHatasi as e:
            return _hata(e.mesaj, e.kod, 403)
        izleme.nabiz(terminal.kod)          # terminalden gelen her istek "görüldü" sayılır (en çok 3 sn'de bir yazar)
        try:
            with baglam.terminal_baglami(terminal.kod):
                sonuc = fn(govde, *args, **kwargs)
        except IslemHatasi as e:
            return _hata(e.mesaj, e.kod, **e.ekstra)
        except standin.StandInHatasi as e:
            return _hata(e.mesaj, e.kod)
        return JsonResponse({"ok": True, **sonuc})

    return sarmal


@kopru_endpoint
def heartbeat(g):
    """Köprünün terminal adına yolladığı nabız (PING/HELLO). Açık bağlantı vakası varsa çözülür."""
    d = izleme.nabiz(baglam.terminal(), zorla=True)
    return {"durum": d["durum"] if d else "BILINMIYOR", "esik_sn": settings.TERMINAL_CEVRIMDISI_SN}


@kopru_endpoint
def kart(g):
    return {"tip": services.kart_tipi(g.get("uid"), services.imza_coz(g.get("sayac"), g.get("mac")))}


@kopru_endpoint
def giris(g):
    return services.musteri_giris(g.get("uid"), g.get("pin"), services.imza_coz(g.get("sayac"), g.get("mac")))


@kopru_endpoint
def pin_degistir(g):
    return services.pin_degistir(g.get("token"), g.get("eski"), g.get("yeni"))


@kopru_endpoint
def bakiye(g):
    return services.bakiye_sorgula(g.get("token"))


@kopru_endpoint
def islem(g):
    return services.islem_baslat(g.get("token"), g.get("tur"), g.get("tutar"), g.get("hedef"), g.get("anahtar"))


@kopru_endpoint
def kasa_ac(g):
    return services.kasa_acma_baslat(g.get("uid"), g.get("pin"), services.imza_coz(g.get("sayac"), g.get("mac")))


@kopru_endpoint
def onay(g):
    return services.onay_karar(g.get("talep_id"), g.get("uid"), g.get("pin"), g.get("karar", "ONAY"),
                               services.imza_coz(g.get("sayac"), g.get("mac")))


@kopru_endpoint
def talep(g):
    return services.talep_durumu(g.get("talep_id"))


@kopru_endpoint
def bekleyen(g):
    return {"talep": services.bekleyen_talep()}


@kopru_endpoint
def log_dogrula(g):
    return zinciri_dogrula()


@kopru_endpoint
def terminal_gunlugu(g):
    return terminal_modulu.gunluk_yukle(g.get("girdiler"), baglam.terminal())


@kopru_endpoint
def standin_belge(g):
    """Terminale çevrimdışı (stand-in) belgesi verir; yetki açık değilse hata döner (köprü sessizce çevrimdışı moda geçmez)."""
    return {"belge": standin.belge_uret(baglam.terminal())}


@kopru_endpoint
def standin_negatif(g):
    """Çevrimdışı terminale güncel negatif liste (bloke, iptal, süresi dolmuş kartlar)."""
    return standin.negatif()


@kopru_endpoint
def teslim(g):
    return services.teslim_bildir(g.get("islem_id"), g.get("durum"), g.get("verilen"))
