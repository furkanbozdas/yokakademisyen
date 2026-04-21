from pathlib import Path


class Paths:
    BASE_DIR   = Path(__file__).parent
    OUTPUT_DIR = BASE_DIR / "output"
    DB_PATH    = BASE_DIR / "state.db"
    CLEAN_CSV  = OUTPUT_DIR / "academics_clean.csv"
    ERRORS_CSV = OUTPUT_DIR / "academics_errors.csv"


class Settings:
    LOG_LEVEL = "INFO"


class ScraperSettings:
    CONCURRENT_REQUESTS = 3
    REQUEST_TIMEOUT     = 45
    MAX_RETRIES         = 6
    BACKOFF_BASE        = 3
    DELAYS = {
        "page":      (0.1, 0.5),
        "uni":       (0.2, 0.6),
        "university":(0.2, 0.6),
        "prof":      (0.2, 0.5),
        "profile":   (0.3, 0.7),
        "burst":     (1.0, 2.0),
    }
    BURST_EVERY = 50


class LoggingConfig:
    LEVEL  = Settings.LOG_LEVEL
    FORMAT = "%(asctime)s | %(levelname)s | %(message)s"
    BLOCK_PHRASES = [
        "Erişim Engellendi",
        "Güvenlik Kontrolü",
        "CAPTCHA",
        "403 Forbidden",
    ]


class Endpoints:
    BASE_URL            = "https://akademik.yok.gov.tr"
    UNIVERSITY_LIST_URL = f"{BASE_URL}/AkademikArama/view/universityListview.jsp"
    ACADEMIC_SEARCH_URL = f"{BASE_URL}/AkademikArama/AkademisyenArama"
    PROFILE_URL         = f"{BASE_URL}/AkademikArama/AkademisyenGorevOgrenimBilgileri"


# Geriye dönük uyumluluk (eski kodlar BASE_URL, UNIVERSITY_LIST_URL kullanıyor)
BASE_URL            = Endpoints.BASE_URL
UNIVERSITY_LIST_URL = Endpoints.UNIVERSITY_LIST_URL
ACADEMIC_SEARCH_URL = Endpoints.ACADEMIC_SEARCH_URL


class Headers:
    USER_AGENTS = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    ]
    BASE_HEADERS = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
    }
