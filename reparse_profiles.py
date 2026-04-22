"""
Mevcut veritabanındaki profilleri yeniden parse eder (v5).

Ham JSON alanlarını doğrudan düzeltir:
  - Sayı+isim karışımı: "444960NESLİHAN" -> araştırmacı_id=444960, ad=NESLİHAN
  - Parantez+isim: "(Unvan:Doçent)ELİF" -> unvan=DOÇENT, ad=ELİF
  - Üniversite+isim bitişik: "DOÇENTUMUT TÜRKABDULLAH GÜL ÜNİVERSİTESİ"
  - Ceviz cache kurbanları: ad="AYDIN EMRE" -> pending'e al
"""
import sqlite3
import json
import re
import sys
import os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.db")

# ── Unvan ve isim temizleme ───────────────────────────────────────────────────
UNVAN_PATTERNS = [
    "PROF. DR.", "DOÇ. DR.", "DR. ÖĞR. ÜYESİ", "DOKTOR ÖĞRETİM ÜYESİ",
    "ÖĞR. GÖR. DR.", "ARAŞTIRMA GÖREVLİSİ DR.", "ARAŞTIRMA GÖREVLİSİ",
    "ÖĞRETİM GÖREVLİSİ", "ÖĞR. GÖR.", "PROFESÖR", "DOÇENT", "UZMAN", "DR.",
]
PAREN_UNVAN_MAP = {
    "UNVAN:PROFESÖR": "PROFESÖR", "UNVAN:DOÇENT": "DOÇENT",
    "UNVAN:DR.": "DR.", "UNVAN:PROF.DR.": "PROFESÖR DR.", "UNVAN:DOÇ.DR.": "DOÇENT DR.",
}

def _extract_unvan(text: str):
    t = text.upper()
    for p in UNVAN_PATTERNS:
        if p in t:
            return p
    return None

def _strip_unvan(text: str) -> str:
    t_upper = text.upper()
    for p in UNVAN_PATTERNS:
        if t_upper.startswith(p):
            return text[len(p):].strip()
    for p in UNVAN_PATTERNS:
        idx = t_upper.find(p)
        if idx != -1:
            return (text[:idx] + text[idx+len(p):]).strip()
    return text.strip()

def _split(name: str):
    parts = name.strip().split()
    if not parts: return "", ""
    if len(parts) == 1: return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]

def clean_name(raw: str):
    """Kirli isim stringini temizler. (ad, soyad, unvan) döner."""
    if not raw: return "", "", None
    text = raw.strip()
    found_unvan = None
    # Baştaki araştırmacı ID
    m = re.match(r"^(\d+)", text)
    if m:
        text = text[m.end():].strip()
    # Parantez içleri
    for paren in re.findall(r"\([^)]*\)", text):
        inner = paren.strip("()").upper().replace(" ", "")
        for key, val in PAREN_UNVAN_MAP.items():
            if key in inner:
                found_unvan = val
                break
        text = text.replace(paren, "").strip()
    # Standart unvan
    u = _extract_unvan(text)
    if u:
        if not found_unvan: found_unvan = u
        text = _strip_unvan(text)
    text = text.strip()
    if len(text) < 2: return "", "", found_unvan
    ad, soyad = _split(text)
    return ad, soyad, found_unvan


def load_uni_names(conn):
    rows = conn.execute("SELECT DISTINCT name FROM universities").fetchall()
    return sorted([r[0].upper().strip() for r in rows if r[0]], key=len, reverse=True)


def find_uni_in_text(text: str, uni_names: list):
    t_upper = text.upper()
    for uni in uni_names:
        idx = t_upper.find(uni)
        if idx != -1:
            return text[idx:idx+len(uni)].strip(), text[:idx].strip()
    m = re.search(r"([A-ZÇĞİÖŞÜa-zçğışöüÇĞİÖŞÜ\s\-\.]+?ÜNİVERSİTESİ)", text, re.I)
    if m:
        return m.group(1).strip(), text[:m.start()].strip()
    return None, text


def fix_record(data: dict, uni_names: list) -> dict:
    # 1. Üniversite alanındaki bitişik isim+üniversite
    uni_raw = (data.get("universite") or "").strip()
    if uni_raw:
        uni, before = find_uni_in_text(uni_raw, uni_names)
        if uni:
            data["universite"] = uni
            current_ad = (data.get("ad") or "").strip()
            if (not current_ad or current_ad in ("Bilinmiyor", "AYDIN EMRE")) and before:
                ad, soyad, unvan = clean_name(before)
                if len(ad) >= 2:
                    data["ad"] = ad
                    data["soyad"] = soyad
                    if not data.get("unvan") and unvan:
                        data["unvan"] = unvan

    # 2. Ad alanındaki sayı/parantez kalıntısı
    current_ad = (data.get("ad") or "").strip()
    if current_ad and (re.match(r"^\d", current_ad) or "(" in current_ad):
        combined = current_ad + " " + (data.get("soyad") or "")
        ad, soyad, unvan = clean_name(combined.strip())
        if len(ad) >= 2:
            data["ad"] = ad
            data["soyad"] = soyad
            if not data.get("unvan") and unvan:
                data["unvan"] = unvan

    return data


def main():
    if not os.path.exists(DB_PATH):
        print(f"state.db bulunamadı: {DB_PATH}")
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    uni_names = load_uni_names(conn)
    print(f"{len(uni_names)} üniversite adı yüklendi.")

    rows = conn.execute(
        "SELECT author_id, raw_json FROM profiles WHERE status='done'"
    ).fetchall()
    print(f"{len(rows)} profil işlenecek...")

    updated = 0
    reset_pending = 0
    for author_id, raw_json in rows:
        data = json.loads(raw_json)

        # Ceviz cache kurbanlarını pending'e al
        if (data.get("ad") or "").strip() in ("AYDIN EMRE", ""):
            conn.execute("DELETE FROM profiles WHERE author_id=?", (author_id,))
            conn.execute("UPDATE academic_ids SET status='pending' WHERE author_id=?", (author_id,))
            reset_pending += 1
            continue

        fixed = fix_record(data, uni_names)
        new_json = json.dumps(fixed, ensure_ascii=False)
        if new_json != raw_json:
            conn.execute("UPDATE profiles SET raw_json=? WHERE author_id=?", (new_json, author_id))
            updated += 1

    conn.commit()
    conn.close()
    print(f"Güncellendi: {updated} | Pending'e alındı (cache kurbanı): {reset_pending}")


if __name__ == "__main__":
    main()
