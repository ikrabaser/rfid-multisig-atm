"""Dekont ve ekstre web sayfaları (yönetim kullanıcıları): yazdırılabilir HTML, JSON (dekont) ve CSV (ekstre).

Yetki: dekont için `banka.view_islem`, ekstre için `banka.view_hesap` + `banka.view_hesaphareketi` (Denetçi grubunda vardır).
Müşteri verisi içerdiği için her görüntüleme/indirme hash zincirine `belge_goruntulendi` olarak yazılır (kim, ne, hangi aralık);
belgenin kendisi ve müşteri adı zincire girmez, hesap numarası maskelidir.
"""
import datetime
from functools import wraps

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import dekont, ekstre
from .dekont import maske
from .hashlog import kayit_ekle
from .models import Islem


def izin_gerekli(*izinler):
    def donatici(view):
        @wraps(view)
        def sarmal(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
            if not (request.user.is_active and request.user.is_staff and all(request.user.has_perm(f"banka.{i}") for i in izinler)):
                raise PermissionDenied("Bu belge için yetkiniz yok")
            return view(request, *args, **kwargs)
        return sarmal
    return donatici


def _gun(metin, varsayilan):
    if not metin:
        return varsayilan
    try:
        return datetime.date.fromisoformat(metin)
    except ValueError:
        raise Http404("Tarih YYYY-MM-DD biçiminde olmalı")


def _erisim_kaydi(request, tur, **ek):
    kayit_ekle("belge_goruntulendi", {"belge": tur, "kullanici": request.user.get_username()[:60], **ek})


def _no_store(cevap):
    cevap["Cache-Control"] = "no-store"
    return cevap


@require_GET
@izin_gerekli("view_islem")
def dekont_sayfa(request, islem_id):
    islem = Islem.objects.select_related("hesap", "hedef_hesap").filter(pk=islem_id).first()
    if islem is None:
        raise Http404("İşlem bulunamadı")
    try:
        d = dekont.olustur(islem)
    except dekont.DekontHatasi as e:
        return _no_store(render(request, "banka/belge_dekont.html", {"hata": e.mesaj, "islem_id": islem_id}, status=409))
    bicim = request.GET.get("bicim", "html")
    _erisim_kaydi(request, "dekont", islem_id=islem.id, bicim=bicim if bicim == "json" else "html")
    if bicim == "json":
        cevap = JsonResponse(d, json_dumps_params={"ensure_ascii": False, "sort_keys": True, "indent": 2})
        cevap["Content-Disposition"] = f'attachment; filename="{d["referans"]}.json"'
        return _no_store(cevap)
    return _no_store(render(request, "banka/belge_dekont.html", {"d": d, "dogrulama": dekont.dogrula(d)}))


@require_GET
@izin_gerekli("view_hesap", "view_hesaphareketi")
def ekstre_sayfa(request, hesap_no):
    try:
        hesap = ekstre.hesap_bul(hesap_no)
    except ekstre.EkstreHatasi:
        raise Http404("Hesap bulunamadı")
    bitis = _gun(request.GET.get("bitis"), timezone.localdate())
    baslangic = _gun(request.GET.get("baslangic"), bitis - datetime.timedelta(days=29))
    try:
        e = ekstre.olustur(hesap, baslangic, bitis)
    except ekstre.EkstreHatasi as hata:
        return _no_store(render(request, "banka/belge_ekstre.html", {"hata": hata.mesaj, "hesap_no": maske(hesap.hesap_no)}, status=400))
    bicim = request.GET.get("bicim", "html")
    _erisim_kaydi(request, "ekstre", hesap=maske(hesap.hesap_no), baslangic=e["baslangic"], bitis=e["bitis"],
                  bicim=bicim if bicim == "csv" else "html")
    if bicim == "csv":
        cevap = HttpResponse("\ufeff" + ekstre.csv_yaz(e), content_type="text/csv; charset=utf-8")
        cevap["Content-Disposition"] = f'attachment; filename="ekstre-{hesap.hesap_no}-{e["baslangic"]}-{e["bitis"]}.csv"'
        return _no_store(cevap)
    return _no_store(render(request, "banka/belge_ekstre.html", {"e": e}))
