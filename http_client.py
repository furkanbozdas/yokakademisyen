"""
YÖK Akademik Scraper — Async HTTP Client (v4)

Session Cache Bug — Kesin Çözüm:
  YÖK'ün viewAuthor.jsp sayfası tamamen server-side session bazlı.
  URL'de authorId parametresi YOK. Sunucu, hangi profili göstereceğini
  JSESSIONID cookie'sinden anlıyor.

  YANLIŞ yaklaşım (v3):
    1. Yeni client aç
    2. Handshake yap (/AkademikArama/ -> 200)  ← SORUN BURASI
    3. Profil iste -> 302 -> viewAuthor.jsp
    Handshake, YÖK sunucusunda boş bir session açıyor ve sunucu
    bu session'a "son profil = default (Aydın Emre Ceviz)" koyuyor.
    Sonra profil isteği gelince session zaten kirlenmiş oluyor.

  DOĞRU yaklaşım (v4):
    1. Yeni client aç (handshake YOK)
    2. Direkt profil isteği at -> 302 döner + JSESSIONID cookie set edilir
    3. Aynı client, 302'yi takip eder -> viewAuthor.jsp
    JSESSIONID bu sefer sadece profil isteğiyle oluştu, doğru profil yüklü.
"""
import asyncio
import logging
import random
import sys
from typing import Literal, Optional, Any, Dict

import httpx

from config import Endpoints, ScraperSettings, LoggingConfig, Headers

logger = logging.getLogger(__name__)

DelayType = Literal["page", "university", "profile"]


def _build_headers(referer: Optional[str] = None) -> dict:
    return {
        "User-Agent": random.choice(Headers.USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Referer": referer or f"{Endpoints.BASE_URL}/AkademikArama/",
    }


async def fetch_profile_isolated(author_id: str, referer: str) -> httpx.Response:
    """
    Her çağrıda SIFIRDAN yeni AsyncClient açar.
    KRİTİK: Handshake YAPILMAZ. Direkt profil isteği ile session başlatılır.
    Bu şekilde JSESSIONID sadece bu profil için oluşur.
    """
    url = Endpoints.PROFILE_URL
    params = {"islem": "direct", "authorId": author_id}
    headers = _build_headers(referer)

    async with httpx.AsyncClient(
        follow_redirects=True,   # 302 -> viewAuthor.jsp otomatik takip
        http2=False,
        timeout=httpx.Timeout(ScraperSettings.REQUEST_TIMEOUT),
        limits=httpx.Limits(max_connections=3, max_keepalive_connections=1),
    ) as client:
        # ÖNEMLİ: Handshake YOK. Direkt profile git.
        # İlk istek -> 302 + JSESSIONID set edilir -> viewAuthor.jsp
        response = await client.get(url, params=params, headers=headers)

        # Block kontrolü
        text_lower = response.text.lower()
        for phrase in LoggingConfig.BLOCK_PHRASES:
            if phrase.lower() in text_lower:
                logger.critical("!!! YÖK TARAFINDAN ENGELLENDİN !!! authorId: %s", author_id)
                sys.exit(1)

        return response


class AsyncHTTPClient:
    """Stage 1 ve Stage 2 için kalıcı session."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._request_count = 0

    async def __aenter__(self) -> "AsyncHTTPClient":
        await self._init_client()
        await self._handshake()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    async def _init_client(self) -> None:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                follow_redirects=False,
                timeout=httpx.Timeout(ScraperSettings.REQUEST_TIMEOUT),
                http2=False,
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            )

    async def _handshake(self) -> None:
        try:
            logger.info("Oturum başlatılıyor (handshake)...")
            await self._client.get(
                f"{Endpoints.BASE_URL}/AkademikArama/",
                headers=_build_headers(),
            )
            await asyncio.sleep(random.uniform(1.0, 2.0))
        except Exception as e:
            logger.warning("Handshake sırasında hata: %s", e)

    def _check_block(self, text: str, url: str) -> None:
        for phrase in LoggingConfig.BLOCK_PHRASES:
            if phrase.lower() in text.lower():
                logger.critical("!!! YÖK TARAFINDAN ENGELLENDİN !!! URL: %s", url)
                sys.exit(1)

    async def get(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        referer: Optional[str] = None,
        delay_type: DelayType = "page",
    ) -> httpx.Response:
        self._request_count += 1
        delay_range = ScraperSettings.DELAYS.get(delay_type, ScraperSettings.DELAYS["page"])
        await asyncio.sleep(random.uniform(*delay_range))

        for attempt in range(1, ScraperSettings.MAX_RETRIES + 1):
            try:
                headers = _build_headers(referer)
                response = await self._client.get(url, params=params, headers=headers)

                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    if location:
                        location_url = str(response.url.join(location))
                        if location_url.startswith("http://"):
                            location_url = location_url.replace("http://", "https://")
                        response = await self._client.get(location_url, headers=headers)

                self._check_block(response.text, url)

                if response.status_code >= 400:
                    wait = ScraperSettings.BACKOFF_BASE ** attempt
                    logger.warning("HTTP %d — %d. deneme, %.0fs bekleniyor", response.status_code, attempt, wait)
                    await asyncio.sleep(wait)
                    continue

                return response

            except Exception as e:
                logger.error("Hata: %s", e)
                if attempt == ScraperSettings.MAX_RETRIES:
                    raise
                await asyncio.sleep(2 ** attempt)

        raise httpx.HTTPError(f"Max retry aşıldı: {url}")

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
