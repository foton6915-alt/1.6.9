"""AI Gaming Clips: logic without Qt and without Windows calls.

Kept separate so it can be tested without the game and the interface.
"""
import csv
import io

# A new message whose battle time is lower than the previous one by more than
# this is the first message of a new battle (see BattleTracker).
NEW_BATTLE_DROP_SEC = 30.0


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class BattleTracker:
    """Detects battles from /hudmsg answers.

    Facts from real logs (05.12.2026):
      - The game keeps the whole message list between battles, even in the
        hangar. Message ids do NOT restart in a new battle, they keep growing.
      - Message `time` (seconds of battle) restarts from 0 in a new battle.
      - The list is cut to about the last 130 messages.
    So a new battle is recognised when a NEW message (id above everything seen
    before) has a battle time more than NEW_BATTLE_DROP_SEC lower than the
    previous message. Ids going down means the game was restarted.
    first_id[source] is the first message id of the current battle; older
    messages belong to earlier battles and must be ignored (is_current).
    update() returns None or a text with the reason; the very first messages
    simply start battle number 1.
    """

    SOURCES = ("events", "damage")

    def __init__(self):
        self.battle_id = 0
        self.last_id = {}
        self.first_id = {}
        self.last_time = None

    @staticmethod
    def _items(source_items):
        result = []
        for item in source_items:
            if not isinstance(item, dict):
                continue
            item_id, item_time = _to_int(item.get("id")), _to_float(item.get("time"))
            if item_id is not None:
                result.append((item_id, item_time))
        result.sort()
        return result

    def force_new(self, events, damage):
        """New battle announced from outside (the game map became available).

        Everything already in the lists belongs to earlier battles. Needed
        because a new battle can start with a late first message whose time
        is not far below the previous battle's last time.
        """
        self.battle_id += 1
        self.last_time = None
        lists = {"events": self._items(events), "damage": self._items(damage)}
        for source in self.SOURCES:
            items = lists[source]
            if items:
                self.last_id[source] = items[-1][0]
                self.first_id[source] = items[-1][0] + 1
            else:
                self.first_id[source] = self.last_id.get(source, 0) + 1 if source in self.last_id else 0
        return "карта игры стала доступна (начало боя)"

    def is_current(self, source, item_id):
        item_id = _to_int(item_id)
        if item_id is None:
            return True
        return item_id >= self.first_id.get(source, 0)

    def update(self, events, damage, now=None):
        reason = None
        lists = {"events": self._items(events), "damage": self._items(damage)}
        for source in self.SOURCES:
            items = lists[source]
            if not items:
                continue
            top = items[-1][0]
            previous_top = self.last_id.get(source)
            if self.battle_id == 0:
                # First messages ever seen: find where the newest battle starts.
                self.battle_id = 1
                self.first_id[source] = items[0][0]
                previous_time = None
                for item_id, item_time in items:
                    if (item_time is not None and previous_time is not None
                            and item_time < previous_time - NEW_BATTLE_DROP_SEC):
                        self.first_id[source] = item_id
                    if item_time is not None:
                        previous_time = item_time
                self.last_time = previous_time
            elif previous_top is not None and top < previous_top:
                self.battle_id += 1
                self.first_id[source] = items[0][0]
                self.last_time = items[-1][1]
                reason = f"номер сообщения уменьшился ({previous_top} -> {top})"
            else:
                for item_id, item_time in items:
                    if previous_top is not None and item_id <= previous_top:
                        continue
                    if (item_time is not None and self.last_time is not None
                            and item_time < self.last_time - NEW_BATTLE_DROP_SEC):
                        self.battle_id += 1
                        reason = (f"время боя упало ({self.last_time:g} -> "
                                  f"{item_time:g}), новый бой")
                        for src in self.SOURCES:
                            self.first_id[src] = (
                                item_id if src == source
                                else (lists[src][-1][0] + 1 if lists[src] else 0)
                            )
                    if item_time is not None:
                        self.last_time = item_time
            self.last_id[source] = top
        return reason


def compute_capture_region(left, top, width, height, bounds=None, min_size=320):
    """Return (x, y, w, h) for gdigrab or None if the region is unusable.

    bounds = (x, y, w, h) of the virtual screen; the region is clipped to it.
    Width and height are made even (required by yuv420p / h264).
    """
    x, y, w, h = int(left), int(top), int(width), int(height)
    if bounds is not None:
        bx, by, bw, bh = bounds
        x2, y2 = min(x + w, bx + bw), min(y + h, by + bh)
        x, y = max(x, bx), max(y, by)
        w, h = x2 - x, y2 - y
    w -= w % 2
    h -= h % 2
    if w < min_size or h < min_size:
        return None
    return x, y, w, h


def parse_tasklist_pids(csv_text, image_name):
    """PIDs from `tasklist /FO CSV /NH` output for the given image name."""
    pids = []
    for row in csv.reader(io.StringIO(csv_text)):
        if len(row) >= 2 and row[0].strip().lower() == image_name.lower():
            value = _to_int(row[1].strip())
            if value is not None:
                pids.append(value)
    return pids


# ---------------------------------------------------------------------------
# Lives (stage 4). Every rule below was written from real logs of 05.12.2026:
#   telemetry_20-56-52 (hangar, tank M42, plane F6F),
#   telemetry_21-31-23 (hangar, tank Sd.Kfz.222, plane Hs 129),
#   telemetry_22-02-00 (hangar, tank M42, plane SB2C/P-61C; has map_info and
#   map_obj).
# Facts taken from those logs:
#   - /map_info.json is {"valid": false} in the hangar (also right after a
#     battle) and valid=true from the battle loading until the end of the log.
#     This is the "in battle" signal. /mission.json and /hudmsg are STALE in
#     the hangar after the first battle, /indicators shows a hangar vehicle.
#   - /map_obj.json has an object with icon "Player": colour #faC81E (yellow)
#     while the player is alive. When the player dies it disappears or turns
#     #174DFF (team blue, like a wreck). It also turns #043FFF for a few
#     seconds when hit, which is NOT death. A real spawn is when it turns
#     yellow: /indicators shows the vehicle 10-20 s earlier (spawn screen).
#   - Death messages: "<enemy> (<tech>) уничтожил Игрок (<tech>)" and
#     "<enemy> (<tech>) сбил Игрок (<tech>)"; the player is "Игрок (...)" in
#     /hudmsg, not the nickname. Tank marker turns blue about 8 s after the
#     message, so the message is the primary death signal.
#   - After death /indicators stays valid with the dead vehicle frozen.
# NOT verified by any log yet (marked in README): the exact moment battle
# ends, death without a message (crash), respawn into the same vehicle type
# (the code requires the marker to turn dead and alive again).
# ---------------------------------------------------------------------------
import re
import json as _json

LIFE_TAIL_SEC = 8.0        # keep recording this long after death (spec: 5-10)
LIFE_MIN_SEC = 15.0        # shorter lives are not kept (decided by the user)
LIFE_NO_DATA_SEC = 15.0    # API silent this long ends the life (spec: 10-20)

PLAYER_ALIAS = "Игрок"     # how /hudmsg names the player

_DEATH_VERBS = r"(?:уничтожил|сбил)"


def make_player_regex(nick=""):
    """Regex that matches the player in a /hudmsg line.

    Matches "Игрок (" and, if given, the nickname as a whole token.
    """
    parts = [rf"{PLAYER_ALIAS}(?=\s*\()"]
    if nick:
        parts.append(re.escape(nick))
    return re.compile(rf"(?<![\w])(?:{'|'.join(parts)})(?![\w])", re.IGNORECASE)


def is_player_death(message, player_re):
    """True if the player is the TARGET of a destroy/shoot-down message."""
    text = str(message or "")
    verb = re.search(rf"(?<![\w]){_DEATH_VERBS}(?![\w])", text, re.IGNORECASE)
    if not verb:
        return False
    return any(m.start() > verb.end() - 1 for m in player_re.finditer(text))


def parse_map_info(raw):
    """True / False = map_info.json says valid; None = unreadable."""
    if raw is None:
        return None
    try:
        data = _json.loads(raw)
    except ValueError:
        return None
    if isinstance(data, dict) and "valid" in data:
        return bool(data["valid"])
    return None


PLAYER_DEAD_COLOR = "#174DFF"


def parse_player_alive(raw):
    """True if map_obj.json has a living Player marker, False if not.

    None = unreadable. A missing marker or the team-blue marker means the
    player is not alive (see the header).
    """
    if raw is None:
        return None
    try:
        data = _json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    for obj in data:
        if isinstance(obj, dict) and obj.get("icon") == "Player":
            return str(obj.get("color", "")).lower() != PLAYER_DEAD_COLOR.lower()
    return False


def vehicle_key(indicators):
    """(army, type) of the player's vehicle or None if there is none."""
    if not isinstance(indicators, dict) or not indicators.get("valid"):
        return None
    army, vtype = indicators.get("army"), indicators.get("type")
    if army not in ("air", "tank") or not vtype or vtype == "dummy_plane":
        return None
    return str(army), str(vtype)


class LifeTracker:
    """Finds the start and end of the player's lives from live telemetry.

    feed(now, api_ok, battle, alive, vehicle, damage) is called about once
    per second; it returns a list of ("start", life) / ("end", life) events.
      battle  - map_info valid (True / False)
      alive   - living Player marker on the map (True / False / None unknown)
      vehicle - vehicle_key(indicators)
      damage  - /hudmsg messages of the CURRENT battle
    A life is a dict: n, army, type, start, end, reason, death_time (battle
    seconds from the game or None), duration, kept.
    Messages already in the list when tracking began (program start, battle
    start) are only remembered and never end a life.
    Times are monotonic seconds of this computer, with the polling error
    (about 1 s).
    """

    MARKER_LOST_SEC = 2.0   # marker not alive this long = death without message

    def __init__(self, player_re, tail=LIFE_TAIL_SEC, min_life=LIFE_MIN_SEC,
                 no_data=LIFE_NO_DATA_SEC):
        self.player_re = player_re
        self.tail = tail
        self.min_life = min_life
        self.no_data = no_data
        self.current = None
        self.lives = []
        self.count = 0
        self.in_battle = False
        self._last_ok = None
        self._first_feed = True
        self._pending = None          # (end_time, reason)
        self._need_dead_cycle = False  # after death: marker must turn dead first
        self._lost_since = None
        self._missing_since = None
        self._seen_deaths = set()

    def _start(self, now, vehicle):
        self.count += 1
        self.current = {
            "n": self.count, "army": vehicle[0], "type": vehicle[1],
            "start": now, "end": None, "reason": None,
            "death_time": None, "duration": None, "kept": None,
        }
        self._lost_since = None
        self._missing_since = None
        return ("start", self.current)

    def _end(self, when, reason):
        life = self.current
        life["end"] = when
        life["reason"] = reason
        life["duration"] = max(0.0, when - life["start"])
        life["kept"] = life["duration"] >= self.min_life
        self.lives.append(life)
        self.current = None
        self._pending = None
        self._lost_since = None
        self._missing_since = None
        return ("end", life)

    @staticmethod
    def _death_key(item):
        return (item.get("id"), item.get("time"), str(item.get("msg", "")))

    def _remember_all(self, damage):
        for item in damage or ():
            if isinstance(item, dict):
                self._seen_deaths.add(self._death_key(item))

    def feed(self, now, api_ok, battle, alive, vehicle, damage=()):
        events = []
        if not api_ok:
            if (self.current and self._last_ok is not None
                    and now - self._last_ok > self.no_data):
                events.append(self._end(now, "нет данных от игры"))
            return events
        self._last_ok = now

        battle = bool(battle)
        if battle and not self.in_battle:
            if self.current:
                events.append(self._end(now, "новый бой"))
            self._remember_all(damage)      # stale messages of earlier battles
            self._need_dead_cycle = False
        elif self._first_feed:
            self._remember_all(damage)
        self._first_feed = False
        if self.in_battle and not battle and self.current:
            events.append(self._end(now, "бой завершён (карта недоступна)"))
        self.in_battle = battle
        if not battle:
            self._need_dead_cycle = False
            return events

        # Death messages (the player is the target).
        for item in damage or ():
            if not isinstance(item, dict):
                continue
            key = self._death_key(item)
            if key in self._seen_deaths:
                continue
            self._seen_deaths.add(key)
            if not is_player_death(key[2], self.player_re):
                continue
            if self.current and self._pending is None:
                self.current["death_time"] = item.get("time")
                self._pending = (now + self.tail, "гибель")

        # Death without a message: the marker is not alive for a while.
        if self.current and alive is not None:
            if alive:
                self._lost_since = None
            elif self._lost_since is None:
                self._lost_since = now
            elif (self._pending is None
                    and now - self._lost_since >= self.MARKER_LOST_SEC):
                self._pending = (self._lost_since + self.tail,
                                 "гибель (по метке на карте)")
        if alive is False:
            self._need_dead_cycle = False

        # Tail after death is over.
        if self.current and self._pending and now >= self._pending[0]:
            reason = self._pending[1]
            events.append(self._end(self._pending[0], reason))
            # After a message-based death the marker may still be alive for
            # several seconds: wait until it turns dead before a new spawn.
            self._need_dead_cycle = (alive is not False)

        if self.current:
            same = vehicle == (self.current["army"], self.current["type"])
            if vehicle is None:
                if self._missing_since is None:
                    self._missing_since = now
                elif now - self._missing_since > self.no_data:
                    events.append(self._end(now, "данные техники пропали"))
            elif not same:
                reason = "гибель" if self._pending else "смена техники"
                end_time = self._pending[0] if self._pending else now
                events.append(self._end(min(end_time, now), reason))
                self._need_dead_cycle = bool(self._pending) and (alive is not False)
            else:
                self._missing_since = None

        # A real spawn: living marker plus a known vehicle.
        if (self.current is None and alive and vehicle is not None
                and not self._need_dead_cycle):
            events.append(self._start(now, vehicle))
        return events
