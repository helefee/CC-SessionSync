# -*- coding: utf-8 -*-
"""0.6.3 桌面端「接续」的对话导出完整：登记里 priorCliSessionIds 指向的早先几段（连同它们的子代理）跟着 .md / .html / .jsonl 一起导出，
导入时各写成新会话；当前这段的「派生自」改指新的会话号，桌面端登记里 priorCliSessionIds 也是新的，桌面端照样接起来。
早先某段已被清理掉的照样能导；能整笔撤回。全在临时目录、假数据。"""
import json, os, sys, tempfile, uuid
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import demo_env, bigfake
T = Path(tempfile.mkdtemp(prefix="ccss-prior-"))
os.environ.update(demo_env.env_for(T), CC_SESSIONSYNC_NO_WATCH="1", CC_SESSIONSYNC_NO_USAGE="1", CC_SESSIONSYNC_NO_BACKUP="1")
demo_env.build(T)
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
from cc_sessionsync import claude_sync as CS, sessions as S, exports as EX, bigimport as BI, nativecheck as NC

tdir = Path(CS.plan()["target"]["path"])
H = T / "home"; PD = H / ".claude/projects/-work-cont"; CWD = "/work/cont"
NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)

def recs(f):
    return [json.loads(x) for x in Path(f).read_text(encoding="utf-8").splitlines() if x.strip()]

def texts(f):
    return [e["text"] for e in S.parse_bytes(Path(f).read_bytes()) if e["role"] in ("user", "assistant")]

# 一段接续了三次的桌面端对话：p1（带子代理）→ p2 → 当前；还有一段早先的已经被 Claude Code 清理掉了
p1, p2, cur, gone = (str(uuid.uuid4()) for _ in range(4))
demo_env.claude_transcript(PD / f"{p1}.jsonl", p1, CWD, [("第一段的问题ALPHA", "第一段的回答")], NOW)
aids = bigfake.add_subagents(PD / f"{p1}.jsonl", n=1, tool_results=False)
demo_env.claude_transcript(PD / f"{p2}.jsonl", p2, CWD, [("第二段的问题BRAVO", "第二段的回答")], NOW)
demo_env.claude_transcript(PD / f"{cur}.jsonl", cur, CWD, [("现在的问题CHARLIE", "现在的回答")], NOW)
with open(PD / f"{cur}.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"type": "derived-from", "v": 1, "sessionId": cur,
                         "sessions": [{"type": "claude_code_session", "id": p1, "via": "fork"}, {"type": "claude_code_session", "id": p2, "via": "launch"}]}) + "\n")
(tdir / "local_cont.json").write_text(json.dumps({"sessionId": "local_cont", "cliSessionId": cur, "priorCliSessionIds": [p1, gone, p2],
                                                   "title": "接续了几次的对话", "cwd": CWD, "createdAt": 1764576000000, "lastActivityAt": 1764579600000}), encoding="utf-8")
S.invalidate()
before = set(tdir.glob("local_*.json"))

for fmt in ("md", "html", "jsonl"):
    ex = S.export("claude", cur, fmt)
    p = Path(ex["path"])
    if fmt == "jsonl":
        ok(ex.get("prior") == 2 and (Path(ex["sidecar"]) / "prior" / f"{p1}.jsonl").exists()
           and (Path(ex["sidecar"]) / "prior" / p1 / "subagents" / f"agent-{aids[0]}.jsonl").exists(), f"[jsonl] sidecar carries 2 earlier parts + their subagent ({ex.get('prior')})")
    else:
        t = p.read_text(encoding="utf-8")
        ok(t.count("ccss-prior") == 2 and t.index("ALPHA") < t.index("BRAVO") < t.index("CHARLIE") and "早先的对话 · 第 1 段（共 2 段）" in t,
           f"[{fmt}] earlier parts shown first, oldest first, and embedded")
    row = BI.scan([str(p)])["rows"][0]
    ok(row.get("prior") == 2 and "error" not in row and "priors" not in row, f"[{fmt}] preview: includes 2 earlier parts ({row.get('prior')})")
    im = EX.import_files([str(p)], desktop=True, dry=False)
    ok(im["ok"] and im["made"][0].get("prior") == 2, f"[{fmt}] import ok, 2 earlier parts written ({im['errors'][:1]})")
    m = im["made"][0]; nf = Path(m["file"]); nid = m["id"]
    new = [x for x in tdir.glob("local_*.json") if x not in before]
    reg = next((json.loads(x.read_text(encoding="utf-8")) for x in new if json.loads(x.read_text(encoding="utf-8")).get("cliSessionId") == nid), {})
    pr = reg.get("priorCliSessionIds") or []
    ok(len(pr) == 2 and cur not in pr and p1 not in pr and all(S.claude_file(x) for x in pr), f"[{fmt}] desktop registration links the 2 new earlier parts")
    ok(pr and texts(S.claude_file(pr[0])) == texts(PD / f"{p1}.jsonl") and texts(S.claude_file(pr[1])) == texts(PD / f"{p2}.jsonl"),
       f"[{fmt}] earlier parts restored in order with the same messages")
    sub = S.claude_file(pr[0]).parent / pr[0] / "subagents" / f"agent-{aids[0]}.jsonl" if pr else None
    ok(sub and sub.exists() and all(r.get("sessionId") == pr[0] for r in recs(sub) if "sessionId" in r), f"[{fmt}] earlier part's subagent restored under its new id")
    der = next((r for r in recs(nf) if r.get("type") == "derived-from"), {})
    ok([s["id"] for s in der.get("sessions", [])] == pr, f"[{fmt}] current part's derived-from points to the new earlier parts")
    ok(texts(nf) == texts(PD / f"{cur}.jsonl"), f"[{fmt}] current part unchanged")
    ok(all(NC.check_claude(S.claude_file(x))["ok"] for x in pr + [nid]), f"[{fmt}] all parts pass self-check")
    S.undo(im["op"])
    ok(not nf.exists() and not any(S.claude_file(x) for x in pr) and set(tdir.glob("local_*.json")) == before, f"[{fmt}] undo removes all parts and the registration")

# 不是接续对话的：照旧，不多出东西
solo = str(uuid.uuid4())
demo_env.claude_transcript(PD / f"{solo}.jsonl", solo, CWD, [("单独的", "好")], NOW)
S.invalidate()
ex = S.export("claude", solo, "jsonl")
ok(not ex.get("sidecar") and not ex.get("prior"), "plain session: no sidecar, no earlier parts")
t = Path(S.export("claude", solo, "md")["path"]).read_text(encoding="utf-8")
ok("ccss-prior" not in t and "早先的对话" not in t, "plain session: .md has no earlier-part section")

print("FAILS:", FAILS) if FAILS else print("ALL PASS")
sys.exit(1 if FAILS else 0)
