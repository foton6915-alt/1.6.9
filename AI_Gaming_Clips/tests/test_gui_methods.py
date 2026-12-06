import ast, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
sys.path.insert(0, str(ROOT))
import wt_core as w
src = open(ROOT / "AI_Gaming_Clips.py", encoding="utf-8").read()
tree = ast.parse(src)
cls = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AIGamingClips"][0]
ns = {"re": re}
for n in cls.body:
    if isinstance(n, ast.FunctionDef) and n.name in ("_is_player_message", "_event_episode_identity"):
        mod = ast.Module([n], [])
        exec(compile(mod, "x", "exec"), ns)
class D: pass
d = D(); d.player_nick = "KS_51"; d.player_clan_tag = "-89rus-"; d.player_re = w.make_player_regex("KS_51")
f = lambda name: ns[name].__get__(d) if hasattr(ns[name], "__get__") else None
is_me = ns["_is_player_message"].__get__(d); ident = ns["_event_episode_identity"].__get__(d)
assert is_me("Игрок (M42) уничтожил ⋇indo_raider_2012 (Sd.Kfz.221 (s.Pz.B.41))")
assert is_me("Xilrey (Pvkv m/43 (1946)) уничтожил Игрок (M42)")
assert is_me("-89rus- KS_51 (M42) уничтожил X (Y)")
assert not is_me("-3699- MASTER_LORE (␗M4A4) уничтожил =AWRUS= Centurion1227 (КВ-1)")
assert not is_me("Игроки (M42) уничтожил X")
print(ident("Игрок (M42) уничтожил ⋇indo_raider_2012 (Sd.Kfz.221 (s.Pz.B.41))"))
print(ident("Xilrey (Pvkv m/43 (1946)) уничтожил Игрок (M42)"))
assert ident("Игрок (M42) уничтожил ⋇indo_raider_2012 (Sd.Kfz.221)")[0] == "actor"
assert ident("Xilrey (Pvkv m/43 (1946)) уничтожил Игрок (M42)")[0] == "target"
# how many real player messages the OLD nick-only filter vs new filter find in the real log
import json
rows=[json.loads(l) for l in open(DATA / "telemetry_1_tank_plane.jsonl",encoding="utf-8")]
last=[r for r in rows if r["endpoint"]=="hudmsg"][-1]; dm=json.loads(last["raw"])["damage"]
old=sum(1 for x in dm if re.search(r"(?<![\w])KS_51(?![\w])",x["msg"]))
new=sum(1 for x in dm if is_me(x["msg"]))
print("old filter:",old,"new filter:",new,"of",len(dm))
assert old==0 and new==8
print("gui methods OK")
