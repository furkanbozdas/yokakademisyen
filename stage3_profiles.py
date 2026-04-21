"""
Aşama 3 — Profil Kazıyıcı (v3)

Kritik Düzeltmeler:
1. SESSION CACHE BUG: fetch_profile_isolated() her profil için sıfırdan yeni
   bir httpx.AsyncClient açar. Aynı TCP/session üzerinden cookie temizlenip
   istek atılsa bile YÖK hep önbellekteki profili döndürüyor. Bu fix ile
   her profil gerçek bağlantıyla çekiliyor.

2. PARSE DÜZELTME: YÖK'ün viewAuthor.jsp sayfasında veriler şu şekilde gelir:
   - unvan + isim + üniversite BİTİŞİK string (boşluksuz):
     "DOÇENTUMUT TÜRKABDULLAH GÜL ÜNİVERSİTESİ"
   - Üniversite adı, Stage 1'de toplanan 208 üniversite listesinden
     ters arama ile bulunur. Öncesindeki kısım unvan+isim olarak ayrıştırılır.
"""
import asyncio
import json
import logging
import re
import sqlite3
from typing import Optional

from bs4 import BeautifulSoup

from config import Endpoints, Paths
from http_client import fetch_profile_isolated
from state_manager import StateManager

logger = logging.getLogger(__name__)

# ── Regex ─────────────────────────────────────────────────────────────────────
ORCID_RE = re.compile(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]")
EMAIL_RE = re.compile(r"[\w.\-+]+(?:\[at\]|@)[\w.\-]+\.[a-zA-Z]{2,}")
ARID_RE  = re.compile(r"(?:araştırmacı\s*(?:id|kimlik)\s*[:\-]?\s*)(\d+)", re.I)

# Unvan kalıpları — uzundan kısaya
UNVAN_PATTERNS = [
    "PROF. DR.",
    "DOÇ. DR.",
    "DR. ÖĞR. ÜYESİ",
    "DOKTOR ÖĞRETİM ÜYESİ",
    "ÖĞR. GÖR. DR.",
    "ARAŞTIRMA GÖREVLİSİ DR.",
    "ARAŞTIRMA GÖREVLİSİ",
    "ÖĞRETİM GÖREVLİSİ",
    "ÖĞR. GÖR.",
    "PROFESÖR",
    "DOÇENT",
    "UZMAN",
    "DR.",
]

UNVAN_CANONICAL = {
    "PROF. DR.":               "PROFESÖR DR.",
    "DOÇ. DR.":                "DOÇENT DR.",
    "DR. ÖĞR. ÜYESİ":         "DR. ÖĞR. ÜYESİ",
    "DOKTOR ÖĞRETİM ÜYESİ":   "DR. ÖĞR. ÜYESİ",
    "ÖĞR. GÖR. DR.":           "ÖĞR. GÖR. DR.",
    "ÖĞR. GÖR.":               "ÖĞR. GÖR.",
    "ARAŞTIRMA GÖREVLİSİ DR.": "ARAŞTIRMA GÖREVLİSİ DR.",
    "ARAŞTIRMA GÖREVLİSİ":     "ARAŞTIRMA GÖREVLİSİ",
    "ÖĞRETİM GÖREVLİSİ":       "ÖĞRETİM GÖREVLİSİ",
    "PROFESÖR":                "PROFESÖR",
    "DOÇENT":                  "DOÇENT",
    "UZMAN":                   "UZMAN",
    "DR.":                     "DR.",
}

# ── Üniversite listesi (Stage 1'den) ─────────────────────────────────────────
_UNI_NAMES: list[str] = []

def _load_uni_names() -> list[str]:
    """state.db'den üniversite adlarını yükler (uzundan kısaya sıralı)."""
    global _UNI_NAMES
    if _UNI_NAMES:
        return _UNI_NAMES
    try:
        conn = sqlite3.connect(str(Paths.DB_PATH))
        rows = conn.execute("SELECT DISTINCT name FROM universities").fetchall()
        conn.close()
        _UNI_NAMES = sorted(
            [r[0].upper().strip() for r in rows if r[0]],
            key=len,
            reverse=True,
        )
    except Exception as e:
        logger.warning("Üniversite listesi yüklenemedi: %s", e)
        _UNI_NAMES = []
    return _UNI_NAMES


# ── Temel Yardımcılar ─────────────────────────────────────────────────────────

def extract_unvan(text: str) -> Optional[str]:
    text_upper = text.upper()
    for pattern in UNVAN_PATTERNS:
        if pattern in text_upper:
            return UNVAN_CANONICAL.get(pattern, pattern)
    return None


def strip_unvan(text: str) -> str:
    text_upper = text.upper()
    for pattern in UNVAN_PATTERNS:
        if text_upper.startswith(pattern):
            return text[len(pattern):].strip()
    for pattern in UNVAN_PATTERNS:
        idx = text_upper.find(pattern)
        if idx != -1:
            return (text[:idx] + text[idx + len(pattern):]).strip()
    return text.strip()


def split_ad_soyad(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


def _find_university_in_text(text: str) -> tuple[Optional[str], str]:
    """
    Verilen metinde bilinen üniversite adını arar.
    Dönüş: (üniversite_adı, üniversiteden_önceki_kısım)
    Bulamazsa fallback regex dener.
    """
    text_upper = text.upper()
    uni_names = _load_uni_names()

    # Önce bilinen isimler listesinden (en uzun önce)
    for uni in uni_names:
        idx = text_upper.find(uni)
        if idx != -1:
            return text[idx:idx + len(uni)].strip(), text[:idx].strip()

    # Fallback: regex ile ÜNİVERSİTESİ içeren kısım
    m = re.search(
        r"([A-ZÇĞİÖŞÜa-zçğışöüÇĞİÖŞÜ\s\-\.]+?ÜNİVERSİTESİ)",
        text, re.IGNORECASE,
    )
    if m:
        uni = m.group(1).strip()
        before = text[:m.start()].strip()
        return uni, before

    return None, text


# ── Ana Parse Fonksiyonu ──────────────────────────────────────────────────────

def parse_profile(html: str, author_id: str) -> dict:
    """
    YÖK viewAuthor.jsp sayfasından profil bilgilerini parse eder.
    """
    soup = BeautifulSoup(html, "lxml")

    result: dict = {
        "author_id":         author_id,
        "ad":                None,
        "soyad":             None,
        "unvan":             None,
        "universite":        None,
        "fakulte":           None,
        "bolum":             None,
        "anabilim_dali":     None,
        "email_raw":         None,
        "orcid_raw":         None,
        "arastirmaci_id":    None,
        "temel_alan":        None,
        "ana_bilim_dallari": None,
        "calisma_alanlari":  None,
    }

    # ── 1. Meta author (en güvenilir isim kaynağı) ───────────────────────────
    meta = soup.find("meta", attrs={"name": "author"})
    if meta and meta.get("content"):
        content_str = meta["content"].strip()
        name_part   = content_str.split(",")[0].strip()
        clean_name  = strip_unvan(name_part)
        if len(clean_name) >= 3:
            result["ad"], result["soyad"] = split_ad_soyad(clean_name)
            result["unvan"] = extract_unvan(name_part)

    # ── 2. Gürültü temizleme ─────────────────────────────────────────────────
    for el in soup(["nav", "header", "footer", "script", "style", "noscript"]):
        el.decompose()

    content = (
        soup.select_one(".col-lg-10")
        or soup.find("main")
        or soup.find("body")
        or soup
    )

    # ── 3. İsim yoksa başlık taglarından dene ────────────────────────────────
    if not result["ad"]:
        for sel in ["h2", "h3", ".authorName", ".profileName", ".kisi-ad", ".name"]:
            el = content.select_one(sel)
            if el:
                text = el.get_text(strip=True)
                clean = strip_unvan(text)
                if len(clean) >= 3:
                    result["ad"], result["soyad"] = split_ad_soyad(clean)
                    if not result["unvan"]:
                        result["unvan"] = extract_unvan(text)
                    break

    # ── 4. Sayfa satırlarını tara ────────────────────────────────────────────
    full_text = content.get_text(separator="\n", strip=True)
    lines = [l.strip() for l in full_text.split("\n") if l.strip()]

    for i, line in enumerate(lines):
        line_upper = line.upper()

        # ORCID
        if not result["orcid_raw"]:
            m = ORCID_RE.search(line)
            if m:
                result["orcid_raw"] = m.group(0)

        # Email
        if not result["email_raw"]:
            m = EMAIL_RE.search(line)
            if m:
                result["email_raw"] = m.group(0)

        # Araştırmacı ID
        if not result["arastirmaci_id"]:
            m = ARID_RE.search(line)
            if m:
                result["arastirmaci_id"] = m.group(1)

        # Temel alan
        if not result["temel_alan"] and "TEMEL ALANI" in line_upper:
            result["temel_alan"] = line

        # Slash ile ayrılmış hiyerarşik format
        # ÜNİVERSİTE/FAKÜLTE/BÖLÜM/ANABİLİM DALI
        if not result["universite"] and "/" in line and "ÜNİVERSİTESİ" in line_upper:
            parts = [p.strip() for p in line.split("/") if p.strip()]
            for part in parts:
                pu = part.upper()
                if "ÜNİVERSİTESİ" in pu and not result["universite"]:
                    uni, before = _find_university_in_text(part)
                    result["universite"] = uni or part
                    if before and not result["ad"]:
                        unvan = extract_unvan(before)
                        nm    = strip_unvan(before)
                        if len(nm) >= 3:
                            result["ad"], result["soyad"] = split_ad_soyad(nm)
                            result["unvan"] = unvan
                elif any(k in pu for k in ["FAKÜLTESİ", "YÜKSEKOKULU", "ENSTİTÜSÜ"]):
                    if not result["fakulte"]:
                        result["fakulte"] = part
                elif any(k in pu for k in ["BÖLÜMÜ", "BÖLÜM"]):
                    if not result["bolum"]:
                        result["bolum"] = part
                elif "ANABİLİM" in pu:
                    if not result["anabilim_dali"]:
                        result["anabilim_dali"] = part
            continue

        # Boşluksuz birleşik format: UNVANISIMÜNIVERSITE
        if not result["universite"] and "ÜNİVERSİTESİ" in line_upper:
            uni, before = _find_university_in_text(line)
            if uni:
                result["universite"] = uni
                if before:
                    unvan = extract_unvan(before)
                    nm    = strip_unvan(before)
                    if not result["unvan"] and unvan:
                        result["unvan"] = unvan
                    if not result["ad"] and len(nm) >= 3:
                        result["ad"], result["soyad"] = split_ad_soyad(nm)

                # Sonraki satırlar fakülte/bölüm
                if not result["fakulte"]:
                    for next_line in lines[i+1:i+5]:
                        nu = next_line.upper()
                        if any(k in nu for k in ["FAKÜLTESİ", "YÜKSEKOKULU", "ENSTİTÜSÜ"]):
                            result["fakulte"] = next_line
                        elif any(k in nu for k in ["BÖLÜMÜ", "BÖLÜM"]) and not result["bolum"]:
                            result["bolum"] = next_line
                        elif "ANABİLİM" in nu and not result["anabilim_dali"]:
                            result["anabilim_dali"] = next_line

    # ── 5. Unvan hâlâ yoksa tüm metinden çek ────────────────────────────────
    if not result["unvan"]:
        result["unvan"] = extract_unvan(full_text)

    # ── 6. İsim hâlâ yoksa ilk anlamlı satırdan dene ────────────────────────
    if not result["ad"]:
        for line in lines[:15]:
            clean = strip_unvan(line)
            # Sadece harf/boşluk içeriyorsa isim adayı
            if (
                len(clean) >= 4
                and re.match(r"^[A-ZÇĞİÖŞÜa-zçğışöüÇĞİÖŞÜ\s\-]+$", clean)
                and "ÜNİVERSİTESİ" not in clean.upper()
            ):
                result["ad"], result["soyad"] = split_ad_soyad(clean)
                break

    return result


# ── Profil İşleyici ───────────────────────────────────────────────────────────

async def process_profile(
    author_id: str,
    state: StateManager,
    index: int,
    total: int,
) -> bool:
    referer = (
        Endpoints.BASE_URL
        + "/AkademikArama/view/searchResultviewListAuthorAndUniversities.jsp"
    )

    for attempt in range(1, 4):
        try:
            response = await fetch_profile_isolated(author_id, referer)

            if response.status_code >= 400:
                logger.warning(
                    "[%d/%d] HTTP %d | authorId=%s | deneme %d/3",
                    index, total, response.status_code, author_id, attempt,
                )
                if attempt < 3:
                    await asyncio.sleep(2 ** attempt)
                    continue
                await state.mark_profile_error(author_id, f"HTTP {response.status_code}")
                return False

            profile_data = parse_profile(response.text, author_id)
            raw_json     = json.dumps(profile_data, ensure_ascii=False)
            await state.save_profile(author_id, raw_json)

            ad    = profile_data.get("ad") or "?"
            soyad = profile_data.get("soyad") or "?"
            uni   = profile_data.get("universite") or "-"
            logger.info("[%d/%d] ✓ %s %s | %s", index, total, ad, soyad, uni)
            return True

        except Exception as e:
            logger.error(
                "[%d/%d] ✗ authorId=%s | deneme %d/3 | HATA: %s",
                index, total, author_id, attempt, e,
            )
            if attempt < 3:
                await asyncio.sleep(2 ** attempt)
            else:
                await state.mark_profile_error(author_id, str(e))
                return False

    return False


# ── Stage 3 Giriş Noktası ─────────────────────────────────────────────────────

async def run_stage3() -> int:
    logger.info("=" * 60)
    logger.info("AŞAMA 3: Profil Kazıma Başlatılıyor...")
    logger.info("=" * 60)

    state = StateManager()
    await state.init_db()

    # Üniversite listesini önceden yükle
    uni_count = len(_load_uni_names())
    logger.info("Üniversite listesi yüklendi: %d adet", uni_count)

    pending_ids = await state.get_pending_academic_ids()

    if not pending_ids:
        logger.info("İşlenecek profil bulunamadı.")
        return 0

    total   = len(pending_ids)
    success = 0
    errors  = 0

    logger.info("Toplam %d profil işlenecek.", total)
    logger.info("-" * 60)

    for i, record in enumerate(pending_ids, 1):
        author_id = record.get("author_id") if isinstance(record, dict) else record

        if not author_id:
            logger.warning("[%d/%d] Geçersiz kayıt atlandı: %s", i, total, record)
            continue

        ok = await process_profile(author_id, state, i, total)
        if ok:
            success += 1
        else:
            errors += 1

        # İlerleme özeti her 100 profilde bir
        if i % 100 == 0:
            logger.info(
                "── Özet [%d/%d]: ✓ %d başarılı | ✗ %d hata ──",
                i, total, success, errors,
            )

        # İstekler arası bekleme
        await asyncio.sleep(0.5)

    logger.info("=" * 60)
    logger.info("AŞAMA 3 TAMAMLANDI | ✓ %d başarılı | ✗ %d hata", success, errors)
    logger.info("=" * 60)
    return success
