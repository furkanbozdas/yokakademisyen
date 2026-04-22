"""
Aşama 3 — Profil Kazıyıcı (v5)

viewAuthor.jsp gerçek HTML yapısı:
  - <meta name="author"> = SİSTEM YÖNETİCİSİ (KULLANMA)
  - <tr id="authorInfo_ARID"> > td[1]'in get_text() satırları:
      [0] UNVAN
      [1] AD SOYAD
      [2] link_text (atla)
      [3] ÜNİV/FAK/BÖLÜM/ANABİLİM/
      [4] Temel Alan (label)
      [5] Ana Bilim Dalı (label)
      [6] Çalışma alanları (virgüllü)
      [7] email
  - td[0] > span#spid = araştırmacı_id
  - td[2] > span#spid2 = author_id doğrulama
  - span.greenOrcid = ORCID + araştırmacı_id yedek

  lxml parser <h4>İSİM<h4> ifadesini nested <h4> yapıyor,
  bu nedenle td.get_text(separator='\n') ile satır satır çözmek
  en güvenilir yöntemdir.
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
ARID_TEXT_RE = re.compile(r"Araştırmacı\s*ID\s*[:\-]?\s*(\d+)", re.I)

# Bilinen unvanlar (uzundan kısaya)
UNVANLAR = [
    "PROFESÖR DR.", "DOÇENT DR.", "DR. ÖĞR. ÜYESİ",
    "DOKTOR ÖĞRETİM ÜYESİ", "ARAŞTIRMA GÖREVLİSİ DR.",
    "ÖĞR. GÖR. DR.", "ARAŞTIRMA GÖREVLİSİ", "ÖĞRETİM GÖREVLİSİ",
    "ÖĞR. GÖR.", "PROFESÖR", "DOÇENT", "UZMAN", "DR.",
    # Tam Türkçe yazılışlar da gelebilir
    "PROF. DR.", "DOÇ. DR.",
]

# Üniversite listesi cache
_UNI_NAMES: list[str] = []


def _load_uni_names() -> list[str]:
    global _UNI_NAMES
    if _UNI_NAMES:
        return _UNI_NAMES
    try:
        conn = sqlite3.connect(str(Paths.DB_PATH))
        rows = conn.execute("SELECT DISTINCT name FROM universities").fetchall()
        conn.close()
        _UNI_NAMES = sorted(
            [r[0].upper().strip() for r in rows if r[0]],
            key=len, reverse=True,
        )
    except Exception as e:
        logger.warning("Üniversite listesi yüklenemedi: %s", e)
    return _UNI_NAMES


def _is_unvan(text: str) -> bool:
    t = text.upper().strip()
    return any(t == u or t.startswith(u) for u in UNVANLAR)


def _is_link_noise(text: str) -> bool:
    """Navigasyon/buton artıklarını filtrele."""
    noise = {
        "listeme ekle", "toggle navigation", "anasayfa", "türkçe", "english",
        "kişisel bilgiler", "kitaplar", "makaleler", "bildiriler", "projeler",
        "dersler", "yönetilen tezler", "ödüller", "patentler", "üyelikler",
        "sanatsal faaliyetler", "idari görevler", "üniversite dışı deneyim",
        "birlikte çalıştığı kişiler", "akademik görevler", "öğrenim bilgisi",
        "son güncelleme",
    }
    t = text.lower().strip()
    return t in noise or len(t) <= 1


def _parse_uni_chain(text: str) -> dict:
    """
    'ÜNİV/FAK/BÖLÜM/ANABİLİM DALI/' formatını ayrıştırır.
    """
    result = {"universite": None, "fakulte": None, "bolum": None, "anabilim_dali": None}
    parts = [p.strip() for p in text.split("/") if p.strip()]
    for part in parts:
        pu = part.upper()
        if "ÜNİVERSİTESİ" in pu and not result["universite"]:
            result["universite"] = part
        elif any(k in pu for k in ["FAKÜLTESİ", "YÜKSEKOKULU", "ENSTİTÜSÜ"]) and not result["fakulte"]:
            result["fakulte"] = part
        elif any(k in pu for k in ["BÖLÜMÜ", "BÖLÜM"]) and not result["bolum"]:
            result["bolum"] = part
        elif "ANABİLİM" in pu and not result["anabilim_dali"]:
            result["anabilim_dali"] = part
    return result


def parse_profile(html: str, author_id: str) -> dict:
    """
    viewAuthor.jsp'den profil parse eder.
    Strateji: td[1].get_text() satırlarını sırayla oku.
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

    # ── 1. ORCID — .greenOrcid (sayfanın her yerine bakılır) ─────────────────
    orcid_span = soup.find("span", class_="greenOrcid")
    if orcid_span:
        orcid_text = orcid_span.get_text()
        m = ORCID_RE.search(orcid_text)
        if m:
            result["orcid_raw"] = m.group(0)
        m2 = ARID_TEXT_RE.search(orcid_text)
        if m2:
            result["arastirmaci_id"] = m2.group(1)

    # ── 2. authorInfo_ tr'si bulunuyor mu? ───────────────────────────────────
    author_tr = soup.find("tr", id=re.compile(r"^authorInfo_"))

    if not author_tr:
        # Yedek: eski yöntem (sayfanın tam metni)
        logger.debug("authorInfo_ tr bulunamadı, yedek parse deneniyor. authorId=%s", author_id)
        _fallback_parse(soup, result)
        return result

    tds = author_tr.find_all("td", recursive=False)
    if len(tds) < 2:
        _fallback_parse(soup, result)
        return result

    # ── 3. Araştırmacı ID — td[0] > span#spid ────────────────────────────────
    if not result["arastirmaci_id"]:
        spid = tds[0].find("span", id="spid")
        if spid:
            result["arastirmaci_id"] = spid.get_text(strip=True) or None

    # ── 4. Bilgi td'sini satır satır oku ─────────────────────────────────────
    td_info = tds[1]

    # Email: <a href="mailto:"> — tag'dan kesin al
    email_a = td_info.find("a", href=re.compile(r"^mailto:", re.I))
    if email_a:
        result["email_raw"] = email_a.get_text(strip=True)

    # Label'lar: temel alan + ana bilim dalı
    labels = td_info.find_all("span", class_="label")
    label_texts = [lb.get_text(strip=True) for lb in labels if lb.get_text(strip=True)]
    if label_texts:
        result["temel_alan"] = label_texts[0]
        if len(label_texts) >= 2:
            result["ana_bilim_dallari"] = "; ".join(label_texts[1:])

    # td[1]'in tüm metnini satır satır al
    # separator='\n' ile her tag arası yeni satır
    raw_text = td_info.get_text(separator="\n", strip=True)
    lines = [l.strip() for l in raw_text.split("\n") if l.strip()]

    # Satırları sırayla işle
    # Beklenen sıra: UNVAN, AD SOYAD, (gürültü), ÜNİV/FAK/..., (label metinleri), çalışma alanları, email
    name_assigned = False

    for line in lines:
        if not line:
            continue

        # Gürültüyü atla
        if _is_link_noise(line):
            continue

        # Email satırı - zaten tag'dan aldık, atla
        if "@" in line or "[at]" in line:
            if not result["email_raw"]:
                m = EMAIL_RE.search(line)
                if m:
                    result["email_raw"] = m.group(0)
            continue

        # Kurumsal hiyerarşi: / içeriyor ve ÜNİVERSİTESİ var
        if "/" in line and "ÜNİVERSİTESİ" in line.upper():
            if not result["universite"]:
                chain = _parse_uni_chain(line)
                result.update({k: v for k, v in chain.items() if v and not result.get(k)})
            continue

        # Label metinleri - zaten tag'dan aldık, atla
        if result["temel_alan"] and line == result["temel_alan"]:
            continue
        if result["ana_bilim_dallari"] and line in result["ana_bilim_dallari"]:
            continue

        # Unvan
        if not result["unvan"] and _is_unvan(line):
            result["unvan"] = line.strip()
            continue

        # Çalışma alanları: virgüllü uzun metin
        if (
            not result["calisma_alanlari"]
            and "," in line
            and len(line) > 15
            and "ÜNİVERSİTESİ" not in line.upper()
            and not _is_unvan(line)
            and name_assigned
        ):
            result["calisma_alanlari"] = line
            continue

        # ORCID satırı
        if not result["orcid_raw"] and ORCID_RE.search(line):
            m = ORCID_RE.search(line)
            if m:
                result["orcid_raw"] = m.group(0)
            continue

        # İsim: üniversite değil, unvan değil, gürültü değil, kısa-orta uzunluk
        if (
            not name_assigned
            and not result["unvan"] is None  # unvan geldikten sonra bekle
            and not _is_unvan(line)
            and "ÜNİVERSİTESİ" not in line.upper()
            and "/" not in line
            and len(line) >= 3
            and re.match(r"^[A-ZÇĞİÖŞÜa-zçğışöüÇĞİÖŞÜ\s\-\.]+$", line)
        ):
            parts = line.split()
            if len(parts) >= 2:
                result["ad"]    = " ".join(parts[:-1])
                result["soyad"] = parts[-1]
                name_assigned = True
            elif len(parts) == 1:
                result["ad"]    = parts[0]
                result["soyad"] = ""
                name_assigned = True

    return result


def _fallback_parse(soup: BeautifulSoup, result: dict) -> None:
    """authorInfo_ tr yoksa yedek parse."""
    for el in soup(["nav", "header", "footer", "script", "style", "noscript"]):
        el.decompose()

    content = soup.select_one(".col-lg-10") or soup.find("body") or soup
    text = content.get_text(separator="\n", strip=True)
    lines = [l.strip() for l in text.split("\n") if l.strip()]

    for line in lines:
        if not result["orcid_raw"]:
            m = ORCID_RE.search(line)
            if m:
                result["orcid_raw"] = m.group(0)
        if not result["email_raw"]:
            m = EMAIL_RE.search(line)
            if m:
                result["email_raw"] = m.group(0)
        if not result["universite"] and "/" in line and "ÜNİVERSİTESİ" in line.upper():
            chain = _parse_uni_chain(line)
            result.update({k: v for k, v in chain.items() if v and not result.get(k)})


# ── Profil işleyici ───────────────────────────────────────────────────────────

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
            email = profile_data.get("email_raw") or ""
            orcid = profile_data.get("orcid_raw") or ""
            logger.info(
                "[%d/%d] ✓ %s %s | %s%s%s",
                index, total, ad, soyad, uni,
                f" | {email}" if email else "",
                f" | {orcid}" if orcid else "",
            )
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


async def run_stage3() -> int:
    logger.info("=" * 60)
    logger.info("AŞAMA 3: Profil Kazıma Başlatılıyor...")
    logger.info("=" * 60)

    state = StateManager()
    await state.init_db()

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
            continue

        ok = await process_profile(author_id, state, i, total)
        if ok:
            success += 1
        else:
            errors += 1

        if i % 100 == 0:
            logger.info("── Özet [%d/%d]: ✓ %d | ✗ %d ──", i, total, success, errors)

        await asyncio.sleep(0.5)

    logger.info("=" * 60)
    logger.info("AŞAMA 3 TAMAMLANDI | ✓ %d başarılı | ✗ %d hata", success, errors)
    logger.info("=" * 60)
    return success
