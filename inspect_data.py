"""
inspect_data.py — Çekilen verideki e-posta, ORCID ve diğer alanları inceler.

Kullanım:
  python inspect_data.py             # Özet istatistikler
  python inspect_data.py email       # E-posta listesi
  python inspect_data.py orcid       # ORCID listesi
  python inspect_data.py search Ali  # İsme göre arama
  python inspect_data.py export      # CSV'ye aktar
"""
import sqlite3
import json
import sys
import csv
import os
from pathlib import Path

DB_PATH = Path(__file__).parent / "state.db"


def get_profiles(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT author_id, raw_json FROM profiles WHERE status='done'"
    ).fetchall()
    return [json.loads(r[1]) for r in rows]


def cmd_summary(profiles: list[dict]) -> None:
    n = len(profiles)
    if n == 0:
        print("Henüz kazınmış profil yok.")
        return

    fields = {
        "ad + soyad (tam isim)": lambda d: d.get("ad") and d.get("soyad"),
        "unvan":                 lambda d: d.get("unvan"),
        "universite":            lambda d: d.get("universite"),
        "fakulte":               lambda d: d.get("fakulte"),
        "bolum":                 lambda d: d.get("bolum"),
        "anabilim_dali":         lambda d: d.get("anabilim_dali"),
        "e-posta":               lambda d: d.get("email_raw"),
        "ORCID":                 lambda d: d.get("orcid_raw"),
        "araştırmacı ID":        lambda d: d.get("arastirmaci_id"),
        "temel alan":            lambda d: d.get("temel_alan"),
    }

    print("=" * 55)
    print(f"  YÖK Akademik — Veri Özeti ({n} profil)")
    print("=" * 55)
    for label, fn in fields.items():
        count = sum(1 for d in profiles if fn(d))
        pct   = count / n * 100
        bar   = "█" * int(pct / 5)
        print(f"  {label:25s}: {count:5d}/{n}  {pct:5.1f}%  {bar}")
    print()

    # Üniversite dağılımı
    from collections import Counter
    uni_dist = Counter(d.get("universite", "?") for d in profiles)
    print("  En çok profil olan üniversiteler:")
    for uni, cnt in uni_dist.most_common(5):
        print(f"    {cnt:4d}  {uni}")
    print()

    # Pending uyarısı
    conn2 = sqlite3.connect(str(DB_PATH))
    pending = conn2.execute(
        "SELECT COUNT(*) FROM academic_ids WHERE status='pending'"
    ).fetchone()[0]
    done_p = conn2.execute(
        "SELECT COUNT(*) FROM profiles WHERE status='done'"
    ).fetchone()[0]
    errors = conn2.execute(
        "SELECT COUNT(*) FROM profiles WHERE status='error'"
    ).fetchone()[0]
    conn2.close()

    print(f"  Profil durumu  → done: {done_p:,}  hata: {errors:,}  bekleyen: {pending:,}")
    if pending > 0:
        print(f"  ⚠  Henüz {pending:,} profil kazınmadı. 'python main.py stage3' ile devam et.")
    print("=" * 55)


def cmd_email(profiles: list[dict]) -> None:
    print(f"{'#':<5} {'E-posta':<45} {'Ad Soyad':<30} {'Üniversite'}")
    print("-" * 130)
    found = 0
    for i, d in enumerate(profiles, 1):
        email = d.get("email_raw")
        if not email:
            continue
        found += 1
        ad    = (d.get("ad") or "") + " " + (d.get("soyad") or "")
        uni   = d.get("universite") or "-"
        print(f"{found:<5} {email:<45} {ad.strip():<30} {uni}")
    print()
    print(f"Toplam e-posta: {found} / {len(profiles)} profil")


def cmd_orcid(profiles: list[dict]) -> None:
    print(f"{'#':<5} {'ORCID':<22} {'Ad Soyad':<30} {'Üniversite'}")
    print("-" * 100)
    found = 0
    for i, d in enumerate(profiles, 1):
        orcid = d.get("orcid_raw")
        if not orcid:
            continue
        found += 1
        ad  = (d.get("ad") or "") + " " + (d.get("soyad") or "")
        uni = d.get("universite") or "-"
        print(f"{found:<5} {orcid:<22} {ad.strip():<30} {uni}")
    print()
    print(f"Toplam ORCID: {found} / {len(profiles)} profil")


def cmd_search(profiles: list[dict], query: str) -> None:
    q = query.upper()
    results = []
    for d in profiles:
        haystack = " ".join(str(v) for v in d.values() if v).upper()
        if q in haystack:
            results.append(d)

    print(f"'{query}' için {len(results)} sonuç bulundu:\n")
    for d in results:
        ad     = (d.get("ad") or "?") + " " + (d.get("soyad") or "?")
        unvan  = d.get("unvan") or "-"
        uni    = d.get("universite") or "-"
        bolum  = d.get("bolum") or "-"
        email  = d.get("email_raw") or "-"
        orcid  = d.get("orcid_raw") or "-"
        arid   = d.get("arastirmaci_id") or "-"
        print(f"  İsim       : {ad.strip()}")
        print(f"  Unvan      : {unvan}")
        print(f"  Üniversite : {uni}")
        print(f"  Bölüm      : {bolum}")
        print(f"  E-posta    : {email}")
        print(f"  ORCID      : {orcid}")
        print(f"  Araş. ID   : {arid}")
        print()


def cmd_export(profiles: list[dict]) -> None:
    out_path = Path(__file__).parent / "output" / "inspect_export.csv"
    out_path.parent.mkdir(exist_ok=True)

    fields = [
        "author_id", "ad", "soyad", "unvan", "universite",
        "fakulte", "bolum", "anabilim_dali",
        "email_raw", "orcid_raw", "arastirmaci_id", "temel_alan",
    ]

    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for d in profiles:
            writer.writerow({k: d.get(k, "") for k in fields})

    print(f"CSV oluşturuldu: {out_path}")
    print(f"Toplam satır: {len(profiles)}")


def main() -> None:
    if not DB_PATH.exists():
        print(f"state.db bulunamadı: {DB_PATH}")
        sys.exit(1)

    conn     = sqlite3.connect(str(DB_PATH))
    profiles = get_profiles(conn)
    conn.close()

    args = sys.argv[1:]

    if not args or args[0] == "summary":
        cmd_summary(profiles)
    elif args[0] == "email":
        cmd_email(profiles)
    elif args[0] == "orcid":
        cmd_orcid(profiles)
    elif args[0] == "search" and len(args) >= 2:
        cmd_search(profiles, " ".join(args[1:]))
    elif args[0] == "export":
        cmd_export(profiles)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
