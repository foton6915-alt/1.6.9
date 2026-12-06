import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
sys.path.insert(0, str(ROOT))
import wt_core as w
LOG1 = DATA / "telemetry_1_tank_plane.jsonl"
LOG2 = DATA / "telemetry_2_hangar_battle.jsonl"
LOG3 = DATA / "telemetry_3_map_marker.jsonl"
pre = w.make_player_regex("KS_51")
load = lambda p: [json.loads(l) for l in open(p, encoding="utf-8")]

# ---- message helpers on real shapes
assert w.is_player_death("Xilrey (Pvkv m/43 (1946)) уничтожил Игрок (M42)", pre)
assert w.is_player_death("Devnull (Ostwind) сбил Игрок (P-61C)", pre)
assert not w.is_player_death("Игрок (M42) уничтожил ⋇indo_raider_2012 (Sd.Kfz.221)", pre)
assert not w.is_player_death("Devnull (Ostwind) нанёс критическое повреждение Игрок (P-61C)", pre)
assert not w.is_player_death("Devnull (Ostwind) поджёг Игрок (P-61C)", pre)

# ---- death messages found in ALL real logs (final hudmsg lists)
for path, expected in ((LOG1, [166, 263]), (LOG2, [124, 130, 240, 335]), (LOG3, [98, 159, 224])):
    rows = load(path); seen = {}
    for r in rows:
        if r["endpoint"] == "hudmsg":
            for x in json.loads(r["raw"])["damage"]:
                if w.is_player_death(x["msg"], pre): seen[x["id"]] = x["time"]
    times = sorted(seen.values())
    print(path.name, "death messages (battle seconds):", times)
    assert all(e in times for e in expected if not (path == LOG2 and e == 124 and False)), (times, expected)

# ---- map helpers
assert w.parse_map_info('{"valid" : false}') is False and w.parse_map_info('{"valid": true, "x": 1}') is True
assert w.parse_map_info("") is None and w.parse_map_info("{") is None
mo = lambda *objs: json.dumps(list(objs))
yellow = {"type": "ground_model", "icon": "Player", "color": "#faC81E"}
blue = {"type": "ground_model", "icon": "Player", "color": "#174DFF"}
hit = {"type": "aircraft", "icon": "Player", "color": "#043FFF", "blink": 2}
assert w.parse_player_alive(mo(yellow)) is True and w.parse_player_alive(mo(hit)) is True
assert w.parse_player_alive(mo(blue)) is False and w.parse_player_alive(mo()) is False
assert w.parse_player_alive("") is None and w.parse_player_alive('{"a":1}') is None

# ---- replay LOG3 (hangar -> battle: tank, death, plane, death)
rows = load(LOG3); t0 = rows[0]["mono"]
hud = {"events": [], "damage": []}; battle = None; alive = None; ind = None
bt = w.BattleTracker(); lt = w.LifeTracker(pre); prev_b = None
out = []; bt_events = []
for r in rows:
    ep = r["endpoint"]
    if ep == "map_info.json": battle = w.parse_map_info(r["raw"])
    elif ep == "map_obj.json": alive = w.parse_player_alive(r["raw"])
    elif ep == "hudmsg": hud = json.loads(r["raw"])
    elif ep == "indicators":
        ind = json.loads(r["raw"]); now = r["mono"]
        if battle and prev_b is False:
            bt.force_new(hud["events"], hud["damage"]); bt_events.append(round(now - t0, 1))
        prev_b = battle
        bt.update(hud["events"], hud["damage"], now)
        cur = [x for x in hud["damage"] if bt.is_current("damage", x["id"])]
        for kind, life in lt.feed(now, True, battle, alive, w.vehicle_key(ind), cur):
            out.append((kind, round(life["start"] - t0, 1), round(now - t0, 1), life["type"],
                        life["reason"], life["death_time"], life["duration"] and round(life["duration"], 1), life["kept"]))
print("LOG3 battle starts at (file s):", bt_events, "first_id:", bt.first_id)
[print(" ", x) for x in out]
assert bt_events and 13 <= bt_events[0] <= 14 and bt.first_id["damage"] == 10   # ids 1..9 are the previous battle
assert [x[0] for x in out] == ["start", "end", "start", "end"], out
assert out[0][3].endswith("us_m42_duster") and 36 <= out[0][1] <= 38            # real spawn (marker yellow), not 19 s (spawn screen)
assert out[1][4] == "гибель" and out[1][5] == 159 and 174 <= out[1][2] <= 178
assert out[2][3] == "p-61c_1" and 183 <= out[2][1] <= 185                       # sb2c_4 on the spawn screen is NOT a life
assert out[3][4] == "гибель" and out[3][5] == 224 and 239 <= out[3][2] <= 244
assert all(x[7] for x in out if x[0] == "end")
print("LOG3 replay OK (hangar f6f-3 at start, sb2c_4 spawn-screen: no lives)")

# ---- BattleTracker on LOG1/LOG2 (hudmsg only)
for path, nbattles in ((LOG1, 1), (LOG2, 2)):
    t = w.BattleTracker()
    for r in load(path):
        if r["endpoint"] == "hudmsg":
            h = json.loads(r["raw"]); t.update(h["events"], h["damage"], r["mono"])
    assert t.battle_id == nbattles, (path, t.battle_id)
print("battle tracker on logs 1,2 OK")

# ---- BattleTracker synthetic
t = w.BattleTracker(); mk = lambda *p: [{"id": i, "time": tm} for i, tm in p]
assert t.update([], mk((1, 5), (2, 50))) is None and t.battle_id == 1
assert t.update([], mk((1, 5), (2, 50), (3, 52), (4, 3))) is not None and t.battle_id == 2
assert t.is_current("damage", 4) and not t.is_current("damage", 3)
assert t.update([], mk((1, 1))) is not None and t.battle_id == 3
t = w.BattleTracker(); t.update([], mk((8, 120), (9, 130)))
t.force_new([], mk((8, 120), (9, 130)))          # new battle with a late first message
assert t.battle_id == 2 and not t.is_current("damage", 9) and t.is_current("damage", 10)
assert t.update([], mk((8, 120), (9, 130), (10, 123))) is None and t.battle_id == 2   # id 10 stays in battle 2
print("battle tracker synthetic OK")

# ---- LifeTracker synthetic
V = ("tank", "t1"); P = ("air", "p1")
d1 = [{"id": 1, "time": 5, "msg": "A (x) уничтожил Игрок (t1)"}]
def new(): return w.LifeTracker(pre)
l = new()
assert l.feed(0, True, False, True, V, []) == []                         # hangar: never a life, even if "alive"
assert l.feed(1, True, True, False, V, []) == []                         # battle, spawn screen: marker not alive
assert l.feed(2, True, True, True, V, [])[0][0] == "start"               # real spawn
assert l.feed(5, True, True, True, V, d1) == []                          # death message: tail starts
ev = l.feed(14, True, True, True, V, d1); assert ev[0][0] == "end" and ev[0][1]["kept"] is False
assert l.feed(15, True, True, True, V, d1) == []                         # marker still alive 8 s after death: no new life
assert l.feed(16, True, True, False, V, d1) == []
assert l.feed(17, True, True, True, V, d1)[0][0] == "start"              # same vehicle type respawn after marker cycle
# death without message: marker lost
l = new(); l.feed(0, True, True, True, V, [])
assert l.feed(10, True, True, False, V, []) == []
assert l.feed(12, True, True, False, V, []) == []
ev = l.feed(21, True, True, False, V, [])
assert ev[0][1]["reason"] == "гибель (по метке на карте)" and abs(ev[0][1]["end"] - 18) < 0.01
# hit flash (marker still counted alive) is not a death
l = new(); l.feed(0, True, True, True, V, [])
for t_ in range(1, 30): assert l.feed(t_, True, True, True, V, []) == []
# leaving to the hangar ends the life
ev = l.feed(31, True, False, True, V, []); assert ev[0][1]["reason"].startswith("бой завершён")
# API loss
l = new(); l.feed(0, True, True, True, V, [])
assert l.feed(10, False, None, None, None) == [] and l.feed(20, False, None, None, None)[0][1]["reason"] == "нет данных от игры"
# vehicle change while alive
l = new(); l.feed(0, True, True, True, V, [])
ev = l.feed(30, True, True, True, P, []); assert [e[0] for e in ev] == ["end", "start"]
# stale death in the list at battle start must not end the new life
stale = [{"id": 9, "time": 240, "msg": "A (x) сбил Игрок (p1)"}]
l = new(); l.feed(0, True, False, False, None, stale); l.feed(1, True, True, False, None, stale)
assert l.feed(2, True, True, True, V, stale)[0][0] == "start" and l.feed(30, True, True, True, V, stale) == []
# app started in the middle of a battle: life starts at once, old death ignored
l = new(); assert l.feed(0, True, True, True, V, d1)[0][0] == "start" and l.feed(20, True, True, True, V, d1) == []
# unknown marker (map_obj unreadable) neither starts nor ends a life
l = new(); l.feed(0, True, True, True, V, [])
for t_ in range(1, 30): assert l.feed(t_, True, True, None, V, []) == []
print("life synthetic OK")
