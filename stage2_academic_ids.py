"""
Aşama 2 — Akademisyen ID Toplayıcı v6

Sayfalama mekanizması (YÖK'e özel) — Linear Tıklama (Doğrusal Tarama):
- Her sayfa için token'lar yenilenmektedir. 
- Topluca link toplayıp ziyaret etmek yerine (BFS), insan gibi sırayla tıklar:
  Sayfa 1 -> Sayfa 2 linkini bul, tıkla
  Sayfa 2 -> Sayfa 3 linkini bul, tıkla
  ...
  Sayfa 10 -> Sayfa 11 linki YOK. "»" (sonraki) linkini bul, tıkla.
"""
import asyncio
import logging
import math
import re

from bs4 import BeautifulSoup

from config import ACADEMIC_SEARCH_URL, BASE_URL
from http_client import AsyncHTTPClient
from state_manager import StateManager

logger = logging.getLogger(__name__)

AUTHOR_ID_RE = re.compile(r"authorId=([A-F0-9]{16})", re.IGNORECASE)

# YÖK'teki "sonraki pencere" buton metinleri
_NEXT_TEXTS = {"»", ">>", ">", "Sonraki", "Next"}

def parse_author_ids(html: str) -> list[str]:
    """Sayfadaki tüm authorId değerlerini döner."""
    ids: set[str] = set()
    for m in AUTHOR_ID_RE.finditer(html):
        ids.add(m.group(1).upper())
    return list(ids)

def parse_total_records(html: str) -> int:
    """Toplam kayıt sayısını okur."""
    soup = BeautifulSoup(html, "lxml")
    for badge in soup.find_all(class_=re.compile(r"badge|count|total|sonuc", re.I)):
        t = badge.get_text(strip=True)
        if t.isdigit() and int(t) > 10:
            return int(t)
    text = soup.get_text(separator=" ")
    patterns = [
        r"(\d+)\s*sonuç\s*bulundu",
        r"Arama\s*sonucu\s*[:\-]?\s*(\d+)",
        r"toplam\s*[:\-]?\s*(\d+)\s*akademisyen",
        r"(\d+)\s*akademisyen\s*bulundu",
        r"(\d[\d\.]*)\s*kayıt",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return int(m.group(1).replace(".", ""))
    return 0

def find_target_page_url(html: str, target_num: int) -> tuple[str | None, str | None]:
    """
    Belirli bir sayfa numarasının linkini arar. Yoksa '»' ok linkini arar.
    Dönüş: (target_url, arrow_url)
    """
    soup = BeautifulSoup(html, "lxml")
    pagination = soup.find(["ul", "div", "nav"], class_=re.compile(r"pagination", re.I))
    search_scope = pagination if pagination else soup
    
    target_url = None
    arrow_url = None
    
    for a in search_scope.find_all("a", href=True):
        href = a.get("href", "").strip()
        text = a.get_text(strip=True)
        
        if "AramaFiltrele" not in href and "AkademisyenArama" not in href:
            continue
        if "islem=" not in href:
            continue
            
        full_url = href if href.startswith("http") else BASE_URL + href
            
        if text == str(target_num):
            target_url = full_url
        elif text in _NEXT_TEXTS:
            arrow_url = full_url
            
    return target_url, arrow_url

async def scrape_all_pages(
    first_page_html: str,
    first_page_url: str,
    client: AsyncHTTPClient,
    uni_name: str,
    uni_index: int,
    total_unis: int,
    total_records: int,
) -> set[str]:
    all_ids: set[str] = set()
    initial_ids = parse_author_ids(first_page_html)
    all_ids.update(initial_ids)
    
    expected_pages = math.ceil(total_records / 20) if total_records > 0 else "?"
    
    logger.info("  %s — Beklenen sayfa: %s. Doğrusal ('Linear') tarama başlatılıyor...", uni_name, expected_pages)
    
    target_page = 2
    current_html = first_page_html
    prev_url = first_page_url
    
    consecutive_empty = 0
    consecutive_errors = 0
    
    while total_records > 0 and len(all_ids) < total_records:
        if isinstance(expected_pages, int) and target_page > expected_pages + 5:
             logger.warning("  %s — Beklenen sayfa sayısı (%d) aşıldı! Sonsuz döngü koruması aktif. Tarama durduruluyor.", uni_name, expected_pages)
             break

        t_url, a_url = find_target_page_url(current_html, target_page)
        
        url_to_visit = None
        is_arrow = False
        
        if t_url:
            url_to_visit = t_url
        elif a_url:
            url_to_visit = a_url
            is_arrow = True
        else:
            logger.info("  %s — Son sayfaya veya pencereye ulaşıldı. Bitiş.", uni_name)
            break
            
        try:
            action_text = f"» (Sonraki Pencere) -> hedeflenen: {target_page}" if is_arrow else f"Sayfa {target_page}"
            logger.debug("    [%s] Tıklanan link: %s", uni_name, action_text)
            
            resp = await client.get(url_to_visit, referer=prev_url, delay_type="page")
            prev_url = url_to_visit
            current_html = resp.text
            
            ids = parse_author_ids(current_html)
            all_ids.update(ids)
            
            consecutive_errors = 0
            
            if is_arrow:
                # Ok butonuna tıkladığımızda sayfa 11'in açılıp açılmadığını bilmiyoruz (YÖK'te genelde hedef sayfa açılır ama garanti değil).
                # Bu yüzden yeni HTML'de hedef numarayı tekrar ararız. Ama eğer ok bizi bir sonraki ID gruplarına attıysa, all_ids'e yazar.
                # Linear ilerlemeyi bozmamak için ok tuşundan sonraki adımı sayfa artırmadan geçeriz: yeni ekranda hedef sayfayı (örn: 11) buldururuz. 
                # Eğer sayfa 11 zaten açıldıysa HTML içinde 11 linki kalın(active) olacağı için `t_url` bulunamayabilir ve ok tuşu döngüsü olabilir.
                # Bunu engellemek için, all_ids içindeki sayının yeterince büyüyüp büyümediğine bakılır veya basitçe target_page arttırılır.
                # Daha güvenlisi: Ok işaretine tıkladıktan sonra ID sayısı ciddi artmışsa (yeni hocalar gelmişse) zaten o sayfaya geçilmiş demektir.
                if len(ids) > 0:
                     target_page += 1
            else:
                target_page += 1
                
            if len(ids) == 0:
                consecutive_empty += 1
            else:
                consecutive_empty = 0
                
            logger.info(
                "  [%d/%d] %s — Tarama ilerliyor... Hedef:%d/%s | +%d ID | Toplam: %d/%d",
                uni_index, total_unis, uni_name,
                target_page - 1, expected_pages,
                len(ids), len(all_ids), total_records
            )
            
            if consecutive_empty >= 3:
                logger.warning("  %s — 3 kez üst üste boş veri çekildi. Sistem YÖK listesinin sonunu belirledi.", uni_name)
                break
                
        except Exception as e:
            consecutive_errors += 1
            logger.warning("  %s — Sayfa geçişinde hata (%d): %s", uni_name, consecutive_errors, e)
            if consecutive_errors >= 3:
                logger.error("  %s — Çok fazla hata! Tarama durduruldu.", uni_name)
                break
            await asyncio.sleep(2)
            continue
            
    logger.info("  %s — Üniversite Taraması Tamamlandı. ✓ [%d ID toplandı]", uni_name, len(all_ids))
    return all_ids

async def scrape_university(
    university: dict,
    client: AsyncHTTPClient,
    state: StateManager,
    uni_index: int,
    total_unis: int,
) -> int:
    token    = university["token"]
    uni_id   = university["id"]
    uni_name = university["name"]
    start_url = f"{ACADEMIC_SEARCH_URL}?islem={token}"
    referer   = BASE_URL + "/AkademikArama/view/universityListview.jsp"

    logger.info("[%d/%d] ▶ %s", uni_index, total_unis, uni_name)

    try:
        response      = await client.get(start_url, referer=referer, delay_type="university")
        final_url     = str(response.url)
        html_p1       = response.text

        ids_p1         = parse_author_ids(html_p1)
        total_records  = parse_total_records(html_p1)
        expected_pages = math.ceil(total_records / 20) if total_records > 0 else "?"

        logger.info(
            "  [%d/%d] %s — Sayfa 1/ %s | %d ID | Toplam kayıt: %d",
            uni_index, total_unis, uni_name,
            expected_pages, len(ids_p1), total_records,
        )

        all_ids: set[str] = set()

        if total_records > 20:
            more_ids = await scrape_all_pages(
                first_page_html=html_p1,
                first_page_url=final_url,
                client=client,
                uni_name=uni_name,
                uni_index=uni_index,
                total_unis=total_unis,
                total_records=total_records,
            )
            all_ids.update(more_ids)
        else:
            all_ids.update(ids_p1)

        saved = await state.save_academic_ids(list(all_ids), uni_id)
        await state.mark_university_done(token, total_ids=len(all_ids))

        logger.info(
            "[%d/%d] ✓ %s | %d/%d kayıt DB'ye kaydedildi.",
            uni_index, total_unis, uni_name,
            saved, total_records,
        )
        return len(all_ids)

    except SystemExit:
        raise
    except Exception as e:
        logger.error("[%d/%d] ✗ %s — HATA: %s", uni_index, total_unis, uni_name, e)
        await state.mark_university_error(token, str(e))
        return 0

async def run_stage2() -> int:
    logger.info("=" * 60)
    logger.info("AŞAMA 2: Akademisyen ID Toplama")
    logger.info("=" * 60)

    state = StateManager()
    await state.init_db()

    pending = await state.get_pending_universities()

    if not pending:
        stats = await state.get_stats()
        total = sum(stats.get("academic_ids", {}).values())
        logger.info("Bekleyen üniversite yok. Toplam %d ID kayıtlı.", total)
        return total

    total_unis = len(pending)
    total_ids  = 0

    logger.info("%d üniversite işlenecek (alfabetik sırayla).", total_unis)
    logger.info("-" * 60)

    async with AsyncHTTPClient() as client:
        for i, university in enumerate(pending, 1):
            count = await scrape_university(
                university=university,
                client=client,
                state=state,
                uni_index=i,
                total_unis=total_unis,
            )
            total_ids += count

            stats       = await state.get_stats()
            uni_done    = stats.get("universities", {}).get("done", 0)
            uni_pending = stats.get("universities", {}).get("pending", 0)
            acid_total  = sum(stats.get("academic_ids", {}).values())

            logger.info(
                "Genel: %d/%d üniversite tamamlandı | Toplam ID: %d",
                uni_done, uni_done + uni_pending, acid_total,
            )
            logger.info("-" * 60)

    logger.info("=" * 60)
    logger.info("AŞAMA 2 TAMAMLANDI | Toplam ID: %d", total_ids)
    logger.info("=" * 60)
    return total_ids