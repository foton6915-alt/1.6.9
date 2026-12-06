import sys, tempfile, json
from pathlib import Path
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data"
sys.path.insert(0, str(ROOT))
import settings_core as sc
d = Path(tempfile.mkdtemp())
# no file -> defaults
s, p = sc.load_settings(d); assert s == sc.DEFAULTS and p is None
# save/load roundtrip, atomic (no tmp left)
s["player_nick"] = "Тест_1"; sc.save_settings(d, s)
assert not (d/"settings.json.tmp").exists()
s2, p = sc.load_settings(d); assert s2["player_nick"] == "Тест_1" and p is None
# missing keys filled, wrong type ignored, unknown kept
(d/"settings.json").write_text(json.dumps({"player_nick":"A","video_folder":5,"extra":1}))
s3,_ = sc.load_settings(d)
assert s3["player_nick"]=="A" and s3["video_folder"]=="" and s3["extra"]==1 and s3["player_clan_tag"]=="-89rus-"
# damaged file: defaults, problem text, file untouched
(d/"settings.json").write_text("{broken")
s4,p = sc.load_settings(d); assert s4==sc.DEFAULTS and p and (d/"settings.json").read_text()=="{broken"
# validation
assert sc.validate({"player_nick":""})
assert sc.validate({"player_nick":"a b"})
assert sc.validate({"player_nick":"a","player_clan_tag":"x y"})
assert sc.validate({"player_nick":"a","launcher_path":r"D:\x\launcher.txt"})
assert not sc.validate({"player_nick":"a","player_clan_tag":"","launcher_path":r"D:\WT\launcher.exe"})
assert not sc.validate({"player_nick":"a","launcher_path":""})
# normalize quotes
n = sc.normalize({"video_folder":' "D:\\Rec" ',"player_nick":" k "}); assert n["video_folder"]=="D:\\Rec" and n["player_nick"]=="k"
# display name / folders
assert sc.display_name({"player_nick":"KS_51","player_clan_tag":"-89rus-"})=="-89rus- KS_51"
assert sc.display_name({"player_nick":"KS_51","player_clan_tag":""})=="KS_51"
assert sc.resolve_folder({"video_folder":""},"video_folder","/app")==Path("/app/Videos")
assert sc.resolve_folder({"video_folder":"/x"},"video_folder","/app")==Path("/x")
print("settings tests OK")
