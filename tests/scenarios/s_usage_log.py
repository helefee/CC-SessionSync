# -*- coding: utf-8 -*-
"""0.6.8：请求日志多四样：缓存命中率、思考强度、结果（含失败的请求）、速度 / 延迟（估）。失败的不算进请求数和费用；老库升级后自动补。临时目录。"""
import os, sys, pathlib, json, tempfile, sqlite3
from pathlib import Path
from datetime import datetime, timezone
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
T = Path(tempfile.mkdtemp(prefix="ccss-ulog-")); H = T / "home"; H.mkdir()
os.environ.update(HOME=str(H), USERPROFILE=str(H), CC_SESSIONSYNC_HOME=str(T / "ss"), APPDATA=str(H / "AppData/Roaming"), LOCALAPPDATA=str(H / "AppData/Local"),
                  XDG_CONFIG_HOME=str(H / "AppData/Roaming"), CLAUDE_CONFIG_DIR=str(H / ".claude"), CC_SESSIONSYNC_FAKE_PROCS=str(T / "procs.json"))
(T / "procs.json").write_text("[]")
from cc_sessionsync import usage as U
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
near = lambda a, b, e=1e-6: a is not None and abs(a - b) < e
PJ = H / ".claude/projects/-w"; PJ.mkdir(parents=True); F = PJ / "a.jsonl"
BASE = datetime(2026, 12, 1, 10, tzinfo=timezone.utc).timestamp(); M = "claude-opus-5-6"
def iso(s): return datetime.fromtimestamp(BASE + s, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
def put(f, compact=True, **d):
    d = {"sessionId": "s1", "cwd": "/work/a", **d}
    with open(f, "a", encoding="utf-8") as fh: fh.write(json.dumps(d, ensure_ascii=False, separators=(",", ":") if compact else None) + "\n")
def user(s, text="问", f=F, **k): put(f, type="user", uuid=f"u{s}", timestamp=iso(s), message={"role": "user", "content": text}, **k)
def att(s, f=F): put(f, type="attachment", uuid=f"t{s}", timestamp=iso(s), attachment={"type": "environment"})
def asst(s, mid, out, stop=None, inp=100, cr=900, cw=0, f=F, model=M, **k):
    put(f, type="assistant", uuid=f"{mid}{s}", timestamp=iso(s), requestId="r" + mid, entrypoint="claude-desktop",
        message={"id": mid, "model": model, "stop_reason": stop, "usage": {"input_tokens": inp, "cache_read_input_tokens": cr, "cache_creation_input_tokens": cw, "output_tokens": out}}, **k)
def fail(s, err, f=F, **k):
    put(f, type="assistant", uuid=f"e{s}", timestamp=iso(s), entrypoint="claude-desktop", isApiErrorMessage=True, error=err,
        message={"id": f"x{s}", "model": "<synthetic>", "stop_reason": "stop_sequence", "usage": {"input_tokens": 0, "output_tokens": 0}}, **k)
def rows(**f): return {r["id"].split(":")[1] or r["err"]: r for r in U.logs(f, 0, 500)["rows"]}

user(0); att(9.5)                                     # 附件行是回复到了才写的：不能拿它当起点
asst(6, "m1", 50, effort="high", perTurnEffort="xhigh"); asst(10, "m1", 500, "tool_use", effort="high", perTurnEffort="xhigh")
user(20, [{"type": "tool_result", "content": 'x "type":"assistant" "usage"' * 50}])          # 工具结果 → 下一次请求的起点
asst(25, "m2", 100, "end_turn", inp=0, cr=300, cw=700, effort="medium")
asst(27, "m3", 100, "refusal")                        # 前面没有新的用户消息：不知道起点
user(30); asst(1000, "m4", 100, "max_tokens")         # 等了十几分钟：不可信
user(1100); fail(1102, "rate_limit", apiErrorStatus=429, apiError="usage_limit_reached", requestId="q1", perTurnEffort="xhigh")
user(1200); fail(1201, "server_error", apiError="connection_failed")
user(1300); asst(1304, "m5", 40)                      # 还在写（没有 stop_reason）
U.scan(); r = rows()
ok(near(r["m1"]["dur"], 10) and near(r["m1"]["speed"], 50), "latency runs from the user message to the last line, attachments ignored")
ok(near(r["m2"]["dur"], 5) and near(r["m2"]["speed"], 20), "tool result starts the next request")
ok(r["m3"]["dur"] is None and r["m3"]["speed"] is None and r["m4"]["dur"] is None, "unknown start / over 10 minutes: no latency")
ok(near(r["m1"]["hit"], .9) and near(r["m2"]["hit"], .3), "cache hit rate per request (cache writes count as input)")
ok(r["m1"]["effort"] == "xhigh" and r["m2"]["effort"] == "medium" and r["m3"]["effort"] == "", "effort level, per-turn value wins")
ok([r[k]["result"] for k in ("m1", "m2", "m3", "m4", "m5")] == ["ok", "ok", "refusal", "cut", "open"], "results of finished requests")
q, s = r["q1"], r["server_error"]
ok(q["result"] == "failed" and q["code"] == 429 and q["detail"] == "usage_limit_reached" and q["effort"] == "xhigh" and near(q["dur"], 2) and q["model"] == M, "failed request listed with reason and the session's last model")
ok(s["result"] == "failed" and s["code"] == 0 and s["cost"] is None and s["hit"] is None and s["speed"] is None, "connection failure listed, no cost / hit rate / speed")
L = U.logs({}, 0, 500)
ok(L["total"] == 7 and L["failed"] == 2 and [x["ts"] for x in L["rows"]] == sorted((x["ts"] for x in L["rows"]), reverse=True), "failed ones merged in time order, counted separately")
pg = [x["id"] for o in range(0, 7, 3) for x in U.logs({}, o, 3)["rows"]]
ok(pg == [x["id"] for x in L["rows"]], "paging covers every row once")
ok(U.logs({"provider": "nope"})["total"] == 0 and U.logs({"model": M, "from": BASE + 1150})["failed"] == 1, "filters apply to failed ones too")
ok(U.summary({})["totals"]["n"] == 5, "failed requests stay out of the request count")

# 增量：同一次回复分两次扫到；带空格的 JSON 也认
asst(1310, "m5", 400, "end_turn"); U.scan(); r = rows()
ok(near(r["m5"]["dur"], 10) and r["m5"]["result"] == "ok" and near(r["m5"]["speed"], 40), "reply finished in a later scan: latency and result updated")
put(F, compact=False, type="user", uuid="us", timestamp=iso(1400), message={"role": "user", "content": "x"}); U.scan()
asst(1402, "m6", 10, "end_turn"); U.scan()
ok(near(rows()["m6"]["dur"], 2), "user message and reply seen in different scans")
# 分叉：旧行复制进新文件，不重复、不改耗时
(PJ / "b.jsonl").write_bytes(F.read_bytes()); U.scan(); L = U.logs({}, 0, 500)
ok(L["total"] == 8 and L["failed"] == 2 and near(rows()["m1"]["dur"], 10), "copied session: nothing counted twice")

# 老库升级：没有这几样 → 扫一次补上，原来的数不变；补过就不再全读
def dump():
    c = sqlite3.connect(U.DB_PATH); x = c.execute(f"SELECT {','.join(U.COLS)} FROM calls ORDER BY id").fetchall(); c.close(); return x
b0, s0 = dump(), U.summary({})["totals"]
c = sqlite3.connect(U.DB_PATH); c.execute("DROP TABLE fails")
for k in ("effort", "sr", "dur"): c.execute(f"ALTER TABLE calls DROP COLUMN {k}") if sqlite3.sqlite_version_info >= (3, 35) else c.execute(f"UPDATE calls SET {k}=NULL")
c.execute("DELETE FROM meta WHERE k='logx'"); c.commit(); c.close()
x = U.scan(); r = rows()
ok(x["files"] == 2 and "migrated" not in x and near(r["m1"]["dur"], 10) and r["m1"]["effort"] == "xhigh" and U.logs({})["failed"] == 2, "old database: filled in by the first scan")
ok(dump() == b0 and U.summary({})["totals"] == s0, "old database: tokens and costs unchanged")
ok(U.scan()["files"] == 0, "filled in only once")
html = (ROOT / "cc_sessionsync/index.html").read_text(encoding="utf-8")
ok(all(k in html for k in ("usRes(r)", "US_EFF", "r.speed", "r.hit", "US.failed")), "UI shows the new columns")
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
