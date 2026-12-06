"""AI Gaming Clips: program settings without Qt and without Windows calls.

Settings live in settings.json next to the program. Missing keys take their
default value, unknown keys are kept, a damaged file is never overwritten
silently: load_settings() reports the problem and the program starts with
defaults until the user presses "Save" in the settings window.
"""
import json
import os
from pathlib import Path

SETTINGS_FILE_NAME = "settings.json"

# Defaults equal the values that were hard-coded before version 1.6.6.
# An empty path value means "the default folder next to the program".
DEFAULTS = {
    "player_nick": "KS_51",
    "player_clan_tag": "-89rus-",
    "launcher_path": r"D:\WarThunder\launcher.exe",
    "game_folder": r"D:\WarThunder",
    "video_folder": "",   # recordings; default: <program>\Videos
    "clips_folder": "",   # finished clips; default: <program>\Clips
    "queue_folder": "",   # approval queue; default: <program>\Queue
    # Stage 5 (recording by lives)
    "record_container": "mkv",   # "mkv" (spec proposal) or "mp4"
    "audio_device": "",          # DirectShow audio device of the game sound; "" = no audio
    "auto_record": True,         # record every life automatically
}

PATH_KEYS = ("launcher_path", "game_folder", "video_folder",
             "clips_folder", "queue_folder")
DEFAULT_SUBFOLDERS = {
    "video_folder": "Videos",
    "clips_folder": "Clips",
    "queue_folder": "Queue",
}


def settings_path(base_dir):
    return Path(base_dir) / SETTINGS_FILE_NAME


def load_settings(base_dir):
    """Return (settings, problem). `problem` is None or a text for the user."""
    path = settings_path(base_dir)
    settings = dict(DEFAULTS)
    if not path.exists():
        return settings, None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("в файле не объект JSON")
    except (OSError, ValueError) as error:
        return settings, (
            f"Файл настроек {path.name} не прочитан ({error}). "
            "Работают значения по умолчанию; файл не изменён до нажатия "
            "«Сохранить» в настройках."
        )
    for key, value in data.items():
        if key in DEFAULTS and not isinstance(value, type(DEFAULTS[key])):
            continue  # wrong type: keep the default for this key
        settings[key] = value
    return settings, None


def save_settings(base_dir, settings):
    """Write settings atomically (temporary file, then replace)."""
    path = settings_path(base_dir)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def normalize(values):
    """Strip spaces and quotes pasted from Explorer; return a new dict."""
    result = {}
    for key, value in values.items():
        if isinstance(value, str):
            value = value.strip()
            if key in PATH_KEYS:
                value = value.strip('"').strip()
        result[key] = value
    return result


def validate(values):
    """Return a list of error texts; empty list means the values are valid."""
    errors = []
    nick = str(values.get("player_nick", "")).strip()
    if not nick:
        errors.append("Ник игрока не может быть пустым.")
    elif any(ch.isspace() for ch in nick):
        errors.append("Ник игрока не должен содержать пробелов "
                      "(клановый тег вводится отдельно).")
    tag = str(values.get("player_clan_tag", "")).strip()
    if any(ch.isspace() for ch in tag):
        errors.append("Клановый тег не должен содержать пробелов.")
    container = str(values.get("record_container", "mkv")).strip().lower()
    if container not in ("mkv", "mp4"):
        errors.append("Формат записи должен быть mkv или mp4.")
    launcher = str(values.get("launcher_path", "")).strip()
    if launcher and Path(launcher.replace("\\", "/")).suffix.lower() != ".exe":
        errors.append("Путь к лаунчеру должен указывать на файл .exe.")
    return errors


def display_name(values):
    tag = str(values.get("player_clan_tag", "")).strip()
    nick = str(values.get("player_nick", "")).strip()
    return f"{tag} {nick}" if tag else nick


def resolve_folder(values, key, base_dir):
    """Folder for a *_folder key: the user's value or <program>\\<default>."""
    value = str(values.get(key, "")).strip()
    if value:
        return Path(value)
    return Path(base_dir) / DEFAULT_SUBFOLDERS[key]
