
import sys
import time
import hashlib
import subprocess
import ctypes
import json
import re
import shutil
import urllib.request
import urllib.error
from ctypes import wintypes
from pathlib import Path
from datetime import datetime

import pygetwindow as gw

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QListWidget,
    QMessageBox, QFrame, QListWidgetItem, QScrollArea, QSizePolicy,
    QCheckBox, QDialog, QFormLayout, QLineEdit, QFileDialog,
    QDialogButtonBox
)

from wt_core import (
    BattleTracker, LifeTracker, compute_capture_region, parse_tasklist_pids,
    make_player_regex, parse_map_info, parse_player_alive, vehicle_key
)
import settings_core
import recording_core

# Program folder = installation folder (ffmpeg, Videos and logs live next to this file).
# Nick, clan tag and folders are stored in settings.json (window "Настройки программы").
APP_VERSION = "1.6.9"
BASE_DIR = Path(__file__).resolve().parent
FFMPEG_PATH = BASE_DIR / "ffmpeg" / "bin" / "ffmpeg.exe"
# Automatic clip-selection thresholds (0-100). Adjust these values to tune selection.
CLIP_PRIORITY_THRESHOLD = 80
CLIP_CANDIDATE_THRESHOLD = 60
CLIP_RESERVE_THRESHOLD = 40
HUDMSG_URL = "http://127.0.0.1:8111/hudmsg"
API_BASE_URL = "http://127.0.0.1:8111/"
DIAG_FOLDER = BASE_DIR / "diagnostics"
# Extra endpoints saved once per second in diagnostic mode (raw text).
# map_info/map_obj/gamechat are saved to look for the end-of-battle signal.
DIAG_ENDPOINTS = ("indicators", "state", "mission.json",
                  "map_info.json", "map_obj.json", "gamechat?lastId=0")
GAME_PROCESS_NAME = "aces.exe"

SW_RESTORE = 9


STYLE = """
QMainWindow, QWidget {
    background-color: #171a21;
    color: #eeeeee;
    font-family: Segoe UI;
    font-size: 10pt;
}
QLabel#title {
    font-size: 23pt;
    font-weight: bold;
    color: white;
}
QLabel#status {
    color: #55d68b;
    padding: 8px;
    background: #222832;
    border-radius: 6px;
}
QPushButton {
    background-color: #303947;
    color: white;
    border: none;
    padding: 8px;
    min-height: 20px;
    border-radius: 6px;
}
QPushButton:hover {
    background-color: #46566d;
}
QPushButton:disabled {
    background-color: #252a32;
    color: #777777;
}
QPushButton#record {
    background-color: #b8323c;
    font-weight: bold;
}
QPushButton#stop {
    background-color: #555b65;
}
QListWidget {
    background-color: #222832;
    border: 1px solid #343d4b;
    border-radius: 6px;
    padding: 6px;
}
QFrame#panel {
    background-color: #202630;
    border-radius: 8px;
}
QScrollArea {
    border: none;
    background: transparent;
}
QScrollBar:vertical {
    background: #202630;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #46566d;
    min-height: 24px;
    border-radius: 4px;
}
"""


class SettingsDialog(QDialog):
    """Minimal settings window: nick, clan tag and folders (stage 3)."""

    # key, label, kind ("file" / "folder"), hint
    PATH_FIELDS = (
        ("launcher_path", "Gaijin Launcher (launcher.exe)", "file",
         "Кнопка «Запустить Gaijin Launcher»."),
        ("game_folder", "Папка игры", "folder",
         "Сохраняется; будет использоваться на следующих этапах."),
        ("video_folder", "Папка записей", "folder",
         "Сюда пишется видео. Пусто = папка Videos рядом с программой."),
        ("clips_folder", "Папка готовых роликов", "folder",
         "Сохраняется; будет использоваться на этапе нарезки. Пусто = Clips."),
        ("queue_folder", "Папка очереди", "folder",
         "Сохраняется; будет использоваться на этапе очереди. Пусто = Queue."),
    )

    def __init__(self, values, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки программы")
        self.setMinimumWidth(720)
        self.result_values = {}
        self.edits = {}

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)

        for key, label in (
            ("player_nick", "Ник игрока (без клана)"),
            ("player_clan_tag", "Клановый тег (можно пусто)"),
        ):
            edit = QLineEdit(str(values.get(key, "")))
            self.edits[key] = edit
            form.addRow(label, edit)

        for key, label, kind, hint in self.PATH_FIELDS:
            edit = QLineEdit(str(values.get(key, "")))
            edit.setPlaceholderText(hint)
            self.edits[key] = edit
            browse = QPushButton("Обзор...")
            browse.clicked.connect(
                lambda checked=False, k=key, t=kind: self.browse(k, t)
            )
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(browse)
            form.addRow(label, row)
            edit.setToolTip(hint)

        layout.addLayout(form)
        note = QLabel(
            "Ник и клановый тег нужны, чтобы находить в логе игры только твои "
            "события. Папки, которых ещё нет, создаются при первом "
            "использовании."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #aaaaaa;")
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
        )
        buttons.button(QDialogButtonBox.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.try_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse(self, key, kind):
        current = self.edits[key].text().strip().strip('"')
        if kind == "file":
            path, _ = QFileDialog.getOpenFileName(
                self, "Выберите файл", current, "Программы (*.exe)"
            )
        else:
            path = QFileDialog.getExistingDirectory(
                self, "Выберите папку", current
            )
        if path:
            self.edits[key].setText(str(Path(path)))

    def try_accept(self):
        values = settings_core.normalize(
            {key: edit.text() for key, edit in self.edits.items()}
        )
        errors = settings_core.validate(values)
        if errors:
            QMessageBox.warning(self, "Проверьте настройки", "\n".join(errors))
            return
        self.result_values = values
        self.accept()


class AIGamingClips(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle(f"AI Gaming Clips {APP_VERSION}")
        self.resize(1200, 720)
        self.setMinimumSize(900, 580)

        self.user32 = ctypes.WinDLL("user32", use_last_error=True)

        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user32.GetAsyncKeyState.restype = ctypes.c_short
        self.user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user32.IsIconic.argtypes = [wintypes.HWND]
        self.user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
        ]
        self.user32.GetClientRect.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.RECT)
        ]
        self.user32.ClientToScreen.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.POINT)
        ]

        self.record_process = None
        self.record_log = None
        self.current_video = None
        self.recording_life = None
        self.record_started_mono = None
        self.record_started_wall = None
        self.recording_auto = False
        self.game_window_title = ""
        self.hotkey_was_down = False

        self.settings, settings_problem = settings_core.load_settings(BASE_DIR)
        self.apply_settings()

        # War Thunder HUD message monitor
        self.battle = BattleTracker()
        self.life_tracker = LifeTracker(self.player_re)
        self._prev_map_battle = None
        self.diag_file = None
        self.diag_last_hud_hash = None
        self.api_connected = False
        self.api_last_error = ""
        self.event_seen = set()
        self.event_episodes = {}
        self.event_episode_order = []
        self._episode_records = {}
        self.player_kill_times = []

        self.video_folder.mkdir(parents=True, exist_ok=True)

        self.build_interface()
        if settings_problem:
            QTimer.singleShot(
                0, lambda: QMessageBox.warning(self, "Настройки", settings_problem)
            )

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_game)
        self.timer.timeout.connect(self.check_recording)
        self.timer.start(3000)

        self.hud_timer = QTimer(self)
        self.hud_timer.timeout.connect(self.poll_hud_messages)
        self.hud_timer.start(1000)

        self.hotkey_timer = QTimer(self)
        self.hotkey_timer.timeout.connect(self.check_hotkey)
        self.hotkey_timer.start(50)

    def apply_settings(self):
        """Copy values from self.settings to the fields the program uses."""
        values = self.settings
        self.player_nick = str(values["player_nick"]).strip()
        self.player_clan_tag = str(values["player_clan_tag"]).strip()
        self.player_display_name = settings_core.display_name(values)
        # The game names the player "Игрок (...)" in /hudmsg; the nick is kept too.
        self.player_re = make_player_regex(self.player_nick)
        if hasattr(self, "life_tracker"):
            self.life_tracker.player_re = self.player_re
        launcher = str(values["launcher_path"]).strip()
        self.launcher_path = Path(launcher) if launcher else None
        self.video_folder = settings_core.resolve_folder(
            values, "video_folder", BASE_DIR
        )

    def open_settings(self):
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() != QDialog.Accepted:
            return
        new_values = dict(self.settings)
        new_values.update(dialog.result_values)
        try:
            settings_core.save_settings(BASE_DIR, new_values)
        except OSError as error:
            QMessageBox.critical(
                self, "Настройки не сохранены", f"Не удалось записать файл:\n{error}"
            )
            return
        self.settings = new_values
        self.apply_settings()
        try:
            self.video_folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            QMessageBox.warning(
                self, "Папка записей",
                f"Настройки сохранены, но папку записей создать не удалось:\n{error}"
            )
        self.event_api_status.setText(
            f"Настройки сохранены | Игрок: {self.player_display_name}"
        )
        self.event_api_status.setStyleSheet("color: #aaaaaa;")

    def build_interface(self):
        central = QWidget()
        self.setCentralWidget(central)

        root = QHBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # Left navigation is scrollable independently from the work area.
        sidebar_frame = QFrame()
        sidebar_frame.setObjectName("panel")
        sidebar_frame.setFixedWidth(220)
        sidebar_outer = QVBoxLayout(sidebar_frame)
        sidebar_outer.setContentsMargins(8, 8, 8, 8)

        sidebar_scroll = QScrollArea()
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setFrameShape(QFrame.NoFrame)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sidebar_content = QWidget()
        sidebar = QVBoxLayout(sidebar_content)
        sidebar.setContentsMargins(4, 4, 4, 4)
        sidebar.setSpacing(8)

        title = QLabel("AI GAMING\nCLIPS")
        title.setStyleSheet(
            "font-size: 20pt; font-weight: bold; color: white; padding: 8px;"
        )
        sidebar.addWidget(title)

        menu_buttons = [
            "Главная", "Анализ боя",
            "Редактор видео", "Библиотека мемов",
            "Звуки и эффекты", "Музыка", "Настройки AI",
            "История роликов", "Настройки программы"
        ]
        for name in menu_buttons:
            button = QPushButton(name)
            button.setMinimumHeight(40)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.clicked.connect(
                lambda checked=False, n=name: self.show_section(n)
            )
            sidebar.addWidget(button)
        sidebar.addStretch(1)
        sidebar_scroll.setWidget(sidebar_content)
        sidebar_outer.addWidget(sidebar_scroll)
        root.addWidget(sidebar_frame)

        # Two-column workspace prevents the main controls from being pushed
        # below the fold by the event lists.
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(10)
        root.addLayout(main, 1)

        heading = QLabel("Панель управления")
        heading.setObjectName("title")
        main.addWidget(heading)

        self.game_status = QLabel("War Thunder: проверка...")
        self.game_status.setObjectName("status")
        self.game_status.setMinimumHeight(34)
        main.addWidget(self.game_status)

        columns = QHBoxLayout()
        columns.setSpacing(10)
        main.addLayout(columns, 1)

        # Left column: game controls, followed by recording.
        left_column = QVBoxLayout()
        left_column.setSpacing(10)
        columns.addLayout(left_column, 4)

        game_panel = QFrame()
        game_panel.setObjectName("panel")
        game_layout = QVBoxLayout(game_panel)
        game_layout.setContentsMargins(12, 10, 12, 10)
        game_layout.setSpacing(8)
        game_layout.addWidget(QLabel("ЗАПУСК И УПРАВЛЕНИЕ ИГРОЙ"))

        game_buttons = QHBoxLayout()
        launch_button = QPushButton("Запустить Gaijin Launcher")
        launch_button.clicked.connect(self.launch_game)
        focus_button = QPushButton("Активировать War Thunder")
        focus_button.clicked.connect(self.focus_game)
        game_buttons.addWidget(launch_button)
        game_buttons.addWidget(focus_button)
        game_layout.addLayout(game_buttons)

        left_column.addWidget(game_panel)

        record_panel = QFrame()
        record_panel.setObjectName("panel")
        record_layout = QVBoxLayout(record_panel)
        record_layout.setContentsMargins(12, 10, 12, 10)
        record_layout.setSpacing(8)
        record_layout.addWidget(QLabel("ВИДЕОЗАПИСЬ"))

        self.record_status = QLabel("Запись не ведётся")
        self.record_status.setStyleSheet("color: #aaaaaa;")
        self.record_status.setWordWrap(True)
        record_layout.addWidget(self.record_status)

        self.auto_life_record_checkbox = QCheckBox(
            "Автоматически записывать каждую игровую жизнь (от 15 секунд)"
        )
        self.auto_life_record_checkbox.setChecked(True)
        self.auto_life_record_checkbox.setToolTip(
            "Запись начинается при LIFE_START и завершается при LIFE_END. "
            "Короткие жизни не сохраняются."
        )
        record_layout.addWidget(self.auto_life_record_checkbox)

        self.audio_record_status = QLabel(
            "Игровой звук: следующий подэтап. Микрофон не записывается."
        )
        self.audio_record_status.setStyleSheet("color: #aaaaaa;")
        self.audio_record_status.setWordWrap(True)
        record_layout.addWidget(self.audio_record_status)

        record_buttons = QHBoxLayout()
        self.start_button = QPushButton("● НАЧАТЬ ЗАПИСЬ")
        self.start_button.setObjectName("record")
        self.start_button.setMinimumHeight(42)
        self.start_button.clicked.connect(self.start_recording)

        self.stop_button = QPushButton("■ ОСТАНОВИТЬ ЗАПИСЬ")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(42)
        self.stop_button.clicked.connect(self.stop_recording)
        self.stop_button.setEnabled(False)
        record_buttons.addWidget(self.start_button)
        record_buttons.addWidget(self.stop_button)
        record_layout.addLayout(record_buttons)

        self.folder_button = QPushButton("Открыть папку с видео")
        self.folder_button.clicked.connect(self.open_video_folder)
        record_layout.addWidget(self.folder_button)
        left_column.addWidget(record_panel)
        left_column.addStretch(1)

        # Right column: live events and automatic clip shortlist.
        right_column = QVBoxLayout()
        right_column.setSpacing(10)
        columns.addLayout(right_column, 6)

        event_panel = QFrame()
        event_panel.setObjectName("panel")
        event_layout = QVBoxLayout(event_panel)
        event_layout.setContentsMargins(12, 10, 12, 10)
        event_layout.setSpacing(6)
        event_layout.addWidget(QLabel("МОНИТОР СОБЫТИЙ WAR THUNDER"))

        self.event_api_status = QLabel(
            f"Ожидание игрового API | Игрок: {self.player_display_name}"
        )
        self.event_api_status.setStyleSheet("color: #aaaaaa;")
        self.event_api_status.setWordWrap(True)
        event_layout.addWidget(self.event_api_status)

        self.life_status = QLabel("Жизнь: нет данных")
        self.life_status.setStyleSheet("color: #aaaaaa;")
        self.life_status.setWordWrap(True)
        event_layout.addWidget(self.life_status)

        self.event_list = QListWidget()
        self.event_list.setMinimumHeight(75)
        event_layout.addWidget(self.event_list)

        self.diag_checkbox = QCheckBox(
            "Диагностика: сохранять сырые ответы игры (папка diagnostics)"
        )
        self.diag_checkbox.toggled.connect(self.set_diagnostics)
        event_layout.addWidget(self.diag_checkbox)

        event_layout.addWidget(QLabel("АВТОМАТИЧЕСКИЙ ОТБОР ЛУЧШИХ КЛИПОВ"))
        self.clip_candidate_status = QLabel(
            "Пока нет подходящих эпизодов. Порог отбора: 40/100."
        )
        self.clip_candidate_status.setStyleSheet("color: #aaaaaa;")
        self.clip_candidate_status.setWordWrap(True)
        event_layout.addWidget(self.clip_candidate_status)

        self.clip_candidate_list = QListWidget()
        self.clip_candidate_list.setMinimumHeight(75)
        event_layout.addWidget(self.clip_candidate_list)
        right_column.addWidget(event_panel, 1)

    def show_section(self, name):
        if name == "Настройки программы":
            self.open_settings()
            return
        QMessageBox.information(
            self,
            "AI Gaming Clips",
            f"Раздел «{name}» будет реализован на следующих этапах."
        )

    def launch_game(self):
        if self.launcher_path is None or not self.launcher_path.exists():
            QMessageBox.warning(
                self, "Ошибка",
                f"Не найден файл лаунчера:\n{self.launcher_path or '(путь не задан)'}\n\n"
                "Укажите путь в «Настройки программы»."
            )
            return

        try:
            subprocess.Popen(
                [str(self.launcher_path)],
                cwd=str(self.launcher_path.parent)
            )
            self.game_status.setText(
                "Gaijin Launcher запущен. Ожидаем игру..."
            )
        except Exception as error:
            QMessageBox.critical(self, "Ошибка запуска", str(error))

    def check_game(self):
        try:
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq aces.exe"],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            if "aces.exe" in result.stdout.lower():
                self.game_status.setText("War Thunder: запущен")
            else:
                self.game_status.setText("War Thunder: не запущен")

        except Exception:
            self.game_status.setText("Не удалось проверить игру")

    def find_game_window(self):
        windows = gw.getWindowsWithTitle("War Thunder")
        return windows[0] if windows else None

    def activate_game_window(self):
        window = self.find_game_window()

        if window is None:
            raise RuntimeError("Окно War Thunder не найдено.")

        hwnd = window._hWnd

        if window.isMinimized:
            self.user32.ShowWindow(hwnd, SW_RESTORE)

        window.activate()
        self.user32.BringWindowToTop(hwnd)
        self.user32.SetForegroundWindow(hwnd)

        return hwnd

    def focus_game(self):
        try:
            hwnd = self.activate_game_window()
            foreground = self.user32.GetForegroundWindow()

            if foreground == hwnd:
                self.game_status.setText(
                    "War Thunder находится на переднем плане."
                )
            else:
                self.game_status.setText(
                    "Запрос активации отправлен. Проверь активное окно."
                )

        except Exception as error:
            QMessageBox.warning(self, "Ошибка", str(error))

    def _to_int_id(self, value, fallback=-1):
        try:
            return int(value)
        except (TypeError, ValueError):
            return fallback

    def _is_player_message(self, message):
        """Match our exact nickname token, with or without the clan prefix.

        War Thunder's HUD API currently renders the player as
        "-89rus- KS_51". The clan tag is useful for display, while the
        nickname token is the stable match key. Unicode-aware word
        boundaries prevent accidental matches inside another player's name.
        """
        if not message:
            return False
        return self.player_re.search(str(message)) is not None

    def _classify_hud_message(self, message):
        """Return event class, importance score and whether it is terminal."""
        text = str(message).casefold()
        rules = [
            (("уничтожил", "уничтожен", "сбил", "сбит", "destroy", "kill"),
             "Уничтожение", 85, True),
            (("фатальн", "fatal"), "Фатальное повреждение", 80, False),
            (("разбился", "разбил", "crash"), "Крушение", 75, True),
            (("поджёг", "поджег", "пожар", "fire"), "Поджог", 70, False),
            (("критическ", "critical"), "Критическое повреждение", 65, False),
            (("нанёс", "нанес", "попал", "hit"), "Попадание", 40, False),
            (("потерял связь", "disconnect"), "Потеря связи", 15, False),
            (("получил", "награда", "award"), "Награда", 20, False),
        ]
        for needles, label, score, terminal in rules:
            if any(word in text for word in needles):
                return label, score, terminal
        return "Событие", 10, False

    def _event_episode_identity(self, message):
        """Build a conservative grouping key for messages about one encounter."""
        text = str(message)
        own_match = self.player_re.search(text)
        if not own_match:
            return None

        action_pattern = re.compile(
            r"сбил|сбит|подж[её]г|нан[её]с|попал|критическ\w*|фатальн\w*|"
            r"уничтожил|уничтожен|разбил\w*|потерял связь|kill|destroy|hit|fire|fatal|critical",
            re.IGNORECASE
        )
        action = action_pattern.search(text)
        if not action:
            return None

        # If the player's nickname occurs after the action verb, the player is
        # the target; otherwise the player is the actor.
        role = "target" if own_match.start() > action.start() else "actor"
        if role == "actor":
            opponent_text = text[action.end():]
        else:
            opponent_text = text[:action.start()]

        opponent_text = re.sub(r"\([^)]*\)", " ", opponent_text)
        opponent_text = re.sub(
            rf"(?<![\w]){re.escape(self.player_clan_tag)}(?![\w])", " ",
            opponent_text, flags=re.IGNORECASE
        ) if self.player_clan_tag else opponent_text
        opponent_text = self.player_re.sub(" ", opponent_text)
        opponent_text = re.sub(r"\[ии\]", " ", opponent_text, flags=re.IGNORECASE)
        opponent_text = re.sub(
            r"критическ\w*\s+поврежден\w*|фатальн\w*\s+поврежден\w*|"
            r"поврежден\w*|critical\s+damage|fatal\s+damage",
            " ", opponent_text, flags=re.IGNORECASE
        )
        opponent_text = re.sub(r"[^\wА-Яа-яЁё-]+", " ", opponent_text)
        opponent_text = " ".join(opponent_text.casefold().split())
        if not opponent_text:
            opponent_text = "unknown"
        return role, opponent_text[:100]

    def _calculate_spectacle_score(self, record):
        """Calculate a transparent 0-100 score from HUD-confirmed signals."""
        category = record.get("category", "Событие")
        role = record.get("role", "unknown")
        base = int(record.get("base_score", 10))

        # Being the attacker is generally more clip-worthy than being destroyed,
        # but defensive/death episodes still retain a meaningful score.
        if role == "target":
            target_adjustments = {
                "Уничтожение": 45,
                "Крушение": 45,
                "Фатальное повреждение": 65,
                "Поджог": 55,
                "Критическое повреждение": 45,
                "Попадание": 30,
            }
            base = target_adjustments.get(category, min(base, 35))

        categories = record.get("categories", {category})
        combo_bonus = min(12, max(0, len(categories) - 1) * 4)
        streak_bonus = min(20, max(0, int(record.get("streak_count", 0)) - 1) * 5)
        total = min(100, base + combo_bonus + streak_bonus)

        reasons = [f"база {base}"]
        if combo_bonus:
            reasons.append(f"развитие эпизода +{combo_bonus}")
        if streak_bonus:
            reasons.append(f"серия уничтожений +{streak_bonus}")
        if role == "target":
            reasons.append("игрок стал целью")
        elif role == "actor":
            reasons.append("игрок атаковал")
        return total, reasons

    def _clip_selection_label(self, score):
        """Return the automatic clip-selection tier for a spectacle score."""
        if score >= CLIP_PRIORITY_THRESHOLD:
            return "ПРИОРИТЕТНЫЙ КЛИП"
        if score >= CLIP_CANDIDATE_THRESHOLD:
            return "ХОРОШИЙ КАНДИДАТ"
        if score >= CLIP_RESERVE_THRESHOLD:
            return "РЕЗЕРВ"
        return "НЕ ОТБИРАТЬ"

    def _refresh_clip_candidates(self):
        """Show the strongest HUD-scored episodes first; never create video files here."""
        if not hasattr(self, "clip_candidate_list"):
            return

        candidates = [
            (key, record)
            for key, record in self._episode_records.items()
            if int(record.get("score", 0)) >= CLIP_RESERVE_THRESHOLD
        ]
        candidates.sort(
            key=lambda pair: (
                int(pair[1].get("score", 0)),
                float(pair[1].get("first_time") or 0)
            ),
            reverse=True
        )

        self.clip_candidate_list.clear()
        for episode_key, record in candidates[:10]:
            score = int(record.get("score", 0))
            tier = self._clip_selection_label(score)
            role_label = "ТВОЯ АТАКА" if record.get("role") == "actor" else (
                "ТЫ — ЦЕЛЬ" if record.get("role") == "target" else "СОБЫТИЕ"
            )
            first_time = record.get("first_time")
            time_label = f"{first_time:g} сек." if first_time is not None else "время неизвестно"
            description = record.get("category", "Событие")
            line = f"{score:>3}/100 | {tier} | {role_label} | {time_label} | {description}"
            item = QListWidgetItem(line)
            item.setData(Qt.ItemDataRole.UserRole, episode_key)
            item.setToolTip("Сообщения эпизода:\n" + "\n".join(record.get("messages", [])))
            self.clip_candidate_list.addItem(item)

        priority_count = sum(
            1 for _, record in candidates
            if int(record.get("score", 0)) >= CLIP_PRIORITY_THRESHOLD
        )
        good_count = sum(
            1 for _, record in candidates
            if CLIP_CANDIDATE_THRESHOLD <= int(record.get("score", 0)) < CLIP_PRIORITY_THRESHOLD
        )
        reserve_count = sum(
            1 for _, record in candidates
            if CLIP_RESERVE_THRESHOLD <= int(record.get("score", 0)) < CLIP_CANDIDATE_THRESHOLD
        )
        self.clip_candidate_status.setText(
            f"Отобрано: {len(candidates)} | Приоритетных: {priority_count} | "
            f"Кандидатов: {good_count} | В резерве: {reserve_count} | "
            f"Показаны лучшие 10"
        )

    def _add_event_to_episode(self, source_name, item_id, message, battle_time):
        category, base_score, terminal = self._classify_hud_message(message)
        try:
            seconds = float(battle_time)
        except (TypeError, ValueError):
            seconds = None

        identity = self._event_episode_identity(message)
        role = identity[0] if identity else "unknown"
        episode_key = None
        if identity is not None and seconds is not None:
            # Terminal events always start a fresh episode. This prevents two
            # consecutive kills of identical AI aircraft from being merged.
            previous_key = self.event_episodes.get(identity)
            previous = previous_key and self._episode_records.get(previous_key)
            if previous and not previous["terminal"] and 0 <= seconds - previous["last_time"] <= 12:
                episode_key = previous_key

        if not hasattr(self, "_episode_records"):
            self._episode_records = {}
        if not hasattr(self, "player_kill_times"):
            self.player_kill_times = []

        if episode_key is None:
            streak_count = 0
            if role == "actor" and category == "Уничтожение" and seconds is not None:
                # Count confirmed player kills within a rolling 60-second window.
                self.player_kill_times = [
                    value for value in self.player_kill_times
                    if 0 <= seconds - value <= 60
                ]
                self.player_kill_times.append(seconds)
                streak_count = len(self.player_kill_times)

            episode_key = f"b{self.battle.battle_id}:{source_name}:{item_id}"
            record = {
                "identity": identity,
                "role": role,
                "first_time": seconds,
                "last_time": seconds,
                "category": category,
                "base_score": base_score,
                "score": base_score,
                "terminal": terminal,
                "count": 1,
                "messages": [message],
                "source_ids": [f"{source_name}:{item_id}"],
                "categories": {category},
                "streak_count": streak_count,
                "score_reasons": [],
            }
            self._episode_records[episode_key] = record
            self.event_episode_order.insert(0, episode_key)
            if identity is not None:
                self.event_episodes[identity] = episode_key
        else:
            record = self._episode_records[episode_key]
            record["last_time"] = seconds
            record["count"] += 1
            record["messages"].append(message)
            record["source_ids"].append(f"{source_name}:{item_id}")
            record.setdefault("categories", set()).add(category)
            if base_score > record["base_score"]:
                record["base_score"] = base_score
                record["category"] = category
            record["terminal"] = terminal

        record = self._episode_records[episode_key]
        record["score"], record["score_reasons"] = self._calculate_spectacle_score(record)
        self._refresh_clip_candidates()
        level = "КРИТИЧЕСКОЕ" if record["score"] >= 85 else (
            "ВЫСОКОЕ" if record["score"] >= 65 else (
                "СРЕДНЕЕ" if record["score"] >= 35 else "НИЗКОЕ"
            )
        )
        role_label = "ТВОЯ АТАКА" if role == "actor" else (
            "ТЫ — ЦЕЛЬ" if role == "target" else "СОБЫТИЕ"
        )
        time_label = f"{record['first_time']:g}" if record["first_time"] is not None else str(battle_time)
        latest_message = record["messages"][-1]
        streak_label = f" | серия: {record['streak_count']}" if record.get("streak_count", 0) > 1 else ""
        summary = (
            f"[{time_label} сек.] {role_label} | {level} | "
            f"ЗРЕЛИЩНОСТЬ: {record['score']}/100{streak_label} | "
            f"{record['category']} | сообщений: {record['count']} | {latest_message}"
        )

        existing_item = None
        for index in range(self.event_list.count()):
            candidate = self.event_list.item(index)
            if candidate.data(Qt.ItemDataRole.UserRole) == episode_key:
                existing_item = candidate
                break

        if existing_item is not None:
            existing_item.setText(summary)
        else:
            self.event_list.insertItem(0, summary)
            existing_item = self.event_list.item(0)
        existing_item.setData(Qt.ItemDataRole.UserRole, episode_key)
        existing_item.setToolTip("Причины оценки: " + "; ".join(record["score_reasons"]))

        while self.event_list.count() > 30:
            self.event_list.takeItem(self.event_list.count() - 1)

        try:
            log_path = BASE_DIR / "event_monitor.log"
            with open(log_path, "a", encoding="utf-8") as log:
                log.write(
                    f"{datetime.now():%Y-%m-%d %H:%M:%S} | EPISODE={episode_key} | "
                    f"{source_name} | id={item_id} | {category} | "
                    f"spectacle={record['score']}/100 | role={role} | "
                    f"reasons={'; '.join(record['score_reasons'])} | {message}\n"
                )
        except OSError:
            pass

        # Bound in-memory history for long sessions.
        while len(self.event_episode_order) > 500:
            old_key = self.event_episode_order.pop()
            old_record = self._episode_records.pop(old_key, None)
            if old_record and old_record.get("identity") in self.event_episodes:
                if self.event_episodes.get(old_record["identity"]) == old_key:
                    self.event_episodes.pop(old_record["identity"], None)

    def _http_get_text(self, url, timeout):
        request = urllib.request.Request(
            url, headers={"User-Agent": f"AI-Gaming-Clips/{APP_VERSION}"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8-sig")

    def reset_battle_state(self, reason):
        """Forget everything that belongs to the previous battle."""
        self.event_seen.clear()
        self.event_episodes.clear()
        self.event_episode_order.clear()
        self._episode_records.clear()
        self.player_kill_times.clear()
        self.event_list.clear()
        self._refresh_clip_candidates()
        try:
            with open(BASE_DIR / "event_monitor.log", "a", encoding="utf-8") as log:
                log.write(
                    f"{datetime.now():%Y-%m-%d %H:%M:%S} | NEW_BATTLE="
                    f"{self.battle.battle_id} | {reason}\n"
                )
        except OSError:
            pass

    def set_diagnostics(self, enabled):
        if enabled:
            try:
                DIAG_FOLDER.mkdir(parents=True, exist_ok=True)
                name = f"telemetry_{datetime.now():%Y-%m-%d_%H-%M-%S}.jsonl"
                self.diag_file = open(DIAG_FOLDER / name, "a", encoding="utf-8")
                self.diag_last_hud_hash = None
            except OSError as error:
                self.diag_file = None
                self.diag_checkbox.blockSignals(True)
                self.diag_checkbox.setChecked(False)
                self.diag_checkbox.blockSignals(False)
                QMessageBox.warning(self, "Диагностика", str(error))
        else:
            self._close_diag_file()

    def _close_diag_file(self):
        if self.diag_file is not None:
            try:
                self.diag_file.close()
            except OSError:
                pass
            self.diag_file = None

    def _diag_write(self, endpoint, ok, raw):
        if self.diag_file is None:
            return
        line = {
            "wall": datetime.now().isoformat(timespec="milliseconds"),
            "mono": round(time.monotonic(), 3),
            "battle_id": self.battle.battle_id,
            "endpoint": endpoint,
            "ok": ok,
            "raw": raw,
        }
        try:
            self.diag_file.write(json.dumps(line, ensure_ascii=False) + "\n")
            self.diag_file.flush()
        except OSError:
            self._close_diag_file()

    def _diag_poll(self, hud_raw):
        """Diagnostic mode: raw answers of the game API, about once per second."""
        if self.diag_file is None:
            return
        # /hudmsg returns the whole history, so save it only when it changes.
        digest = hashlib.sha1(hud_raw.encode("utf-8")).hexdigest()
        if digest != self.diag_last_hud_hash:
            self.diag_last_hud_hash = digest
            self._diag_write("hudmsg", True, hud_raw)
        for endpoint in DIAG_ENDPOINTS:
            try:
                raw = self._http_get_text(API_BASE_URL + endpoint, 0.4)
                self._diag_write(endpoint, True, raw)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
                self._diag_write(endpoint, False, str(error))

    def _life_log(self, text):
        try:
            with open(BASE_DIR / "event_monitor.log", "a", encoding="utf-8") as log:
                log.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} | {text}\n")
        except OSError:
            pass

    def _fetch_game_state(self):
        """Read map_info (in battle?), map_obj (alive?) and indicators.

        Returns None if map_info is unreadable, else a dict with keys
        battle (bool), alive (True / False / None), vehicle ((army, type) / None).
        In the hangar only map_info is requested.
        """
        try:
            battle = parse_map_info(
                self._http_get_text(API_BASE_URL + "map_info.json", 0.4)
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None
        if battle is None:
            return None
        state = {"battle": battle, "alive": None, "vehicle": None}
        if not battle:
            return state
        try:
            state["alive"] = parse_player_alive(
                self._http_get_text(API_BASE_URL + "map_obj.json", 0.6)
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            state["alive"] = None
        try:
            state["vehicle"] = vehicle_key(json.loads(
                self._http_get_text(API_BASE_URL + "indicators", 0.4)
            ))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            state["vehicle"] = None
        return state

    def _poll_life(self, api_ok, hud_items, now, state):
        """Feed the life tracker (stage 4); it never stops the program."""
        try:
            api_ok = bool(api_ok and state is not None)
            army_names = {"tank": "танк", "air": "самолёт"}
            if api_ok:
                events = self.life_tracker.feed(
                    now, True, state["battle"], state["alive"],
                    state["vehicle"], hud_items
                )
            else:
                events = self.life_tracker.feed(now, False, None, None, None)
            for kind, life in events:
                name = f"{army_names.get(life['army'], life['army'])} {life['type']}"
                if kind == "start":
                    self._life_log(f"LIFE_START n={life['n']} | {name}")
                    if (hasattr(self, "auto_life_record_checkbox")
                            and self.auto_life_record_checkbox.isChecked()):
                        self.start_recording(life=life)
                else:
                    self._life_log(
                        f"LIFE_END n={life['n']} | {name} | {life['reason']} | "
                        f"{life['duration']:.0f} с | "
                        f"{'сохранять' if life['kept'] else 'короче 15 с, не сохранять'}"
                        f" | время гибели в бою: {life['death_time']}"
                    )
                    self.finish_life_recording(life)
            current = self.life_tracker.current
            if current is not None:
                name = f"{army_names.get(current['army'], current['army'])} {current['type']}"
                tail = " (гибель, дописываем хвост)" if self.life_tracker._pending else ""
                self.life_status.setText(
                    f"Жизнь №{current['n']}: {name} | идёт {now - current['start']:.0f} с{tail}"
                )
                self.life_status.setStyleSheet("color: #55d68b;")
            elif not api_ok:
                self.life_status.setText("Жизнь: нет данных от игры")
                self.life_status.setStyleSheet("color: #aaaaaa;")
            elif self.life_tracker.in_battle:
                self.life_status.setText(
                    "Жизнь: в бою, игрок не жив или ещё не возродился (ждём спавн)"
                )
                self.life_status.setStyleSheet("color: #ffb454;")
            else:
                self.life_status.setText("Жизнь: вне боя (ангар)")
                self.life_status.setStyleSheet("color: #aaaaaa;")
        except Exception as error:  # a life-tracker bug must not stop monitoring
            self.life_status.setText(f"Жизнь: ошибка модуля ({error})")
            self.life_status.setStyleSheet("color: #ff626b;")

    def poll_hud_messages(self):
        """Read messages from the War Thunder local HUD API.

        The full list is requested every time (lastEvt=-1, lastDmg=-1), so
        stale cursors from a previous battle cannot hide new messages.
        Duplicates are removed per battle.
        """
        url = f"{HUDMSG_URL}?lastEvt=-1&lastDmg=-1"
        now = time.monotonic()

        try:
            raw = self._http_get_text(url, 0.7)
            payload = json.loads(raw)

            if not isinstance(payload, dict):
                raise ValueError("API вернул данные неожиданного формата")

            self.api_connected = True
            self.api_last_error = ""
            events = payload.get("events", []) or []
            damage = payload.get("damage", []) or []

            state = self._fetch_game_state()
            # The map becomes available when a battle loads: everything in the
            # message list belongs to earlier battles (ids and the list are kept
            # by the game, and a new battle can start with a late first message).
            if state is not None:
                if state["battle"] and self._prev_map_battle is False:
                    self.reset_battle_state(self.battle.force_new(events, damage))
                self._prev_map_battle = state["battle"]

            reason = self.battle.update(events, damage, now)
            if reason:
                self.reset_battle_state(reason)

            # The game keeps old messages between battles: use only the
            # messages of the current battle.
            combined = []
            for source_name, items in (("events", events), ("damage", damage)):
                for item in items:
                    if (isinstance(item, dict)
                            and self.battle.is_current(source_name, item.get("id"))):
                        combined.append((source_name, item))

            combined.sort(
                key=lambda pair: (
                    self._to_int_id(pair[1].get("time"), 0),
                    self._to_int_id(pair[1].get("id"), 0)
                )
            )

            new_count = 0
            for source_name, item in combined:
                message = str(item.get("msg", "")).strip()
                if not message:
                    continue

                # API messages can concern any participant. Keep messages
                # where our exact nickname appears as actor or as target.
                if not self._is_player_message(message):
                    continue

                item_id = str(item.get("id", "?"))
                unique_key = (
                    self.battle.battle_id, source_name, item_id, message
                )
                if unique_key in self.event_seen:
                    continue
                self.event_seen.add(unique_key)
                new_count += 1

                battle_time = item.get("time", "?")
                self._add_event_to_episode(
                    source_name, item_id, message, battle_time
                )

            self.event_api_status.setText(
                f"API подключён | Игрок: {self.player_display_name} | "
                f"Бой №{self.battle.battle_id} | "
                f"Эпизодов: {len(self._episode_records)} | "
                f"Новых событий игрока: {new_count}"
            )
            self.event_api_status.setStyleSheet("color: #55d68b;")

            self._diag_poll(raw)
            self._poll_life(
                True,
                [item for source_name, item in combined],
                now, state
            )

        except (urllib.error.URLError, TimeoutError, OSError, ValueError,
                json.JSONDecodeError) as error:
            self.api_connected = False
            self._poll_life(False, [], now, None)
            error_text = str(error)
            if error_text != self.api_last_error:
                self.api_last_error = error_text
                self.event_api_status.setText(
                    "Игровой API пока недоступен. Запусти War Thunder; "
                    "монитор подключится автоматически."
                )
                self.event_api_status.setStyleSheet("color: #ffb454;")

    def find_game_capture_region(self):
        """Client area of the War Thunder window as (x, y, w, h), or None.

        The window is found by the process aces.exe, not by its title, so
        a browser tab called "War Thunder" is never picked by mistake.
        """
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {GAME_PROCESS_NAME}",
                 "/FO", "CSV", "/NH"],
                capture_output=True, text=True, errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW
            )
        except Exception:
            return None
        pids = set(parse_tasklist_pids(result.stdout, GAME_PROCESS_NAME))
        if not pids:
            return None

        found = []
        enum_proc_type = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
        )

        def callback(hwnd, lparam):
            if not self.user32.IsWindowVisible(hwnd):
                return True
            if self.user32.IsIconic(hwnd):
                return True
            pid = wintypes.DWORD()
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in pids:
                return True
            rect = wintypes.RECT()
            if not self.user32.GetClientRect(hwnd, ctypes.byref(rect)):
                return True
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            if width <= 0 or height <= 0:
                return True
            point = wintypes.POINT(0, 0)
            if not self.user32.ClientToScreen(hwnd, ctypes.byref(point)):
                return True
            title_buf = ctypes.create_unicode_buffer(512)
            self.user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
            found.append((width * height, point.x, point.y, width, height,
                          title_buf.value))
            return True

        self.user32.EnumWindows.argtypes = [enum_proc_type, wintypes.LPARAM]
        self.user32.EnumWindows(enum_proc_type(callback), 0)
        if not found:
            return None

        found.sort(reverse=True)
        _, left, top, width, height, title = found[0]
        self.game_window_title = title.strip()
        # Virtual screen = all monitors together.
        bounds = (
            self.user32.GetSystemMetrics(76), self.user32.GetSystemMetrics(77),
            self.user32.GetSystemMetrics(78), self.user32.GetSystemMetrics(79),
        )
        if bounds[2] <= 0 or bounds[3] <= 0:
            bounds = None
        return compute_capture_region(left, top, width, height, bounds)

    def start_recording(self, life=None):
        """Start a manual recording or an automatic recording for one life."""
        automatic = life is not None
        if self.record_process is not None:
            if automatic:
                self._life_log(
                    f"AUTO_RECORD_SKIP n={life.get('n')} | уже идёт другая запись"
                )
                self.record_status.setText(
                    "Автозапись пропущена: уже выполняется другая запись."
                )
                self.record_status.setStyleSheet("color: #ffb454;")
            else:
                QMessageBox.warning(self, "Запись", "Запись уже выполняется.")
            return False

        if not FFMPEG_PATH.exists():
            message = f"Не найден FFmpeg:\n{FFMPEG_PATH}"
            if automatic:
                self.record_status.setText("Автозапись: FFmpeg не найден.")
                self.record_status.setStyleSheet("color: #ff626b;")
                self._life_log(f"AUTO_RECORD_ERROR n={life.get('n')} | FFmpeg не найден")
            else:
                QMessageBox.critical(self, "FFmpeg не найден", message)
            return False

        try:
            self.video_folder.mkdir(parents=True, exist_ok=True)
            free_bytes, disk_state = recording_core.disk_space_status(self.video_folder)
        except OSError as error:
            message = f"Папка записей недоступна:\n{self.video_folder}\n{error}"
            if automatic:
                self.record_status.setText("Автозапись: папка недоступна.")
                self.record_status.setStyleSheet("color: #ff626b;")
                self._life_log(f"AUTO_RECORD_ERROR n={life.get('n')} | {error}")
            else:
                QMessageBox.critical(self, "Папка записей", message)
            return False

        if disk_state == "blocked":
            message = (
                "Запись заблокирована: свободно "
                f"{recording_core.format_gib(free_bytes)}. "
                "Для начала записи требуется не менее 10 ГБ."
            )
            if automatic:
                self.record_status.setText(message)
                self.record_status.setStyleSheet("color: #ff626b;")
                self._life_log(f"AUTO_RECORD_BLOCKED n={life.get('n')} | {message}")
            else:
                QMessageBox.warning(self, "Недостаточно места", message)
            return False

        if disk_state == "warning" and not automatic:
            answer = QMessageBox.warning(
                self, "Мало места на диске",
                f"Свободно {recording_core.format_gib(free_bytes)}. "
                "При остатке менее 10 ГБ запись будет заблокирована.\n\nПродолжить?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if answer != QMessageBox.Yes:
                return False

        region = self.find_game_capture_region()
        title = self.game_window_title.strip()
        capture_desktop = False
        if not title and region is None:
            message = (
                "Окно War Thunder не найдено. Автоматическая запись не будет "
                "переключаться на весь рабочий стол."
                if automatic else
                "Не удалось определить окно War Thunder. Записать весь экран?"
            )
            if automatic:
                self.record_status.setText(message)
                self.record_status.setStyleSheet("color: #ffb454;")
                self._life_log(f"AUTO_RECORD_SKIP n={life.get('n')} | окно игры не найдено")
                return False
            answer = QMessageBox.question(
                self, "Окно игры не найдено", message,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if answer != QMessageBox.Yes:
                return False

        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        if automatic:
            life_name = (
                f"Life_{int(life.get('n', 0)):02d}_"
                f"{recording_core.safe_filename(life.get('army'))}_"
                f"{recording_core.safe_filename(life.get('type'))}"
            )
            video_name = f"{life_name}_{timestamp}.mp4"
        else:
            video_name = f"Gaming_Clips_{timestamp}.mp4"

        self.current_video = self.video_folder / video_name
        log_path = self.video_folder / f"record_{timestamp}.log"

        try:
            command = recording_core.build_video_command(
                FFMPEG_PATH, self.current_video,
                window_title=title or None,
                region=region if not title and not capture_desktop else None,
                capture_desktop=capture_desktop
            )
            capture_text = (
                f"окно War Thunder по заголовку: {title}"
                if title else
                (f"область окна {region[2]}x{region[3]}, x={region[0]}, y={region[1]}"
                 if region is not None else "весь экран (пользователь подтвердил вручную)")
            )
            self.record_log = open(log_path, "w", encoding="utf-8")
            self.record_log.write(f"# capture: {capture_text}\n")
            self.record_log.write("# audio: disabled in stage 5A; microphone is never captured\n")
            self.record_log.write(f"# disk_free_gib: {free_bytes / recording_core.GIB:.2f}\n")
            self.record_log.flush()
            self.record_process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=self.record_log,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            self.recording_auto = automatic
            self.recording_life = dict(life) if automatic else None
            self.record_started_mono = time.monotonic()
            self.record_started_wall = datetime.now().isoformat(timespec="milliseconds")

            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            disk_note = (
                f"\nПредупреждение: свободно {recording_core.format_gib(free_bytes)}."
                if disk_state == "warning" else ""
            )
            mode_text = f"\nЖизнь №{life.get('n')}" if automatic else ""
            self.record_status.setText(
                f"Идёт запись: {self.current_video.name}{mode_text}"
                f"\nЗахват: {capture_text}"
                f"\nОстановка: Ctrl + Alt + S{disk_note}"
            )
            self.record_status.setStyleSheet("color: #ff626b;")
            if automatic:
                self._life_log(
                    f"AUTO_RECORD_START n={life.get('n')} | "
                    f"mono={self.record_started_mono:.3f} | {self.current_video.name}"
                )
            self.showMinimized()
            return True

        except Exception as error:
            process = self.record_process
            self.record_process = None
            if process is not None:
                try:
                    process.kill()
                    process.wait(timeout=5)
                except Exception:
                    pass
            if self.record_log:
                self.record_log.close()
                self.record_log = None
            self.recording_life = None
            self.recording_auto = False
            message = f"Не удалось запустить запись: {error}"
            self.record_status.setText(message)
            self.record_status.setStyleSheet("color: #ff626b;")
            if automatic:
                self._life_log(f"AUTO_RECORD_ERROR n={life.get('n')} | {error}")
            else:
                QMessageBox.critical(self, "Ошибка записи", str(error))
            return False

    def finish_life_recording(self, life):
        """Stop only the automatic recording belonging to this exact life."""
        if (self.record_process is None or self.recording_life is None
                or self.recording_life.get("n") != life.get("n")):
            return
        self.recording_life.update(life)
        self.stop_recording(
            stop_reason="LIFE_END",
            discard=not bool(life.get("kept")),
            show_dialog=False
        )

    def check_hotkey(self):
        if self.record_process is None:
            self.hotkey_was_down = False
            return

        ctrl = bool(self.user32.GetAsyncKeyState(0x11) & 0x8000)
        alt = bool(self.user32.GetAsyncKeyState(0x12) & 0x8000)
        s_key = bool(self.user32.GetAsyncKeyState(0x53) & 0x8000)

        pressed = ctrl and alt and s_key

        if pressed and not self.hotkey_was_down:
            self.hotkey_was_down = True
            self.stop_recording()

        if not pressed:
            self.hotkey_was_down = False

    def stop_recording(self, stop_reason="manual", discard=False,
                       show_dialog=True):
        if self.record_process is None:
            return

        process = self.record_process
        stopped_mono = time.monotonic()
        stopped_wall = datetime.now().isoformat(timespec="milliseconds")
        stop_error = None

        try:
            if process.poll() is None:
                process.stdin.write(b"q\n")
                process.stdin.flush()
                process.wait(timeout=15)
        except Exception as error:
            stop_error = str(error)
            try:
                process.kill()
                process.wait(timeout=5)
            except Exception:
                pass

        self.record_process = None
        if self.record_log:
            try:
                self.record_log.close()
            except OSError:
                pass
            self.record_log = None

        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)

        video_path = self.current_video
        life = self.recording_life
        was_auto = self.recording_auto
        metadata_error = None

        if life is not None and video_path is not None:
            try:
                sidecar = recording_core.write_life_metadata(
                    video_path, life, self.record_started_mono, stopped_mono,
                    self.record_started_wall, stopped_wall, stop_reason
                )
                self._life_log(
                    f"AUTO_RECORD_STOP n={life.get('n')} | "
                    f"mono={stopped_mono:.3f} | sidecar={sidecar.name}"
                )
            except OSError as error:
                metadata_error = str(error)

        if discard and video_path is not None:
            try:
                if video_path.exists():
                    video_path.unlink()
                sidecar = video_path.with_suffix(".json")
                if sidecar.exists():
                    sidecar.unlink()
                self.record_status.setText(
                    f"Жизнь №{life.get('n') if life else '?'} короче 15 с: "
                    "видеофайл удалён, не сохранён."
                )
                self.record_status.setStyleSheet("color: #aaaaaa;")
                self._life_log(
                    f"AUTO_RECORD_DISCARD n={life.get('n') if life else '?'} | "
                    "жизнь короче 15 с"
                )
            except OSError as error:
                self.record_status.setText(
                    f"Не удалось удалить короткую запись: {error}"
                )
                self.record_status.setStyleSheet("color: #ff626b;")
        else:
            status = f"Запись завершена: {video_path.name if video_path else 'видео'}"
            if stop_error:
                status += f"\nОшибка остановки FFmpeg: {stop_error}"
            if metadata_error:
                status += f"\nНе удалось записать метаданные: {metadata_error}"
            self.record_status.setText(status)
            self.record_status.setStyleSheet(
                "color: #55d68b;" if not stop_error else "color: #ffb454;"
            )
            if show_dialog and not was_auto:
                QMessageBox.information(
                    self, "Запись завершена",
                    f"Видео сохранено:\n{video_path}"
                )

        self.recording_life = None
        self.recording_auto = False
        self.record_started_mono = None
        self.record_started_wall = None

    def check_recording(self):
        if self.record_process is not None:
            if self.record_process.poll() is not None:
                self.record_process = None

                if self.record_log:
                    self.record_log.close()
                    self.record_log = None

                self.start_button.setEnabled(True)
                self.stop_button.setEnabled(False)

                self.record_status.setText(
                    "Запись остановлена неожиданно. Проверьте файл и журнал FFmpeg."
                )
                self.record_status.setStyleSheet("color: #ffb454;")
                if self.recording_life is not None:
                    self._life_log(
                        f"AUTO_RECORD_CRASH n={self.recording_life.get('n')} | "
                        "процесс FFmpeg завершился до LIFE_END"
                    )
                self.recording_life = None
                self.recording_auto = False
                self.record_started_mono = None
                self.record_started_wall = None

    def open_video_folder(self):
        self.video_folder.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["explorer", str(self.video_folder)])

    def closeEvent(self, event):
        if self.record_process is not None:
            answer = QMessageBox.question(
                self,
                "Идёт запись",
                "Сейчас идёт запись. Остановить её и закрыть программу?",
                QMessageBox.Yes | QMessageBox.No
            )

            if answer == QMessageBox.No:
                event.ignore()
                return

            self.stop_recording()

        self._close_diag_file()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)

    window = AIGamingClips()
    window.show()

    sys.exit(app.exec())
