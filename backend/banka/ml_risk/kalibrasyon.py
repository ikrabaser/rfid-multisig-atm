"""Gölge modda biriken ML puanlarından eşik kalibrasyonu (saf Python, veritabanı yok).

ETİKET YOKTUR: hangi işlemin gerçekten dolandırıcılık olduğunu bilmiyoruz. Bu yüzden burada tespit başarısı ölçülmez; iki şey sorulur:
  1. Bir eşik ne kadar alarm üretir (işaretlenen işlem oranı) ve kuralla ne kadar örtüşür?
  2. Model bu veriye uyuyor mu? ML puanı, eğitimdeki normal işlemlerin yüzdeliğidir; yani eşik e için işlemlerin yaklaşık (100,5 - e)%'i
     işaretlenmelidir (e=99 -> %1,5). Gözlenen oran bunun çok üstündeyse veri eğitim dağılımından kaymıştır (model yeniden eğitilmeli) ya da
     gerçekten çok sayıda sıra dışı işlem vardır; ikisi bu veriyle ayırt edilemez.
"""
ADAY_ESIKLER = (80, 90, 95, 98, 99, 100)
KAYMA_ORANI = 3.0                  # gözlenen / beklenen bundan büyükse uyarı
KAYMA_EN_AZ_ISARET = 5             # ve en az bu kadar işaretli işlem varsa (küçük örnekte oynak olmasın)
YETERLI_ORNEK = 100                # bundan azsa öneri güvenilmez
YUZDELIKLER = (50, 90, 95, 99)


def beklenen_oran(esik):
    """puan = round(yüzdelik); puan >= esik  <=>  yüzdelik >= esik - 0,5  =>  eğitimde yaklaşık (100,5 - esik)%."""
    return max(0.0, min(1.0, (100.5 - esik) / 100.0))


def yuzdelik(sirali, q):
    """En yakın sıra yöntemi; `sirali` artan sıralı, boş değil."""
    if not 0 < q <= 100:
        raise ValueError("yüzdelik 0-100 arasında olmalı")
    sira = max(1, -(-len(sirali) * q // 100))                    # ceil(n*q/100)
    return sirali[int(sira) - 1]


def analiz(ml, kural, kural_esik, hedef_oran=0.02, esikler=ADAY_ESIKLER):
    """`ml` ve `kural`: aynı işlemlerin ML puanı ve kural skoru listeleri (aynı uzunlukta).

    Dönüş: {"n", "yuzdelikler": {q: puan}, "adaylar": [...], "oneri": en küçük eşik ya da None, "uyarilar": [...]}.
    `oneri`: işaretlenen oranı `hedef_oran`ı aşmayan EN KÜÇÜK tam sayı eşik (1..100); 100 bile aşıyorsa None.
    """
    if len(ml) != len(kural):
        raise ValueError("ml ve kural listeleri aynı uzunlukta olmalı")
    n = len(ml)
    sonuc = {"n": n, "yuzdelikler": {}, "adaylar": [], "oneri": None, "uyarilar": [], "hedef_oran": hedef_oran}
    if n == 0:
        return sonuc
    sirali = sorted(ml)
    sonuc["yuzdelikler"] = {q: yuzdelik(sirali, q) for q in YUZDELIKLER} | {100: sirali[-1]}

    def say(e):
        return sum(1 for p in ml if p >= e)

    for e in esikler:
        isaretli = say(e)
        ikisi = sum(1 for p, k in zip(ml, kural) if p >= e and k >= kural_esik)
        oran, beklenen = isaretli / n, beklenen_oran(e)
        sonuc["adaylar"].append({"esik": e, "isaretli": isaretli, "oran": oran, "beklenen": beklenen,
                                 "ikisi": ikisi, "yalniz_ml": isaretli - ikisi,
                                 "kayma": isaretli >= KAYMA_EN_AZ_ISARET and oran > KAYMA_ORANI * beklenen})
    for e in range(1, 101):
        if say(e) / n <= hedef_oran:
            sonuc["oneri"] = e
            break
    if n < YETERLI_ORNEK:
        sonuc["uyarilar"].append(f"Yalnızca {n} skorlanan işlem var (en az {YETERLI_ORNEK} önerilir): öneri güvenilir değil.")
    kayanlar = [a["esik"] for a in sonuc["adaylar"] if a["kayma"]]
    if kayanlar:
        sonuc["uyarilar"].append(
            f"Eşik {', '.join(map(str, kayanlar))} için işaretlenen oran, eğitim dağılımının beklediğinin {KAYMA_ORANI:g} katından fazla: veri eğitimden "
            "kaymış olabilir (yeniden eğitmeyi düşün: ml_risk_egit --kaynak veritabani) ya da gerçekten çok sayıda sıra dışı işlem var; etiketsiz ayırt edilemez.")
    if sonuc["oneri"] is None:
        sonuc["uyarilar"].append(f"{hedef_oran:.1%} hedef oranı 100 puanda bile aşılıyor (çok sayıda işlem 100 alıyor): bu eşikle hedefe inilemez.")
    return sonuc
