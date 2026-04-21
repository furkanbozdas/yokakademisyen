import re
from typing import Optional
from pydantic import BaseModel, field_validator


class AcademicRaw(BaseModel):
    model_config = {"str_strip_whitespace": True, "coerce_numbers_to_str": True}

    @field_validator("ad", "soyad", "universite", "bolum", "fakulte", mode="before")
    @classmethod
    def clean_dirty_text(cls, v):
        if not v:
            return None
        dirty_patterns = [
            "Toggle navigation", "Anasayfa", "Türkçe", "English",
            "Akademik Görevler; Öğrenim Bilgisi", "Akademik Görevler",
            "Öğrenim Bilgisi", "Akademisyenler",
        ]
        cleaned = str(v)
        for pattern in dirty_patterns:
            cleaned = cleaned.replace(pattern, "")
        return cleaned.strip() or None

    author_id:           Optional[str] = None
    ad:                  Optional[str] = None
    soyad:               Optional[str] = None
    unvan:               Optional[str] = None
    universite:          Optional[str] = None
    fakulte:             Optional[str] = None
    bolum:               Optional[str] = None
    anabilim_dali:       Optional[str] = None
    email_raw:           Optional[str] = None
    orcid_raw:           Optional[str] = None
    arastirmaci_id:      Optional[str] = None
    temel_alan:          Optional[str] = None
    ana_bilim_dallari:   Optional[str] = None
    calisma_alanlari:    Optional[str] = None


class AcademicClean(BaseModel):
    model_config = {"str_strip_whitespace": True}

    author_id:           str
    ad:                  str
    soyad:               str
    unvan:               Optional[str] = None
    universite:          Optional[str] = None
    fakulte:             Optional[str] = None
    bolum:               Optional[str] = None
    anabilim_dali:       Optional[str] = None
    email:               Optional[str] = None
    orcid:               Optional[str] = None
    arastirmaci_id:      Optional[str] = None
    temel_alan:          Optional[str] = None
    ana_bilim_dallari:   Optional[str] = None
    calisma_alanlari:    Optional[str] = None

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, v):
        if not v:
            return None
        cleaned = str(v).replace("[at]", "@").strip().lower()
        return cleaned if "@" in cleaned else None

    @field_validator("orcid", mode="before")
    @classmethod
    def clean_orcid(cls, v):
        if not v:
            return None
        m = re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", str(v))
        return m.group(0) if m else None

    @field_validator("ad", "soyad", mode="before")
    @classmethod
    def clean_name(cls, v):
        if not v or len(str(v).strip()) < 2:
            return "Bilinmiyor"
        return str(v).strip().title()

    @field_validator("arastirmaci_id", mode="before")
    @classmethod
    def clean_id(cls, v):
        if not v:
            return None
        s = str(v).strip()
        return s if s.isdigit() else None


class ValidationReport(BaseModel):
    valid_count:   int = 0
    invalid_count: int = 0
    error_details: list[dict] = []

    def add_error(self, author_id: str, field: str, reason: str):
        self.error_details.append({"author_id": author_id, "field": field, "reason": reason})
        self.invalid_count += 1

    def add_valid(self):
        self.valid_count += 1

    @property
    def total(self) -> int:
        return self.valid_count + self.invalid_count

    @property
    def success_rate(self) -> float:
        return round((self.valid_count / self.total) * 100, 2) if self.total else 0.0
