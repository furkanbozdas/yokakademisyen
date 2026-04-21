"""
Aşama 1 — Üniversite Token Toplayıcı
universityListview.jsp sayfasından 208 üniversiteyi alfabetik sırayla kaydeder.
"""
import logging
import re

from bs4 import BeautifulSoup

from config import BASE_URL, UNIVERSITY_LIST_URL
from http_client import AsyncHTTPClient
from state_manager import StateManager

logger = logging.getLogger(__name__)


def parse_universities(html: str) -> list[dict]:
    """
    universityListview.jsp'deki üniversite linklerini parse eder.

    Hedef tag örneği:
      <a href="/AkademikArama/AkademisyenArama?islem=TOKEN">ÜNİVERSİTE ADI</a>

    Rektör linkleri hariç tutulur:
      href içinde 'GorevOgrenimBilgileri' veya 'direct' geçiyorsa atla.
    """
    soup = BeautifulSoup(html, "lxml")
    universities = []
    seen_tokens: set[str] = set()

    for tag in soup.find_all("a", href=True):
        href: str = tag.get("href", "")

        if "AkademisyenArama" not in href:
            continue
        if "islem=" not in href:
            continue
        if "GorevOgrenimBilgileri" in href or "direct" in href:
            continue

        match = re.search(r"islem=([^&\s\"']+)", href)
        if not match:
            continue

        token = match.group(1).strip()
        name  = tag.get_text(strip=True)

        if not token or not name or len(name) < 3:
            continue
        if token in seen_tokens:
            continue

        seen_tokens.add(token)
        universities.append({"name": name, "token": token})

    # Alfabetik sırala
    universities.sort(key=lambda x: x["name"])
    return universities


async def run_stage1() -> int:
    logger.info("=" * 60)
    logger.info("AŞAMA 1: Üniversite Token Toplama")
    logger.info("=" * 60)

    state = StateManager()
    await state.init_db()

    stats = await state.get_stats()
    done_count = stats.get("universities", {}).get("done", 0)
    if done_count >= 100:
        logger.info("Aşama 1 zaten tamamlanmış (%d üniversite). Atlanıyor.", done_count)
        return done_count

    async with AsyncHTTPClient() as client:
        logger.info("Üniversite listesi indiriliyor...")
        response = await client.get(UNIVERSITY_LIST_URL, referer=BASE_URL)
        html = response.text

    universities = parse_universities(html)
    logger.info("%d üniversite bulundu.", len(universities))

    if len(universities) < 50:
        logger.error(
            "Çok az üniversite bulundu (%d)! HTML yapısı değişmiş olabilir.",
            len(universities),
        )
        # İlk 500 karakteri logla
        logger.debug("HTML başlangıcı: %s", html[:500])

    saved = await state.save_universities(universities)

    # Tümünü done yap (token'lar stage2'de kullanılacak, pending kalmalı)
    # NOT: save_universities 'pending' olarak kaydeder, stage2 bunları okur.
    logger.info("Aşama 1 tamamlandı. %d üniversite kaydedildi.", len(universities))

    # İlk 10 üniversiteyi listele
    for i, u in enumerate(universities[:10], 1):
        logger.info("  %d. %s", i, u["name"])
    if len(universities) > 10:
        logger.info("  ... ve %d tane daha", len(universities) - 10)

    return len(universities)