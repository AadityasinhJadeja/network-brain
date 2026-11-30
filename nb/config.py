"""Paths, settings, and environment for Network Brain."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("NB_DB_PATH") or DATA_DIR / "network.db")
EXPORTS_DIR = ROOT / "exports"
SEED_DIR = ROOT / "seed"
SETTINGS_PATH = Path(os.environ.get("NB_SETTINGS_PATH") or ROOT / "settings.json")
SETTINGS_EXAMPLE = ROOT / "settings.example.json"
WEB_DIST = ROOT / "web" / "dist"

# LinkedIn names the export "Basic_LinkedInDataExport_MM-DD-YYYY" or "Complete_LinkedInDataExport_MM-DD-YYYY".
EXPORT_PREFIXES = ("Basic_LinkedInDataExport_", "Complete_LinkedInDataExport_")
EXPORT_DATE_RE = re.compile(r"(\d{2})-(\d{2})-(\d{4})")


def load_env() -> None:
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip('"').strip("'")
            if value and key not in os.environ:
                os.environ[key] = value


load_env()


# ---------------------------------------------------------------- settings

def load_settings() -> dict:
    if not SETTINGS_PATH.exists():
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(SETTINGS_EXAMPLE.read_text())
    settings = json.loads(SETTINGS_PATH.read_text())
    # Fill in any keys added to the example after this settings.json was created.
    example = json.loads(SETTINGS_EXAMPLE.read_text())
    for section, values in example.items():
        if isinstance(values, dict):
            settings.setdefault(section, {})
            for k, v in values.items():
                settings[section].setdefault(k, v)
    return settings


def save_settings(settings: dict) -> None:
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2) + "\n")


def first_name(settings: dict) -> str:
    """The user's first name for prompts, or "Me" if we do not know it yet."""
    name = (settings.get("me", {}).get("name") or "").strip()
    return name.split()[0] if name else "Me"


def about_me(settings: dict) -> str:
    """One line about the user, used in drafts and prompts. settings.me.about_me wins if set."""
    me = settings.get("me", {})
    if (me.get("about_me") or "").strip():
        return me["about_me"].strip()
    title, employer = (me.get("current_title") or "").strip(), (me.get("current_employer") or "").strip()
    if title and employer:
        article = "an" if title[:1].lower() in "aeiou" else "a"
        return f"{article} {title} at {employer}"
    if (me.get("headline") or "").strip():
        return me["headline"].strip()
    return title or (f"working at {employer}" if employer else "")


def _read_export_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))


def fill_me_from_export(settings: dict, export: Path) -> bool:
    """Fill blank "me" fields from the user's own Profile.csv, Positions.csv and Education.csv.
    Never overwrites a field the user already set. Returns True if anything changed."""
    me = settings.setdefault("me", {})
    found: dict = {}
    profile = _read_export_csv(export / "Profile.csv")
    if profile:
        p = profile[0]
        found["name"] = f"{(p.get('First Name') or '').strip()} {(p.get('Last Name') or '').strip()}".strip()
        found["headline"] = (p.get("Headline") or "").strip()
    positions = _read_export_csv(export / "Positions.csv")
    current = [r for r in positions if not (r.get("Finished On") or "").strip()]
    if current:
        found["current_employer"] = (current[0].get("Company Name") or "").strip()
        found["current_title"] = (current[0].get("Title") or "").strip()
    found["past_employers"] = list(dict.fromkeys(
        (r.get("Company Name") or "").strip() for r in positions
        if (r.get("Finished On") or "").strip() and (r.get("Company Name") or "").strip()))
    found["schools"] = list(dict.fromkeys(
        (r.get("School Name") or "").strip() for r in _read_export_csv(export / "Education.csv")
        if (r.get("School Name") or "").strip()))
    url = guess_my_url(export, found.get("name", ""))
    if url:
        found["url"] = url
    changed = False
    for k, v in found.items():
        if v and not me.get(k):
            me[k] = v
            changed = True
    return changed


def guess_my_url(export: Path, my_name: str) -> str | None:
    """Profile.csv has no profile URL, so find it in messages.csv: the sender whose name matches the
    profile name, or else the person who shows up in the most conversations."""
    from collections import Counter

    from .normalize import norm_url

    by_name: Counter = Counter()
    anywhere: Counter = Counter()
    for r in _read_export_csv(export / "messages.csv"):
        sender = norm_url(r.get("SENDER PROFILE URL"))
        if not sender:
            continue
        if my_name and (r.get("FROM") or "").strip().lower() == my_name.lower():
            by_name[sender] += 1
        anywhere[sender] += 1
        for u in (r.get("RECIPIENT PROFILE URLS") or "").split(","):
            if norm_url(u):
                anywhere[norm_url(u)] += 1
    if by_name:
        return by_name.most_common(1)[0][0]
    return anywhere.most_common(1)[0][0] if anywhere else None


def has_claude_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def ollama_host() -> str:
    return os.environ.get("OLLAMA_HOST", "http://localhost:11434")


# ---------------------------------------------------------------- finding the export

def is_export_name(name: str) -> bool:
    return name.startswith(EXPORT_PREFIXES)


def export_date(path: Path) -> date:
    """The date in the export's name, or the day the folder was last changed."""
    m = EXPORT_DATE_RE.search(path.name)
    if m:
        month, day, year = (int(x) for x in m.groups())
        try:
            return date(year, month, day)
        except ValueError:
            pass
    return date.fromtimestamp(path.stat().st_mtime)


def _connections_folder(folder: Path) -> Path | None:
    """The folder that holds Connections.csv: the folder itself or one level down."""
    if (folder / "Connections.csv").exists():
        return folder
    for child in sorted(folder.iterdir()):
        if child.is_dir() and (child / "Connections.csv").exists():
            return child
    return None


def unzip_exports(exports_dir: Path = EXPORTS_DIR) -> list[Path]:
    """Unzip any LinkedIn export zip in exports/ that has not been unzipped yet."""
    done = []
    if not exports_dir.exists():
        return done
    for z in sorted(exports_dir.glob("*.zip")):
        if not is_export_name(z.name):
            continue
        target = exports_dir / z.stem
        if target.exists():
            continue
        with zipfile.ZipFile(z) as zf:
            zf.extractall(target)  # zipfile drops absolute paths and ".." parts
        done.append(target)
    return done


def find_exports(exports_dir: Path = EXPORTS_DIR) -> list[tuple[date, Path]]:
    """All export folders in exports/, oldest first. Zips are unzipped first."""
    unzip_exports(exports_dir)
    found: dict[Path, date] = {}
    if not exports_dir.exists():
        return []
    for child in exports_dir.iterdir():
        if child.is_dir() and is_export_name(child.name):
            folder = _connections_folder(child)
            if folder:
                found[folder.resolve()] = export_date(child)
    return sorted(((d, p) for p, d in found.items()), key=lambda x: x[0])
