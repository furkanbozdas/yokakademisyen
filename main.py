import asyncio
import json
import logging
import sys
import pandas as pd
from pydantic import ValidationError
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from config import Paths, Settings
from models import AcademicClean, AcademicRaw, ValidationReport
from state_manager import StateManager

console = Console()


def setup_logging() -> None:
    logging.basicConfig(
        level=getattr(logging, Settings.LOG_LEVEL),
        format="%(message)s",
        handlers=[RichHandler(console=console, rich_tracebacks=True, show_path=False)],
    )


async def wrapper_stage1():
    from stage1_universities import run_stage1
    return await run_stage1()


async def wrapper_stage2():
    from stage2_academic_ids import run_stage2
    return await run_stage2()


async def wrapper_stage3():
    from stage3_profiles import run_stage3
    return await run_stage3()


async def cmd_setup() -> None:
    console.print("\n[bold cyan]── Kurulum ──[/bold cyan]")
    Paths.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    state = StateManager()
    await state.init_db()
    console.print("[green]✓ Veritabanı hazır[/green]")


async def cmd_status() -> None:
    state = StateManager()
    await state.init_db()
    stats = await state.get_stats()
    table = Table(title="YÖK Akademik Scraper — Durum", show_lines=True)
    table.add_column("Tablo", style="bold cyan")
    table.add_column("Pending", style="yellow", justify="right")
    table.add_column("Done", style="green", justify="right")
    table.add_column("Error", style="red", justify="right")
    table.add_column("Toplam", justify="right")
    for tname, counts in stats.items():
        p = counts.get("pending", 0)
        d = counts.get("done", 0)
        e = counts.get("error", 0)
        table.add_row(tname, str(p), str(d), str(e), str(p + d + e))
    console.print(table)


async def cmd_export() -> None:
    console.print("\n[bold cyan]── Export Başlatılıyor ──[/bold cyan]")
    Paths.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    state = StateManager()
    await state.init_db()
    profiles = await state.get_all_done_profiles()

    clean_records  = []
    error_records  = []

    for profile in profiles:
        raw_data = json.loads(profile["raw_json"])
        raw = AcademicRaw(**raw_data)

        try:
            clean = AcademicClean(
                author_id      = raw.author_id or profile["author_id"],
                ad             = raw.ad or "",
                soyad          = raw.soyad or "",
                unvan          = raw.unvan,
                universite     = raw.universite,
                fakulte        = raw.fakulte,
                bolum          = raw.bolum,
                anabilim_dali  = raw.anabilim_dali,
                email          = raw.email_raw,
                orcid          = raw.orcid_raw,
                arastirmaci_id = raw.arastirmaci_id,
                temel_alan     = raw.temel_alan,
                ana_bilim_dallari = raw.ana_bilim_dallari,
                calisma_alanlari  = raw.calisma_alanlari,
            )
            clean_records.append(clean.model_dump())
        except Exception as exc:
            error_records.append({
                "author_id": profile["author_id"],
                "error": str(exc),
                **raw_data,
            })

    if clean_records:
        pd.DataFrame(clean_records).to_csv(Paths.CLEAN_CSV, index=False, encoding="utf-8-sig")
        console.print(f"[green]✓ {len(clean_records)} kayıt: {Paths.CLEAN_CSV}[/green]")

    if error_records:
        pd.DataFrame(error_records).to_csv(Paths.ERRORS_CSV, index=False, encoding="utf-8-sig")
        console.print(f"[yellow]⚠️  {len(error_records)} hatalı kayıt: {Paths.ERRORS_CSV}[/yellow]")


async def cmd_reparse() -> None:
    """Mevcut DB'deki bozuk profilleri yeniden parse et."""
    console.print("\n[bold cyan]── Mevcut Profiller Yeniden Parse Ediliyor ──[/bold cyan]")
    import reparse_profiles
    reparse_profiles.main()


async def cmd_reset_profiles() -> None:
    console.print("\n[bold red]⚠️ Profiles tablosu temizleniyor...[/bold red]")
    state = StateManager()
    await state.init_db()
    await state.reset_profiles()
    console.print("[green]✓ Profiles silindi, academic_ids pending'e döndürüldü.[/green]")


async def cmd_reset_stage3_safe() -> None:
    console.print("\n[bold yellow]⚠️ Sadece Stage 3 profilleri temizleniyor...[/bold yellow]")
    state = StateManager()
    await state.init_db()
    await state.reset_profiles_only()
    console.print("[green]✓ Profiller silindi. Stage 2 (Academic IDs) yerinde duruyor.[/green]")


async def cmd_run() -> None:
    await cmd_setup()
    await wrapper_stage1()
    await wrapper_stage2()
    await wrapper_stage3()
    await cmd_export()


COMMANDS = {
    "setup":              cmd_setup,
    "stage1":             wrapper_stage1,
    "stage2":             wrapper_stage2,
    "stage3":             wrapper_stage3,
    "export":             cmd_export,
    "status":             cmd_status,
    "run":                cmd_run,
    "reset-profiles":     cmd_reset_profiles,
    "reset-stage3":       cmd_reset_stage3_safe,
    "reparse":            cmd_reparse,
}


def main() -> None:
    setup_logging()
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        console.print("[bold]Kullanım:[/bold] python main.py <komut>")
        console.print("Komutlar: " + " | ".join(COMMANDS.keys()))
        sys.exit(0)
    cmd = sys.argv[1]
    asyncio.run(COMMANDS[cmd]())


if __name__ == "__main__":
    main()
