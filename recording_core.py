"""AI Gaming Clips: recording logic without Qt (stage 5).

Everything here can be tested without Windows and without the game:
the command line of FFmpeg, the recorder process with progress parsing
(the start of the video on the computer's monotonic clock), the life log
written next to the video, the disk-space rules, the list of audio devices.

NOT verified on a real Windows machine yet (see README): gdigrab + dshow
audio, NVENC, mkv. Only the Python side is tested with a fake ffmpeg.
"""
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

LOG_FORMAT_VERSION = 1

# Proposed values of the spec (sections 6.1, 11): they need the user's answer.
DISK_WARN_GB = 20.0     # warn below this free space
DISK_STOP_GB = 10.0     # do not record / stop recording below this
MAX_RECORD_SEC = 3600   # fallback: one file never longer than this (spec 6.1)

CONTAINERS = ("mkv", "mp4")
DEFAULT_CONTAINER = "mkv"   # spec section 3 proposes Matroska

# ---------------------------------------------------------------------------
# File names
# ---------------------------------------------------------------------------
_ARMY_RU = {"tank": "tank", "air": "air"}


def safe_name(text):
    """Letters, digits, dot, dash, underscore only (a vehicle id in a file name)."""
    return re.sub(r"[^0-9A-Za-z._-]+", "_", str(text)).strip("_") or "x"


def life_file_stem(timestamp, battle_id, life_n, army, vtype):
    """Life_2026-12-06_10-21-51_b1_n1_tank_us_m42_duster (no extension)."""
    vehicle = safe_name(str(vtype).split("/")[-1])
    return (f"Life_{timestamp}_b{int(battle_id)}_n{int(life_n)}_"
            f"{_ARMY_RU.get(army, safe_name(army))}_{vehicle}")


# ---------------------------------------------------------------------------
# FFmpeg command
# ---------------------------------------------------------------------------
def build_ffmpeg_command(ffmpeg_path, output_path, region=None, audio_device="",
                         container=DEFAULT_CONTAINER, fps=30, bitrate="12M"):
    """Command list for FFmpeg: gdigrab of the game window (+ one audio track).

    region = (x, y, w, h) or None (whole desktop, only with the user's consent).
    audio_device = name of a DirectShow audio device or "" (no audio).
    Returns (command, capture_text).
    """
    command = [str(ffmpeg_path), "-hide_banner", "-y",
               "-f", "gdigrab", "-framerate", str(fps)]
    if region is not None:
        x, y, w, h = region
        command += ["-offset_x", str(x), "-offset_y", str(y),
                    "-video_size", f"{w}x{h}"]
        capture_text = f"окно игры {w}x{h}, x={x}, y={y}"
    else:
        capture_text = "весь экран (по разрешению пользователя)"
    command += ["-i", "desktop"]
    audio_device = (audio_device or "").strip()
    if audio_device:
        command += ["-f", "dshow", "-thread_queue_size", "1024",
                    "-i", f"audio={audio_device}"]
        command += ["-map", "0:v", "-map", "1:a"]
    command += ["-c:v", "h264_nvenc", "-preset", "p4", "-pix_fmt", "yuv420p",
                "-b:v", bitrate]
    if audio_device:
        command += ["-c:a", "aac", "-b:a", "160k", "-af", "aresample=async=1"]
        capture_text += f"; звук: {audio_device}"
    else:
        capture_text += "; звук не пишется (устройство не выбрано в настройках)"
    if container == "mp4":
        command += ["-movflags", "+faststart"]
    command.append(str(output_path))
    return command, capture_text


# ---------------------------------------------------------------------------
# Progress lines of FFmpeg and the start of the video on the monotonic clock
# ---------------------------------------------------------------------------
_PROGRESS_RE = re.compile(r"frame=\s*\d+.*?time=(\d+):(\d\d):(\d\d(?:\.\d+)?)")


def parse_progress_time(segment):
    """Seconds from an FFmpeg stats segment (`frame=  45 ... time=00:00:01.50 ...`)."""
    match = _PROGRESS_RE.search(segment or "")
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


class VideoClock:
    """Estimates when video second 0 happened on the monotonic clock.

    FFmpeg reports `time=` (seconds of video written so far) about twice a
    second. Receiving such a line at monotonic time r means that video second
    `time` happened a little before r, so start = r - time. The lines arrive
    with delay, so the smallest estimate is the best one. Only the first
    LINES progress lines are used (later drift of the capture speed must not
    move the start). error_sec is the spread of those estimates plus the
    0.5 s step of the statistics.
    """
    LINES = 20
    STEP_SEC = 0.5

    def __init__(self):
        self.estimates = []

    def add(self, received_mono, video_seconds):
        if video_seconds is None or len(self.estimates) >= self.LINES:
            return
        self.estimates.append(received_mono - video_seconds)

    @property
    def start_mono(self):
        return min(self.estimates) if self.estimates else None

    @property
    def error_sec(self):
        if not self.estimates:
            return None
        return round(max(self.estimates) - min(self.estimates) + self.STEP_SEC, 2)


class FfmpegRecorder:
    """One FFmpeg process. Reads stderr in a thread: log file + video clock."""

    def __init__(self, command, log_path, header=""):
        self.command = command
        self.log_path = Path(log_path)
        self.header = header
        self.process = None
        self.clock = VideoClock()
        self.popen_mono = None
        self.exit_code = None
        self._thread = None
        self._log = None
        self._tail = []          # last non-progress lines (for error texts)
        self._lock = threading.Lock()

    def start(self):
        self._log = open(self.log_path, "wb")
        if self.header:
            self._log.write((self.header + "\n").encode("utf-8"))
            self._log.flush()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.popen_mono = time.monotonic()
            self.process = subprocess.Popen(
                self.command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, creationflags=flags)
        except Exception:
            self._log.close()
            self._log = None
            raise
        self._thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._thread.start()

    def _read_stderr(self):
        buffer = b""
        stream = self.process.stderr
        while True:
            chunk = os.read(stream.fileno(), 4096)
            if not chunk:
                break
            received = time.monotonic()
            try:
                self._log.write(chunk)
                self._log.flush()
            except (OSError, ValueError):
                pass
            buffer += chunk
            parts = re.split(rb"[\r\n]", buffer)
            buffer = parts.pop()
            for part in parts:
                text = part.decode("utf-8", errors="replace")
                seconds = parse_progress_time(text)
                if seconds is not None:
                    with self._lock:
                        self.clock.add(received, seconds)
                elif text.strip():
                    with self._lock:
                        self._tail.append(text.strip())
                        del self._tail[:-8]

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    @property
    def video_start_mono(self):
        with self._lock:
            return self.clock.start_mono

    @property
    def video_start_error(self):
        with self._lock:
            return self.clock.error_sec

    def error_text(self):
        with self._lock:
            return " | ".join(self._tail[-3:])

    def stop(self, timeout=15):
        """Ask FFmpeg to finish ('q'); kill it if it does not. Returns exit code."""
        process = self.process
        if process is None:
            return self.exit_code
        try:
            if process.poll() is None:
                try:
                    process.stdin.write(b"q\n")
                    process.stdin.flush()
                except (OSError, ValueError):
                    pass
                try:
                    process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        except Exception:
            pass
        self.exit_code = process.poll()
        try:
            if process.stdin:
                process.stdin.close()
        except OSError:
            pass
        if self._thread is not None:
            self._thread.join(timeout=3)
        if self._log is not None:
            try:
                self._log.close()
            except OSError:
                pass
            self._log = None
        self.process = None
        return self.exit_code


# ---------------------------------------------------------------------------
# Disk space
# ---------------------------------------------------------------------------
def disk_state(free_gb, warn=DISK_WARN_GB, stop=DISK_STOP_GB):
    """'ok' / 'warn' / 'stop' for the free space in GB."""
    if free_gb < stop:
        return "stop"
    if free_gb < warn:
        return "warn"
    return "ok"


# ---------------------------------------------------------------------------
# Event time -> video time
# ---------------------------------------------------------------------------
class ClockModel:
    """Maps game battle seconds to the computer's monotonic clock.

    Known from real logs: battle time and the monotonic clock differ by a
    constant. A message with battle time T (whole seconds) is received at r:
    r - T = delta + (0..1 s granularity) + (0..1 s polling delay), so the
    smallest r - T seen in a battle is the best estimate of delta. One delta
    per battle id. Used as a second, usually closer, estimate next to the
    plain receiving time.
    """

    def __init__(self):
        self.deltas = {}

    def observe(self, battle_id, battle_time, received_mono):
        try:
            value = received_mono - float(battle_time)
        except (TypeError, ValueError):
            return
        if battle_id not in self.deltas or value < self.deltas[battle_id]:
            self.deltas[battle_id] = value

    def event_mono(self, battle_id, battle_time):
        """Estimated monotonic time of the event (middle of its second)."""
        delta = self.deltas.get(battle_id)
        try:
            battle_time = float(battle_time)
        except (TypeError, ValueError):
            return None
        if delta is None:
            return None
        return battle_time + delta + 0.5


EVENT_ERROR_SEC = 1.5   # polling step 1 s + whole-second times of the game


def make_event_record(battle_id, source, item_id, message, battle_time,
                      received_mono, video_start_mono, clock_model=None):
    """One event of the life log with video seconds and an error estimate."""
    record = {
        "source": source, "id": item_id, "battle_time": battle_time,
        "message": message, "received_mono": round(received_mono, 3),
        "video_sec_received": None, "video_sec_refined": None,
        "error_sec": EVENT_ERROR_SEC,
    }
    if video_start_mono is not None:
        record["video_sec_received"] = round(received_mono - video_start_mono, 2)
        if clock_model is not None:
            mono = clock_model.event_mono(battle_id, battle_time)
            if mono is not None:
                record["video_sec_refined"] = round(mono - video_start_mono, 2)
    return record


def build_life_log(life, battle_id, video_name, container, capture_text,
                   audio_device, video_start_mono, video_start_error,
                   events, app_version, recorded_sec=None, status="completed"):
    """Dict for the .json file written next to the video of one life."""
    life_start_in_video = None
    if video_start_mono is not None and life.get("start") is not None:
        life_start_in_video = round(life["start"] - video_start_mono, 2)
    return {
        "format": LOG_FORMAT_VERSION,
        "program_version": app_version,
        "status": status,
        "battle_id": battle_id,
        "life": {
            "n": life.get("n"), "army": life.get("army"), "type": life.get("type"),
            "reason": life.get("reason"), "duration_sec": (
                None if life.get("duration") is None else round(life["duration"], 1)),
            "death_battle_time": life.get("death_time"),
            "start_mono": None if life.get("start") is None else round(life["start"], 3),
            "end_mono": None if life.get("end") is None else round(life["end"], 3),
        },
        "video": {
            "file": video_name, "container": container, "capture": capture_text,
            "audio_device": audio_device or None, "encoder": "h264_nvenc",
            "start_mono": None if video_start_mono is None else round(video_start_mono, 3),
            "start_error_sec": video_start_error,
            "life_start_at_video_sec": life_start_in_video,
            "recorded_sec": recorded_sec,
        },
        "note": ("video_sec_* = seconds from the beginning of the video file. "
                 "received = moment the program got the message; refined = "
                 "from the battle time of the game (usually closer). "
                 "A negative value means the event is before the recording."),
        "events": events,
    }


def write_json_atomic(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# DirectShow audio devices (`ffmpeg -list_devices true -f dshow -i dummy`)
# ---------------------------------------------------------------------------
_MIC_WORDS = ("микрофон", "microphone", "mic ", " mic", "(mic", "mic)", "headset",
              "гарнитур", "webcam", "камер")


def looks_like_microphone(name):
    """True if a device name suggests a microphone (privacy: off by default)."""
    low = f" {str(name).lower()} "
    return any(word in low for word in _MIC_WORDS)


def parse_dshow_audio_devices(text):
    """Audio device names from the stderr text of the list command.

    Understands both formats of FFmpeg: the old one (a header
    'DirectShow audio devices' followed by '"name"' lines) and the new one
    (every line ends with '(audio)' or '(video)'). 'Alternative name' lines
    are ignored.
    """
    names = []
    in_audio = False
    for line in str(text or "").splitlines():
        if "Alternative name" in line:
            continue
        low = line.lower()
        if "directshow audio devices" in low:
            in_audio = True
            continue
        if "directshow video devices" in low:
            in_audio = False
            continue
        match = re.search(r'"([^"]+)"', line)
        if not match:
            continue
        name = match.group(1)
        tail = line[match.end():].strip().lower()
        if tail.startswith("(audio"):
            kind_audio = True
        elif tail.startswith("(video") or tail.startswith("(none"):
            kind_audio = False
        else:
            kind_audio = in_audio
        if kind_audio and name not in names:
            names.append(name)
    return names


def list_audio_devices(ffmpeg_path, timeout=10):
    """Run FFmpeg and return (names, error_text). Windows only in real use."""
    try:
        result = subprocess.run(
            [str(ffmpeg_path), "-hide_banner", "-list_devices", "true",
             "-f", "dshow", "-i", "dummy"],
            capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as error:
        return [], str(error)
    text = (result.stderr or b"").decode("utf-8", errors="replace")
    return parse_dshow_audio_devices(text), ""


# ---------------------------------------------------------------------------
# Capture check: is the grabbed picture black?
# ---------------------------------------------------------------------------
_YAVG_RE = re.compile(r"lavfi\.signalstats\.YAVG=([0-9.]+)")


def parse_yavg(text):
    """Mean brightness values (0-255) found in signalstats output."""
    return [float(v) for v in _YAVG_RE.findall(text or "")]


def judge_capture(yavg_values, black_below=3.0):
    """Short verdict about a test grab (list of brightness values)."""
    if not yavg_values:
        return "unknown", "Не удалось получить кадр: смотри журнал FFmpeg."
    top = max(yavg_values)
    if top < black_below:
        return "black", ("Кадр чёрный: вероятно, игра в полноэкранном режиме "
                         "(gdigrab его не видит). Включи в игре режим "
                         "«окно без рамки» или оконный.")
    return "ok", f"Кадр получен, средняя яркость {top:.0f} из 255."


def build_capture_test_command(ffmpeg_path, region=None):
    """FFmpeg command that grabs 3 frames and prints their brightness."""
    command = [str(ffmpeg_path), "-hide_banner", "-f", "gdigrab", "-framerate", "5"]
    if region is not None:
        x, y, w, h = region
        command += ["-offset_x", str(x), "-offset_y", str(y),
                    "-video_size", f"{w}x{h}"]
    command += ["-i", "desktop", "-frames:v", "3",
                "-vf", "signalstats,metadata=print:file=-", "-f", "null", "-"]
    return command
