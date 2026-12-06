"""Recording helpers for AI Gaming Clips stage 5.

Pure Python helpers: no Qt and no Windows API calls, so core behavior is testable.
"""
import json
import re
import shutil
from pathlib import Path

GIB = 1024 ** 3
WARN_FREE_BYTES = 20 * GIB
MIN_FREE_BYTES = 10 * GIB


def disk_space_status(path, warn_bytes=WARN_FREE_BYTES, min_bytes=MIN_FREE_BYTES):
    """Return (free_bytes, state): state is 'ok', 'warning', or 'blocked'."""
    usage = shutil.disk_usage(Path(path))
    free = int(usage.free)
    if free < min_bytes:
        state = "blocked"
    elif free < warn_bytes:
        state = "warning"
    else:
        state = "ok"
    return free, state


def format_gib(value):
    return f"{value / GIB:.1f} ГБ"


def safe_filename(value, fallback="unknown"):
    value = re.sub(r"[^A-Za-zА-Яа-яЁё0-9._-]+", "_", str(value)).strip("._")
    return value or fallback


def build_video_command(ffmpeg_path, output_path, window_title=None, region=None,
                        capture_desktop=False):
    """Build a video-only FFmpeg command.

    Prefer gdigrab's window-title capture. If unavailable, use a known client
    rectangle crop. The caller must never pass region=None for automatic life
    recording: that would silently capture the whole desktop.
    """
    command = [str(ffmpeg_path), "-hide_banner", "-y", "-thread_queue_size", "512",
               "-f", "gdigrab", "-framerate", "30"]
    if window_title:
        command += ["-i", "title=" + str(window_title)]
    elif region is not None:
        x, y, width, height = region
        command += ["-offset_x", str(int(x)), "-offset_y", str(int(y)),
                    "-video_size", f"{int(width)}x{int(height})", "-i", "desktop"]
    elif capture_desktop:
        command += ["-i", "desktop"]
    else:
        raise ValueError("Не задано окно War Thunder или область захвата")
    command += ["-map", "0:v:0", "-an", "-c:v", "h264_nvenc",
                "-preset", "p4", "-pix_fmt", "yuv420p", "-b:v", "12M",
                "-movflags", "+faststart", str(output_path)]
    return command


def write_life_metadata(video_path, life, record_started_mono, record_stopped_mono,
                        record_started_wall, record_stopped_wall, stop_reason):
    """Write a JSON sidecar with monotonic timestamps for later synchronization."""
    video_path = Path(video_path)
    life_start = life.get("start")
    life_end = life.get("end")
    data = {
        "schema": 1,
        "kind": "war_thunder_life_recording",
        "video_file": video_path.name,
        "life": {
            "number": life.get("n"),
            "army": life.get("army"),
            "vehicle": life.get("type"),
            "start_monotonic": life_start,
            "end_monotonic": life_end,
            "duration_seconds": life.get("duration"),
            "kept": life.get("kept"),
            "end_reason": life.get("reason"),
            "death_battle_time": life.get("death_time"),
        },
        "recording": {
            "started_monotonic": record_started_mono,
            "stopped_monotonic": record_stopped_mono,
            "started_wall": record_started_wall,
            "stopped_wall": record_stopped_wall,
            "start_lag_seconds": (
                round(record_started_mono - life_start, 3)
                if life_start is not None and record_started_mono is not None else None
            ),
            "stop_lag_seconds": (
                round(record_stopped_mono - life_end, 3)
                if life_end is not None and record_stopped_mono is not None else None
            ),
            "stop_reason": stop_reason,
        },
        "audio": {
            "captured": False,
            "note": "Игровой звук не захватывался на этом подэтапе; микрофон не записывался.",
        },
    }
    sidecar = video_path.with_suffix(".json")
    sidecar.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    return sidecar
