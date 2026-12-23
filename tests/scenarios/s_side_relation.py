# -*- coding: utf-8 -*-
"""0.6.4 侧边会话的关系跟着导出 / 导入走：导出时记下父会话（.md / .html 在原始记录的头里，.jsonl 在 manifest 里）；
导入时父会话在本机就接到原来的登记，这一批一起导入了就接到新的登记；都不在就照旧显示为独立会话（账本里记一条说明）。
spawnedFrom 的其余字段（sideSession、标题…）原样带回；普通会话不多出东西。全在临时目录、假数据。"""
import json, os, sys, tempfile, uuid
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import demo_env
T = Path(tempfile.mkdtemp(prefix="ccss-side-"))
os.environ.update(demo_env.env_for(T), CC_SESSIONSYNC_NO_WATCH="1", CC_SESSIONSYNC_NO_USAGE="1", CC_SESSIONSYNC_NO_BACKUP="1")
demo_env.build(T)
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
from cc_sessionsync import claude_sync as CS, sessions as S, exports as EX, bigimport as BI

tdir = Path(CS.plan()["target"]["path"])
H = T / "home"; PD = H / ".claude/projects/-work-side"; CWD = "/work/side"
NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
par, side, solo = (str(uuid.uuid4()) for _ in range(3))
demo_env.claude_transcript(PD / f"{par}.jsonl", par, CWD, [("主会话的问题", "主会话的回答")], NOW)
demo_env.claude_transcript(PD / f"{side}.jsonl", side, CWD, [("侧边问一句", "侧边回一句")], NOW)
demo_env.claude_transcript(PD / f"{solo}.jsonl", solo, CWD, [("单独的", "好")], NOW)
(PD / side / "tool-results").mkdir(parents=True); (PD / side / "tool-results" / "toolu_x.txt").write_text("大输出", encoding="utf-8")   # 旁边带文件
SF = {"sessionId": "local_par", "sideSession": True, "title": "主会话", "name": "side-1", "taskId": "t1"}
(tdir / "local_par.json").write_text(json.dumps({"sessionId": "local_par", "cliSessionId": par, "title": "主会话", "cwd": CWD, "lastActivityAt": 1764576000000}), encoding="utf-8")
(tdir / "local_side.json").write_text(json.dumps({"sessionId": "local_side", "cliSessionId": side, "title": "侧边问一句", "cwd": CWD,
                                                  "lastActivityAt": 1764576100000, "spawnedFrom": SF}), encoding="utf-8")
S.invalidate()


def imported(files):
    before = set(tdir.glob("local_*.json"))
    im = EX.import_files([str(f) for f in files], desktop=True, dry=False)
    regs = {}
    for x in set(tdir.glob("local_*.json")) - before:
        j = json.loads(x.read_text(encoding="utf-8"))
        regs[j["cliSessionId"]] = j
    return im, regs


def item(cli):
    S.invalidate()
    return next((x for x in S.list_all()["items"] if x["id"] == cli), {})


# ---- 只导出侧边会话，父会话本机还在 → 接到原来的登记 ----
for fmt in ("md", "html", "jsonl"):
    ex = S.export("claude", side, fmt)
    row = BI.scan([ex["path"]])["rows"][0]
    ok((row.get("desktop") or {}).get("parent_cli") == par, f"[{fmt}] preview knows it is a side session of the parent")
    im, regs = imported([ex["path"]])
    nid = im["made"][0]["id"] if im["made"] else None
    sf = (regs.get(nid) or {}).get("spawnedFrom") or {}
    ok(im["ok"] and sf.get("sessionId") == "local_par" and sf.get("sideSession") is True and sf.get("title") == "主会话" and sf.get("name") == "side-1",
       f"[{fmt}] imported side session hangs under the existing parent registration")
    ok(item(nid).get("parent") == f"claude:{par}" and item(nid).get("rel") == "side", f"[{fmt}] session list nests it under the parent")
    S.undo(im["op"])

# ---- 父会话和侧边会话一起导出、一起导入 → 接到新导入的父会话 ----
both = EX.export_many([{"agent": "claude", "id": par}, {"agent": "claude", "id": side}], "md", "pair")
im, regs = imported(both["files"])
new = {m["file_from"]: m["id"] for m in im["made"]}
np = next(v for k, v in new.items() if par[:8] in k); ns = next(v for k, v in new.items() if side[:8] in k)
ok(im["ok"] and regs[ns].get("spawnedFrom", {}).get("sessionId") == regs[np]["sessionId"] != "local_par",
   "imported together: side session hangs under the newly imported parent")
ok(item(ns).get("parent") == f"claude:{np}", "session list nests it under the new parent")
S.undo(im["op"])

# ---- 父会话不在 → 独立会话，账本里有说明 ----
ex = S.export("claude", side, "md")
keep = (tdir / "local_par.json").read_bytes(); (tdir / "local_par.json").unlink()
im, regs = imported([ex["path"]])
nid = im["made"][0]["id"]
led = json.loads((S.OPS / im["op"] / "ledger.json").read_text(encoding="utf-8"))
ok(im["ok"] and "spawnedFrom" not in regs[nid] and any("侧边会话" in n for n in led.get("notes") or []), "parent missing: imported as a standalone session, with a note")
S.undo(im["op"]); (tdir / "local_par.json").write_bytes(keep)

# ---- 普通会话：不多出东西 ----
t = Path(S.export("claude", solo, "md")["path"]).read_text(encoding="utf-8")
ok('"desktop"' not in t and not S.export("claude", solo, "jsonl").get("sidecar"), "plain session: no relation recorded, no sidecar")
im, regs = imported([S.export("claude", solo, "html")["path"]])
ok(im["ok"] and "spawnedFrom" not in regs[im["made"][0]["id"]], "plain session imports without a relation")
S.undo(im["op"])

print("FAILS:", FAILS) if FAILS else print("ALL PASS")
sys.exit(1 if FAILS else 0)
