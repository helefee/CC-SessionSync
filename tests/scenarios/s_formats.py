# -*- coding: utf-8 -*-
"""0.3.8：格式自检。Claude Code 的会话记录格式认不认识；格式变了（缺字段 / 写坏的文件）时说清楚、数出读不出来的会话，
只通知一次、顶上提示可以「知道了」、进诊断自检。全在临时目录，不碰真实数据。"""
import os, sys, pathlib, json, tempfile, uuid
from pathlib import Path
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
T = Path(tempfile.mkdtemp(prefix="ccss-fmt-")); H = T / "home"; H.mkdir()
os.environ.update(HOME=str(H), USERPROFILE=str(H), CC_SESSIONSYNC_HOME=str(T / "ss"), APPDATA=str(H / "AppData/Roaming"), LOCALAPPDATA=str(H / "AppData/Local"),
                  XDG_CONFIG_HOME=str(H / "AppData/Roaming"), CLAUDE_CONFIG_DIR=str(H / ".claude"), CODEX_HOME=str(H / ".codex"),
                  CC_SESSIONSYNC_FAKE_PROCS=str(T / "procs.json"), CC_SESSIONSYNC_FAKE_APP=str(T / "running"),
                  CC_SESSIONSYNC_NO_WATCH="1", CC_SESSIONSYNC_NO_USAGE="1", CC_SESSIONSYNC_NO_BACKUP="1", CC_SESSIONSYNC_NO_WATCHER="1")
(T / "procs.json").write_text("[]")
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
from cc_sessionsync import formats as F, events, selfcheck, ui

def evs(): return [e for e in events.recent(100) if e["kind"] == "format"]
def one(force=True):
    r = F.check_all(force=force)
    assert len(r["items"]) == 1
    return r, r["items"][0]

# ---------- 没数据 ----------
r, k = one()
ok(k["agent"] == "claude" and k["status"] == "absent" and r["problems"] == 0 and F.banner() is None, "no data → absent, nothing shown")
ok(not [x for x in selfcheck.run(net=False)["items"] if x["id"].startswith("format-")], "selfcheck skips it when there is no data")

# ---------- 认识 ----------
pj = H / ".claude" / "projects" / "-proj"; pj.mkdir(parents=True)
CSID, CWD = str(uuid.uuid4()), str(T / "proj")
(pj / f"{CSID}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [
    {"type": "user", "uuid": "u1", "sessionId": CSID, "cwd": CWD, "timestamp": "2026-10-20T08:00:00.000Z", "message": {"role": "user", "content": "你好"}},
    {"type": "assistant", "uuid": "a1", "sessionId": CSID, "cwd": CWD, "timestamp": "2026-10-20T08:00:01.000Z",
     "message": {"role": "assistant", "model": "x", "content": [{"type": "text", "text": "好"}]}}]) + "\n", encoding="utf-8")
r, k = one()
ok(k["status"] == "ok" and k["read"] == 1 and k["unread"] == 0 and not k["issues"], f"format recognised ({k['format']})")
ok(r["problems"] == 0 and not evs() and F.banner() is None, "no problems → no event, no banner")

# ---------- 一个写坏了的记录文件 ----------
broken = pj / f"{uuid.uuid4()}.jsonl"
broken.write_text("not json\nstill not json\n{\"type\": \"mode\"}\n", encoding="utf-8")
r, k = one()
ok(k["status"] == "fail" and k["unread"] == 1 and k["read"] == 1 and any("不是 JSON" in i for i in k["issues"]), f"broken file reported ({k['issues']})")
ok(r["problems"] == 1 and r["fail"] == 1 and k["fix"], "one problem, with advice")

# ---------- 通知 / 顶上提示 ----------
e1 = evs()
ok(len(e1) == 1 and e1[0]["open"] == {"page": "diag"} and "Claude Code" in e1[0]["title"], "one notification for the new problem")
F.check_all(force=True)
ok(len(evs()) == 1, "same problem → not notified again")
bn = F.banner()
ok(bn and bn["level"] == "fail" and bn["unread"] >= 1 and bn["apps"] == ["Claude Code"], f"banner: {bn and bn['apps']}")
F.seen()
ok(F.banner() is None, "「知道了」hides the banner for the same problem")
renamed = pj / f"{uuid.uuid4()}.jsonl"                                       # 字段改名了：问 / 答里没有 message.content
renamed.write_text("".join(json.dumps({"type": t, "msg": {"text": "x"}}) + "\n" for t in ("user", "assistant")), encoding="utf-8")
r, k = one()
ok(len(k["issues"]) == 2 and any("message.content" in i for i in k["issues"]) and F.banner() is not None and len(evs()) == 2, "different problem set → banner + notification again")

# ---------- 诊断自检 / API / 界面 ----------
it = {x["id"]: x for x in selfcheck.run(net=False)["items"]}
ok(it["format-claude"]["status"] == "fail" and it["format-claude"]["fix"], "selfcheck has the format item")
a = ui.H._get(None, "/api/formats", {"force": "1"})
ok(len(a["items"]) == 1 and ui.H._get(None, "/api/formats/banner", {})["banner"], "GET /api/formats + banner")
ok(ui.H._post(None, "/api/formats/seen", {})["ok"] and ui.H._get(None, "/api/formats/banner", {})["banner"] is None, "POST /api/formats/seen")
html = (ROOT / "cc_sessionsync" / "index.html").read_text(encoding="utf-8")
ok("存储格式自检" in html and "/api/formats/banner" in html and 'id="banFmt"' in html, "UI: diag card + banner")

print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
