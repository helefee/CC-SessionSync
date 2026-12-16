# -*- coding: utf-8 -*-
"""会话管理：列表 / 读 / 搜 / 导出 / 备份库（增量、去重）/ 改名（只改别名、写进工具标题）/ 归档 / 删除进回收站 / 还原（原位或新副本）/
彻底删除要确认 / 从备份库恢复 / 账本撤回 / 桌面端开着时排队。全在临时目录。"""
import hashlib, json, os, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import demo_env
T = Path(tempfile.mkdtemp(prefix="ccss-sess-"))
os.environ.update(demo_env.env_for(T), CC_SESSIONSYNC_NO_WATCH="1", CC_SESSIONSYNC_NO_USAGE="1", CC_SESSIONSYNC_NO_BACKUP="1")
info = demo_env.build(T)
H = T / "home"
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
def snap_tree(*roots):
    out = {}
    for r in roots:
        for f in Path(r).rglob("*"):
            if f.is_file():
                out[str(f)] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out
CL, APPD = H / ".claude", T / "cfg/Claude"
from cc_sessionsync import apps, sessions, ui
L = sessions.list_all()
ok(len(L["items"]) == 6 and {x["agent"] for x in L["items"]} == {"claude"}, "list_all: 6 Claude Code sessions")
ok("/work/shop" in L["projects"] and len(L["accounts"]) == 2, "projects + accounts for filters")
cl = next(x for x in L["items"] if x["title"] == "重构支付模块的回调")
r = sessions.read("claude", cl["id"]); ok(r["ok"] and r["entries"][0]["role"] == "user" and "webhook" in r["entries"][0]["text"], "read Claude transcript")
ok(sessions.read("codex", cl["id"])["ok"] is False, "other agents → refused")
ok(any(h["id"] == cl["id"] for h in sessions.fulltext("指数退避")["hits"]), "fulltext search")
e1, e2 = sessions.export("claude", cl["id"], "md"), sessions.export("claude", cl["id"], "jsonl")
ok(e1["ok"] and Path(e1["path"]).read_text(encoding="utf-8").count("webhook") and str(T / "ss") in e1["path"], "export md into ~/.cc-sessionsync/exports")
ok(e2["ok"] and Path(e2["path"]).read_bytes() == Path(cl["file"]).read_bytes(), "export jsonl = raw copy")

before = snap_tree(CL, APPD)
b1 = sessions.backup(why="test"); ok(b1["snapshots"] == 6, f"backup: 6 snapshots ({b1['snapshots']})")
b2 = sessions.backup(why="test"); ok(b2["snapshots"] == 0 and b2["skipped"] == 6, "backup again: incremental (nothing new)")
f = Path(cl["file"]); data = f.read_bytes()
with open(f, "ab") as fh: fh.write(b'{"type":"user","message":{"role":"user","content":"more"}}\n')
b3 = sessions.backup(why="test"); ok(b3["snapshots"] == 1, "backup after a change: 1 new snapshot")
os.utime(f, (time.time() + 5, time.time() + 5)); b4 = sessions.backup(why="test")
ok(b4["snapshots"] == 0, "touch without content change: deduped by hash")
f.write_bytes(data); before[str(f)] = hashlib.sha256(data).hexdigest()
st = sessions.backup_status(); ok(st["snapshots"] == 7 and st["sessions"] == 6, "backup_status")
ok(snap_tree(CL, APPD) == before, "backups never modify the source files")

# 改名：只改别名
r = sessions.rename("claude", cl["id"], "支付回调（新名字）")
ok(r["ok"] and snap_tree(CL, APPD) == before, "rename (alias only) touches no tool files")
ok(next(x for x in sessions.list_all()["items"] if x["id"] == cl["id"])["title"] == "支付回调（新名字）", "alias shows in the list")
u = sessions.undo(r["op"]); ok(u["ok"] and next(x for x in sessions.list_all()["items"] if x["id"] == cl["id"])["title"] == "重构支付模块的回调", "undo rename → alias gone")
# 改名：写进 Claude 自己的标题（桌面端登记的 title + 记录末尾 custom-title）
reg = sessions._claude_registry()[cl["id"]]
r = sessions.rename("claude", cl["id"], "支付回调 v2", write_tool=True)
tail = Path(cl["file"]).read_text(encoding="utf-8").strip().splitlines()[-1]
idx_titles = [json.loads(Path(x["path"]).read_text(encoding="utf-8")).get("title") for x in sessions._claude_registry()[cl["id"]]]
ok(r["ok"] and ("支付回调 v2" in idx_titles or json.loads(tail).get("customTitle") == "支付回调 v2"), f"rename write_tool (Claude) {idx_titles} {tail[:80]}")
u = sessions.undo(r["op"]); ok(u["ok"] and snap_tree(CL, APPD) == before, "undo Claude title rename → files byte-identical")

# 归档 / 取消归档
r = sessions.batch("archive", [{"agent": "claude", "id": cl["id"]}])
ok(r["ok"] and all(json.loads(Path(x["path"]).read_text(encoding="utf-8")).get("isArchived") for x in sessions._claude_registry()[cl["id"]]), "archive Claude → isArchived in the Desktop index")
sessions.undo(r["op"]); ok(not any(json.loads(Path(x["path"]).read_text(encoding="utf-8")).get("isArchived") for x in sessions._claude_registry()[cl["id"]]), "undo archive")
before = snap_tree(CL, APPD)

# 删除：先备份，再挪进回收站（文件 + 桌面端登记）
regs = [x["path"] for x in sessions._claude_registry()[cl["id"]]]
n0 = sessions.backup_status()["snapshots"]
r = sessions.batch("delete", [{"agent": "claude", "id": cl["id"]}, ])
tr = T / "ss/trash" / r["trash"]
ok(r["ok"] and not Path(cl["file"]).exists() and not any(Path(p).exists() for p in regs), "delete → transcript + Desktop index entry moved away")
ok(len(list(tr.rglob(f"*{cl['id']}.jsonl"))) == 1 and (tr / "manifest.json").exists(), "…into the recycle bin with a manifest")
ok(any(s["sid"] == cl["id"] for s in sessions.snapshots()) and sessions.backup_status()["snapshots"] >= n0, "backed up to the DB before deleting")
ok(cl["id"] not in {x["id"] for x in sessions.list_all()["items"]}, "deleted session gone from the list")
ok(any(t["id"] == r["trash"] for t in sessions.trash_list()), "trash_list")
rr = sessions.trash_restore(r["trash"])
ok(rr["ok"] and rr["restored"] >= 1 and not rr["copies"] and snap_tree(CL, APPD) == before, "restore from the bin → original paths, byte-identical")
# 再删一次，原位置又有了文件 → 还原成新副本（不覆盖）
r = sessions.batch("delete", [{"agent": "claude", "id": cl["id"]}])
Path(cl["file"]).write_text('{"type":"user","message":{"role":"user","content":"新的同名文件"}}\n', encoding="utf-8")
rr = sessions.trash_restore(r["trash"])
ok(rr["copies"] and Path(rr["copies"][0]["path"]).exists() and rr["copies"][0]["new_id"] != cl["id"] and "新的同名文件" in Path(cl["file"]).read_text(encoding="utf-8"),
   "restore when the original exists → new copy with a new session id, original untouched")
# 老版本删掉的 Codex 会话还在回收站里：这个版本不动它，说清楚
fb = T / "ss/trash/20260101-000000-codex"; fb.mkdir(parents=True); (fb / "x.jsonl").write_text("{}")
(fb / "manifest.json").write_text(json.dumps({"id": fb.name, "time": 1, "items": [{"agent": "codex", "id": "t1", "files": [{"from": str(T / "gone.jsonl"), "to": "x.jsonl"}]}]}))
rr = sessions.trash_restore(fb.name); ok(not rr["ok"] and "0.5.8" in rr["error"] and (fb / "x.jsonl").exists() and not (T / "gone.jsonl").exists(), "a trash batch of another app is left alone, message says which version restores it")
ok(not sessions.batch("delete", [{"agent": "codex", "id": "t1"}]).get("done"), "batch on another agent does nothing")
# 彻底删除要输入 DELETE
r = sessions.batch("delete", [{"agent": "claude", "id": info["sessions"][5][0]}])
p = sessions.trash_purge(r["trash"]); ok(not p["ok"] and (T / "ss/trash" / r["trash"]).exists(), "purge without confirmation refused")
p = sessions.trash_purge(r["trash"], "DELETE"); ok(p["ok"] and not (T / "ss/trash" / r["trash"]).exists(), "purge with DELETE")
# 从备份库恢复：原位置没了 → 写回原处；还在 → 新副本
sid5 = info["sessions"][5][0]
snap = next(s for s in sessions.snapshots() if s["sid"] == sid5)
x = sessions.restore_snapshot(snap["id"]); ok(x["ok"] and x["how"] == "original" and Path(snap["path"]).exists(), "restore_snapshot → original path when missing")
y = sessions.restore_snapshot(snap["id"]); ok(y["ok"] and y["how"] == "copy" and y["path"] != snap["path"], "restore_snapshot again → new copy")
u = sessions.undo(y["op"]); ok(u["ok"] and not Path(y["path"]).exists() and list((T / "ss/trash").glob(f"undo-{y['op']}/*")), "undo a restore → the copy goes to the bin, not deleted")
ok(len(sessions.ops_list()) >= 10 and all(o["summary"] for o in sessions.ops_list()), "every write is in the ledger")

# 接口：桌面端开着 → 删除 / 归档 / 写进工具的改名都排队，文件不动
srv = ui.start(8799)
ok(srv is not None, "server on 8799")
tok = ui.TOKEN
def post(u, b):
    rq = urllib.request.Request("http://127.0.0.1:8799" + u, data=json.dumps(b).encode(), headers={"content-type": "application/json", "x-token": tok})
    try:
        return json.loads(urllib.request.urlopen(rq, timeout=30).read())
    except urllib.error.HTTPError as e:
        return dict(json.loads(e.read()), code=e.code)
(T / "desktop-running").write_text("1")
before = snap_tree(CL, APPD)
sid2 = info["sessions"][2][0]
r = post("/api/sessions/batch", {"action": "delete", "items": [{"agent": "claude", "id": sid2}]})
ok(r.get("deferred") and snap_tree(CL, APPD) == before, "API delete while Desktop runs → queued, nothing touched")
r = post("/api/sessions/rename", {"agent": "claude", "id": sid2, "name": "x", "write_tool": True}); ok(r.get("deferred"), "API rename (write_tool) while Desktop runs → queued")
r = post("/api/sessions/rename", {"agent": "claude", "id": sid2, "name": "只改别名"}); ok(r.get("ok") and not r.get("deferred"), "API alias rename never needs to wait")
ok(post("/api/sessions/trash-purge", {"batch": "nope"}).get("ok") is False, "API purge of unknown batch refused")
q = [j for j in apps.pending() if j["state"] == "waiting"]; ok(len(q) == 2, "2 jobs waiting")
(T / "desktop-running").unlink()
apps.watch("claude")
q = apps.pending(); ok(all(j["state"] == "done" for j in q[-2:]) and not Path(next(x for x in info["sessions"] if x[0] == sid2) and sessions.claude_file(sid2) or "/nope").exists() if sessions.claude_file(sid2) else True, "queued jobs run after Desktop quits")
ok(sid2 not in {x["id"] for x in sessions.list_all()["items"]}, "queued delete happened")
srv.shutdown()
print("FAILS", FAILS)
sys.exit(1 if FAILS else 0)
