"""
Mevcut veritabanındaki bozuk profilleri yeniden parse eder.

Sorun:
  - 'universite' alanında unvan+isim+üniversite birleşik geliyor:
    "DOÇENTUMUT TÜRKABDULLAH GÜL ÜNİVERSİTESİ"
  - 'ad' / 'soyad' boş

Çözüm:
  - Stage 1'den toplanan 208 üniversite adı listesiyle string içinde
    en uzun eşleşmeyi bulur, öncesini isim olarak ayırır.
"""
import sqlite3
import json
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
from stage3_profiles import extract_unvan, strip_unvan, split_ad_soyad


def load_uni_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT DISTINCT name FROM universities").fetchall()
    names = sorted([r[0].upper().strip() for r in rows if r[0]], key=len, reverse=True)
    return names


def fix_record(data: dict, uni_names: list[str]) -> dict:
    uni_raw = (data.get("universite") or "").strip()
    if not uni_raw:
        return data

    uni_raw_upper = uni_raw.upper()

    # Üniversite adını string içinde ara (en uzun eşleşme önce)
    found_uni = None
    for uni in uni_names:
        if uni in uni_raw_upper:
            found_uni = uni
            break

    if not found_uni:
        # Fallback: regex ile ÜNİVERSİTESİ içeren kısmı bul
        import re
        m = re.search(
            r"([A-ZÇĞİÖŞÜa-zçğışöüÇĞİÖŞÜ\s\-\.]+ÜNİVERSİTESİ)",
            uni_raw, re.IGNORECASE
        )
        if m:
            found_uni = m.group(1).strip().upper()

    if not found_uni:
        return data

    # Üniversite adını düzelt (title case'den koru)
    idx = uni_raw_upper.index(found_uni)
    data["universite"] = uni_raw[idx:idx + len(found_uni)].strip()

    # Üniversiteden önceki kısım: unvan + isim
    before = uni_raw[:idx].strip()
    if not before:
        return data

    # Unvanı çek ve ismi temizle
    unvan = extract_unvan(before)
    if unvan and not data.get("unvan"):
        data["unvan"] = unvan

    clean_name = strip_unvan(before)

    # İsim boş veya varsayılan ise doldur
    current_ad = (data.get("ad") or "").strip()
    if (not current_ad or current_ad in ("Bilinmiyor", "")) and len(clean_name) >= 2:
        ad, soyad = split_ad_soyad(clean_name)
        data["ad"] = ad
        data["soyad"] = soyad

    return data


def main():
    db_path = "state.db"
    if not os.path.exists(db_path):
        print(f"state.db bulunamadı: {db_path}")
        sys.exit(1)

    conn = sqlite3.connect(db_path)
    uni_names = load_uni_names(conn)
    print(f"{len(uni_names)} üniversite adı yüklendi.")

    rows = conn.execute(
        "SELECT author_id, raw_json FROM profiles WHERE status='done'"
    ).fetchall()
    print(f"{len(rows)} profil işlenecek...")

    updated = 0
    for author_id, raw_json in rows:
        data     = json.loads(raw_json)
        fixed    = fix_record(data, uni_names)
        new_json = json.dumps(fixed, ensure_ascii=False)

        if new_json != raw_json:
            conn.execute(
                "UPDATE profiles SET raw_json=? WHERE author_id=?",
                (new_json, author_id),
            )
            updated += 1

    conn.commit()
    conn.close()
    print(f"Tamamlandı. {updated}/{len(rows)} kayıt güncellendi.")


if __name__ == "__main__":
    main()
