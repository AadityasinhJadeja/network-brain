#!/usr/bin/env python3
"""Set up and start Network Brain. Works the same on Mac, Windows and Linux.

    python3 start.py            Mac and Linux
    py start.py                 Windows (PowerShell)

    python3 start.py --demo     try it with the made-up example export in examples/fake_export
    python3 start.py --test     set up, then run the tests
    python3 start.py --port 8800   use another port if 8765 is taken

Running it again skips the steps that are already done.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
WEB = ROOT / "web"
DATA = ROOT / "data"
HOST, PORT = "127.0.0.1", 8765  # 127.0.0.1 means only this computer can open the app
URL = f"http://{HOST}:{PORT}"
WINDOWS = os.name == "nt"


def say(msg: str) -> None:
    print(f"\n> {msg}", flush=True)


def fail(msg: str) -> None:
    print(f"\nStopped: {msg}\n", file=sys.stderr, flush=True)
    sys.exit(1)


def run(cmd: list, **kw) -> None:
    result = subprocess.run([str(c) for c in cmd], **kw)
    if result.returncode != 0:
        fail(f"this command did not finish: {' '.join(str(c) for c in cmd)}")


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


# ---------------------------------------------------------------- 1. tools

def check_python() -> None:
    if sys.version_info < (3, 11):
        fail(f"Network Brain needs Python 3.11 or newer. You have {sys.version.split()[0]}. "
             "Get the latest from https://www.python.org/downloads/")


def check_node() -> str:
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        fail("Node.js is not installed. Get the LTS version from https://nodejs.org/ and run this again.")
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip().lstrip("v")
    try:
        major, minor = (int(x) for x in version.split(".")[:2])
    except ValueError:
        major, minor = 0, 0
    if (major, minor) < (20, 19) or (major == 21) or (major == 22 and minor < 12):
        fail(f"Network Brain needs Node.js 20.19 or newer. You have {version or 'an unknown version'}. "
             "Get the LTS version from https://nodejs.org/")
    return npm


# ---------------------------------------------------------------- 2. Python packages

def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def setup_python() -> Path:
    py = venv_python()
    if not py.exists():
        say("Creating a private Python environment in .venv")
        run([sys.executable, "-m", "venv", VENV])
    stamp = VENV / ".requirements-installed"
    want = file_hash(ROOT / "requirements.txt")
    if not stamp.exists() or stamp.read_text() != want:
        say("Installing Python packages (first run only, takes a minute)")
        if subprocess.run([str(py), "-m", "pip", "--version"], capture_output=True).returncode != 0:
            run([py, "-m", "ensurepip", "--upgrade"], stdout=subprocess.DEVNULL)
        run([py, "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
        run([py, "-m", "pip", "install", "--quiet", "-r", ROOT / "requirements.txt"])
        stamp.write_text(want)
    return py


# ---------------------------------------------------------------- 3. web app

def setup_web(npm: str) -> None:
    stamp = WEB / "node_modules" / ".installed"
    want = file_hash(WEB / "package-lock.json")
    if not stamp.exists() or stamp.read_text() != want:
        say("Installing the web app's packages (first run only)")
        run([npm, "install", "--no-audit", "--no-fund"], cwd=WEB)
        stamp.write_text(want)
    built = WEB / "dist" / "index.html"
    sources = [p for p in (WEB / "src").rglob("*") if p.is_file()]
    sources += [WEB / n for n in ("index.html", "vite.config.ts", "tsconfig.json", "package.json")]
    if not built.exists() or max(p.stat().st_mtime for p in sources) > built.stat().st_mtime:
        say("Building the web app")
        run([npm, "run", "build"], cwd=WEB)


# ---------------------------------------------------------------- 4. your data

def find_export(demo: bool) -> Path:
    if demo:
        return ROOT / "examples" / "fake_export"
    sys.path.insert(0, str(ROOT))
    from nb.config import find_exports  # standard library only, safe before the venv exists

    exports = find_exports()
    if not exports:
        fail("No LinkedIn export found in the exports folder.\n\n"
             "  1. Download your data from LinkedIn (see the README, Step 1).\n"
             "  2. Put the zip LinkedIn emailed you into the exports folder, as it is.\n"
             "  3. Run this command again.\n\n"
             "Want to look around first? Try the made-up example:  python3 start.py --demo"
             + ("   (Windows: py start.py --demo)" if WINDOWS else ""))
    return exports[-1][1]


def has_key() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return True
    env = ROOT / ".env"
    return env.exists() and any(line.strip().startswith("ANTHROPIC_API_KEY=") and line.split("=", 1)[1].strip()
                                for line in env.read_text().splitlines())


def load_data(py: Path, export: Path, env: dict, demo: bool) -> None:
    stamp = DATA / (".loaded-demo" if demo else ".loaded")
    use_llm = has_key()
    files = sorted(export.rglob("*.csv"))
    want = json.dumps({"export": str(export), "files": [[str(f), f.stat().st_mtime] for f in files],
                       "llm": use_llm, "code": file_hash(ROOT / "nb" / "ingest.py")})
    if stamp.exists() and stamp.read_text() == want and Path(env["NB_DB_PATH"]).exists():
        return
    say(f"Loading your export: {export.name}")
    if use_llm:
        print("  An Anthropic key was found, so company names and job titles are sent to Claude to label them.")
        run([py, "-m", "nb.ingest", "--export", export, "--llm"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
        run([py, "-m", "nb.enrich.titles", "--llm"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    run([py, "-m", "nb.ingest", "--export", export], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    DATA.mkdir(exist_ok=True)
    stamp.write_text(want)


# ---------------------------------------------------------------- 5. start

def already_running() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/api/status", timeout=1):
            return True
    except Exception:
        return False


def open_when_ready(open_browser: bool) -> None:
    for _ in range(60):
        if already_running():
            print(f"\nNetwork Brain is running at {URL}\nLeave this window open. Press Ctrl+C to stop.\n", flush=True)
            if open_browser:
                webbrowser.open(URL)
            return
        time.sleep(0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description="Set up and start Network Brain.")
    ap.add_argument("--demo", action="store_true", help="use the made-up example export")
    ap.add_argument("--test", action="store_true", help="set up, then run the tests")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    ap.add_argument("--port", type=int, default=PORT, help=f"port to use (default {PORT})")
    args = ap.parse_args()
    global URL
    URL = f"http://{HOST}:{args.port}"

    check_python()
    npm = None if args.test else check_node()
    py = setup_python()
    if args.test:
        sys.exit(subprocess.run([str(py), "-m", "pytest", "-q", "tests"], cwd=ROOT).returncode)

    setup_web(npm)
    env = dict(os.environ)
    if args.demo:  # keep the demo apart from your real data
        env["NB_DB_PATH"] = str(DATA / "demo.db")
        env["NB_SETTINGS_PATH"] = str(DATA / "demo-settings.json")
    else:
        env["NB_DB_PATH"] = str(DATA / "network.db")
    load_data(py, find_export(args.demo), env, args.demo)

    if already_running():  # e.g. kept running in the background: new data is loaded above, so just open it
        say(f"Network Brain is already running at {URL}")
        if not args.no_browser:
            webbrowser.open(URL)
        return

    threading.Thread(target=open_when_ready, args=(not args.no_browser,), daemon=True).start()
    try:
        subprocess.run([str(py), "-m", "uvicorn", "nb.api:app", "--host", HOST, "--port", str(args.port),
                        "--log-level", "warning"], cwd=ROOT, env=env)
    except KeyboardInterrupt:
        pass
    print("\nStopped. Run the same command again to start it.")


if __name__ == "__main__":
    main()
