"""Paths and user settings for Reference Tracker."""
import json
import os
import threading
from pathlib import Path

import sys

FROZEN = getattr(sys, "frozen", False)  # running as ReferenceTracker.exe
ROOT = Path(__file__).resolve().parent.parent
# read-only app files (web pages, add-in, icons): inside the exe bundle when packaged
BUNDLE = Path(getattr(sys, "_MEIPASS", ROOT))
# your library, settings and certificates: a per-user folder when packaged
_default_data = (Path(os.environ["LOCALAPPDATA"]) / "ReferenceTracker" / "data") if FROZEN else ROOT / "data"
DATA = Path(os.environ.get("RT_DATA", _default_data))
DATA.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "library.db"
CERT_DIR = DATA / "certs"
SETTINGS_PATH = DATA / "settings.json"
WEB_DIR = BUNDLE / "web"
ADDIN_DIR = BUNDLE / "addin"


def launch_command(*args):
    """Command line that starts this app (exe when packaged, python script otherwise)."""
    if FROZEN:
        return [sys.executable, *args]
    return [str(ROOT / ".venv" / "Scripts" / "pythonw.exe"), str(ROOT / "server" / "rt_main.py"), *args]

DEFAULTS = {
    "gemini_api_key": "",  # stored only in this settings file on your computer; never sent to the browser
    "use_llm": True,
    # when Gemini's free quota runs out, answer with this local Ollama model (ollama pull <name>)
    "ollama_fallback": True,
    "ollama_model": "qwen3:4b-instruct-2507-q4_K_M",
    "online_sources": {"openalex": True, "semanticscholar": True, "arxiv": True},
    # Online metadata lookup sends only the DOI / arXiv id of your PDFs, never their text.
    "fetch_metadata_online": True,
    "default_style": "elsevier-numeric",
    "min_score": 50,
    "port": 8765,
    "watched_folders": [],
    "collection_folders": [],  # watched folders whose subfolders become collections
    "rescan_on_start": True,
    "openalex_api_key": "",
    "s2_api_key": "",
    "field_hint": "",  # optional: your research topic, e.g. "battery electrolytes"; helps the AI judge citations
}

_lock = threading.Lock()


def load_settings() -> dict:
    s = json.loads(json.dumps(DEFAULTS))
    if SETTINGS_PATH.exists():
        try:
            user = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            for k, v in user.items():
                if k not in DEFAULTS:  # drop retired settings (e.g. the old Ollama model names)
                    continue
                if isinstance(v, dict) and isinstance(s.get(k), dict):
                    s[k].update(v)
                else:
                    s[k] = v
        except Exception:
            pass
    return s


def save_settings(s: dict) -> None:
    with _lock:
        SETTINGS_PATH.write_text(json.dumps(s, indent=2), encoding="utf-8")


SETTINGS = load_settings()


def _clean(default, v):
    """Coerce a submitted value to the type of its default; raise ValueError if it cannot be."""
    if isinstance(default, bool):
        if not isinstance(v, bool):
            raise ValueError
        return v
    if isinstance(default, int):
        return int(v)
    if isinstance(default, str):
        if not isinstance(v, str):
            raise ValueError
        return v
    if isinstance(default, dict):  # e.g. online_sources: only known keys, bool values
        return {sk: bool(sv) for sk, sv in v.items() if sk in default}
    if isinstance(default, list):
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            raise ValueError
        return v
    raise ValueError


def update_settings(patch: dict) -> dict:
    clean = {}
    for k, v in patch.items():  # check everything before changing anything
        if k in DEFAULTS:
            try:
                clean[k] = _clean(DEFAULTS[k], v)
            except (ValueError, TypeError, AttributeError):
                raise ValueError(f"Invalid value for setting '{k}'.") from None
    for k, v in clean.items():
        if isinstance(v, dict):
            SETTINGS[k].update(v)
        else:
            SETTINGS[k] = v
    save_settings(SETTINGS)
    return SETTINGS
