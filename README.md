# YÖK Akademik Veri Kazıma Sistemi — v3

Türkiye'deki **208 üniversitenin tüm akademik kadrosunu** (~186.000 profil)
kazıyan, Python 3.12 uyumlu, üretim seviyesinde pipeline.

> **v3 Yenilikleri:**  
> - Session-cache bug düzeltildi (artık her profil için ayrı TCP bağlantısı açılıyor)  
> - Parse motoru yeniden yazıldı (unvan+isim+üniversite bitişik gelme sorunu çözüldü)  
> - `reparse` komutuyla mevcut bozuk veriler tek komutla düzeltilebiliyor  
> - `inspect_data.py` ile e-posta/ORCID/isim arama aracı eklendi

---

## Gereksinimler

- **Python 3.12** veya üzeri
- İnternet bağlantısı

```bash
pip install -r requirements.txt
```

---

## Dosya Yapısı

```
yok_scraper/
├── main.py                 ← Ana giriş noktası
├── config.py               ← URL'ler, gecikmeler, ayarlar
├── http_client.py          ← Async HTTP istemcisi (session-cache fix dahil)
├── state_manager.py        ← SQLite veritabanı yönetimi
├── models.py               ← Pydantic veri modelleri
├── stage1_universities.py  ← 208 üniversite token toplama
├── stage2_academic_ids.py  ← ~186.000 akademisyen ID toplama
├── stage3_profiles.py      ← Her akademisyenin profil kazıma
├── inspect_data.py         ← Veriyi inceleme & arama aracı  ← YENİ
├── reparse_profiles.py     ← Mevcut bozuk veriyi düzeltme
├── requirements.txt
├── state.db                ← İlerleme veritabanı (otomatik oluşur)
└── output/                 ← CSV çıktıları (otomatik oluşur)
    ├── academics_clean.csv
    ├── academics_errors.csv
    └── inspect_export.csv
```

---

## Hızlı Başlangıç

### Tek Komutla Tümünü Çalıştır

```bash
python main.py run
```

### Aşama Aşama

```bash
python main.py setup     # Veritabanı oluştur (1 kez)
python main.py stage1    # 208 üniversite token topla  (~1 dk)
python main.py stage2    # ~186.000 akademisyen ID topla (~4-6 saat)
python main.py stage3    # Her profili kaz (~10-15 saat)
python main.py export    # CSV'ye aktar
```

### İlerlemeyi İzle

```bash
python main.py status
```

---

## Çekilen Veriyi İnceleme — inspect_data.py

Bu araç, `state.db` içindeki profilleri sorgulamanızı sağlar.
**Stage 3 çalışırken bile kullanılabilir.**

### Özet İstatistikler

```bash
python inspect_data.py
```

Çıktı örneği:
```
=======================================================
  YÖK Akademik — Veri Özeti (186.000 profil)
=======================================================
  ad + soyad (tam isim)    : 182.400/186.000   98.1%  ████████████████████
  unvan                    : 185.100/186.000   99.5%  ████████████████████
  universite               : 186.000/186.000  100.0%  ████████████████████
  e-posta                  :  62.000/186.000   33.3%  ██████
  ORCID                    :  58.000/186.000   31.2%  ██████
  ...
```

### E-posta Listesi

```bash
python inspect_data.py email
```

```
#     E-posta                                       Ad Soyad                       Üniversite
1     ahmet.yilmaz@ankara.edu.tr                    AHMET YILMAZ                   ANKARA ÜNİVERSİTESİ
2     ayse.kaya@itu.edu.tr                          AYŞE KAYA                      İSTANBUL TEKNİK ÜNİVERSİTESİ
...
Toplam e-posta: 62.000 / 186.000 profil
```

### ORCID Listesi

```bash
python inspect_data.py orcid
```

```
#     ORCID                  Ad Soyad                       Üniversite
1     0000-0001-2345-6789    AHMET YILMAZ                   ANKARA ÜNİVERSİTESİ
...
```

### İsim / Üniversite / Alan Araması

```bash
python inspect_data.py search Ahmet Yılmaz
python inspect_data.py search "İTÜ"
python inspect_data.py search "makine mühendisliği"
```

Çıktı örneği:
```
'Ahmet Yılmaz' için 3 sonuç bulundu:

  İsim       : AHMET YILMAZ
  Unvan      : PROFESÖR DR.
  Üniversite : ANKARA ÜNİVERSİTESİ
  Bölüm      : İNŞAAT MÜHENDİSLİĞİ
  E-posta    : a.yilmaz@ankara.edu.tr
  ORCID      : 0000-0001-2345-6789
  Araş. ID   : 23823
```

### CSV'ye Aktarım

```bash
python inspect_data.py export
# → output/inspect_export.csv
```

---

## CSV Sütunları (export komutu)

| Sütun | Açıklama | Örnek |
|---|---|---|
| author_id | YÖK akademisyen ID | DAAF4492D7DB1E0F |
| ad | İsim | Ahmet |
| soyad | Soyisim | Yılmaz |
| unvan | Akademik unvan | PROFESÖR DR. |
| universite | Üniversite adı | ANKARA ÜNİVERSİTESİ |
| fakulte | Fakülte | MÜHENDİSLİK FAKÜLTESİ |
| bolum | Bölüm | İNŞAAT MÜHENDİSLİĞİ |
| anabilim_dali | Anabilim dalı | YAPI MEKANİĞİ |
| email_raw | E-posta | a.yilmaz@ankara.edu.tr |
| orcid_raw | ORCID ID | 0000-0001-2345-6789 |
| arastirmaci_id | YÖK Araştırmacı ID | 23823 |
| temel_alan | Temel alan | Mühendislik Temel Alanı |

---

## Sistem Çökerse Ne Yaparsın?

Hiçbir şey kaybetmezsin. Kaldığı yerden devam eder:

```bash
python main.py run
```

`state.db` dosyasındaki `status` alanına bakarak tamamlananları atlar.

---

## v3'te Düzeltilen Kritik Bug: Session Cache

**Eski davranış:** `stage3` çalıştırıldığında log'da hep aynı kişi görünüyordu:
```
[1/186258] ✓ AYDIN EMRE CEVİZ
[2/186258] ✓ AYDIN EMRE CEVİZ
[3/186258] ✓ AYDIN EMRE CEVİZ   ← hep aynı kişi!
```

**Sebep:** YÖK sunucusu TCP session bazlı önbellekleme yapıyor.  
Aynı bağlantı üzerinden `clear_cookies()` çağrılsa bile sunucu,
o session'a ait ilk profili döndürüyor.

**Çözüm:** `http_client.py`'deki `fetch_profile_isolated()` fonksiyonu,
her profil için sıfırdan yeni bir `httpx.AsyncClient` (= yeni TCP bağlantısı)
açıyor. Bu sayede sunucu her seferinde gerçek profili döndürüyor.

---

## Mevcut Bozuk Veriyi Düzeltme

v2'de kazınmış profillerde unvan+isim+üniversite birleşik geliyordu
(`DOÇENTUMUT TÜRKABDULLAH GÜL ÜNİVERSİTESİ`). Bu komutu **bir kez** çalıştır:

```bash
python main.py reparse
```

veya doğrudan:

```bash
python reparse_profiles.py
```

---

## Hız Ayarları (config.py)

```python
class ScraperSettings:
    DELAYS = {
        "page":    (0.1, 0.5),   # Sayfa geçişleri
        "profile": (0.3, 0.7),   # Profil istekleri  ← burayı artır
    }
```

**Önerilen minimum (ban yememek için):**
```python
"profile": (0.5, 1.2)
```

---

## YÖK Seni Engellerse

```
!!! YÖK TARAFINDAN ENGELLENDİN !!!
```

1. En az 15-20 dakika bekle
2. VPN veya farklı ağa geç (telefon hotspot)
3. `python main.py run` — kaldığı yerden devam eder

---

## Tahmini Süreler

| Aşama | Kayıt | Süre |
|---|---|---|
| Stage 1 | 208 üniversite | ~1 dakika |
| Stage 2 | ~186.000 ID | ~4-6 saat |
| Stage 3 | ~186.000 profil | ~10-20 saat |
| **Toplam** | **~186.000** | **~1-2 gün** |

Gece başlatıp sabah kontrol edebilirsin. Müdahale gerekmez.

---

## Tüm Komutlar

```bash
python main.py setup          # Veritabanı hazırlama
python main.py stage1         # Üniversite tokenları
python main.py stage2         # Akademisyen IDleri
python main.py stage3         # Profil kazıma
python main.py export         # CSV çıktısı
python main.py status         # İlerleme tablosu
python main.py run            # Tümünü sırayla çalıştır
python main.py reparse        # Bozuk veriyi düzelt
python main.py reset-profiles # Profilleri sil (yeniden başla)
python main.py reset-stage3   # Sadece stage3 sıfırla

python inspect_data.py             # Veri özeti
python inspect_data.py email       # E-posta listesi
python inspect_data.py orcid       # ORCID listesi
python inspect_data.py search Ali  # Arama
python inspect_data.py export      # CSV aktarım
```
