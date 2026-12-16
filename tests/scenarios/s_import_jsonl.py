# -*- coding: utf-8 -*-
"""0.4.7 导入 .jsonl：「导出原始 jsonl」得到的文件能导回来，变成新的 Claude Code 会话；
先预览、记账本能撤回、写完自检；认不出的、其他应用的给中文说明；混着 .md 一起导；（0.4.8 起不限大小）；页面 / 接口 / 英文。全在临时目录、假数据。"""
import json, os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import demo_env
T = Path(tempfile.mkdtemp(prefix="ccss-ijl-"))
os.environ.update(demo_env.env_for(T), CC_SESSIONSYNC_NO_WATCH="1", CC_SESSIONSYNC_NO_USAGE="1", CC_SESSIONSYNC_NO_BACKUP="1")
demo_env.build(T)
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
from cc_sessionsync import sessions as S, exports as EX, ui

def msgs(raw):
    return [(e["role"], e["text"]) for e in S.parse_bytes(raw) if e["role"] in ("user", "assistant")]

def claude_texts(f):
    return [t for r, t in msgs(Path(f).read_bytes())]

# ---------- Claude Code：导出原始 jsonl → 导回来 ----------
cl = sorted((T / "home" / ".claude" / "projects").glob("*/*.jsonl"))[0]
ex = S.export("claude", cl.stem, "jsonl")
ok(ex["ok"] and ex["path"].endswith(".jsonl"), "export raw jsonl (Claude)")
p = EX.parse_file(ex["path"])
ok(p["agent"] == "claude" and p["format"] == "jsonl" and p["how"] == "lossless", "Claude Code session jsonl detected")
ok(p["messages"] == len(msgs(cl.read_bytes())) and p["preview"] and p["title"], f"preview: {p['messages']} messages, title {p['title']!r}")
dry = EX.import_files([ex["path"]], dry=True)
ok(dry["dry"] and dry["ok"] and "raw" not in dry["rows"][0], "dry run writes nothing, returns preview rows")
im = EX.import_files([ex["path"]], desktop=False, dry=False)
ok(im["ok"] and len(im["made"]) == 1, "imported as a new Claude Code session")
m = im["made"][0]
nf = Path(m["file"])
ok(nf.exists() and nf.stem != cl.stem and m["agent_from"] == "claude", "new session id, original untouched")
ok(claude_texts(nf) == claude_texts(cl), "Claude roundtrip: every user / assistant message identical")
ok("check" in m and isinstance(m["check"].get("issues"), list), f"native self-check ran after write ({'ok' if m['check']['ok'] else m['check']['issues'][:2]})")
op = next(o for o in S.ops_list(50) if o["id"] == im["op"])
ok(".jsonl" in op["summary"], f"undo ledger summary mentions .jsonl ({op['summary']})")
u = S.undo(im["op"])
ok(not nf.exists(), "undo removes the imported session")

# ---------- 认不出 / 坏的 ----------
(T / "x").mkdir(exist_ok=True)
def err(f):
    try:
        EX.parse_file(str(f)); return ""
    except ValueError as e:
        return str(e)
unk = T / "x" / "random.jsonl"; unk.write_text('{"foo": 1}\n{"bar": [2]}\n', encoding="utf-8")
e1 = err(unk)
ok("不是 Claude Code 的会话记录" in e1, f"unknown jsonl → clear Chinese error ({e1[:40]}…)")
junk = T / "x" / "junk.jsonl"; junk.write_text("not json at all\n", encoding="utf-8")
ok("没有能读的 JSON" in err(junk), "non-JSON lines → error")
cxj = T / "x" / "codex.jsonl"; cxj.write_text(json.dumps({"type": "session_meta", "payload": {"id": "x", "cwd": "/w"}}) + "\n" + json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}}) + "\n", encoding="utf-8")
ok("不是 Claude Code 的会话记录" in err(cxj), "another agent's jsonl (Codex rollout) → refused, says why")
empty = T / "x" / "noturns.jsonl"; empty.write_text(json.dumps({"type": "user", "sessionId": "x", "uuid": "u", "isMeta": True, "message": {"role": "user", "content": ""}}) + "\n", encoding="utf-8")
ok("一条对话消息都没有" in err(empty), "recognised but no messages → error")
ok("只认" in err(T / "x" / "a.txt") if (T / "x" / "a.txt").write_text("x") else False, "other suffixes refused")
ok(EX.MAX_IMPORT is None, "0.4.8: no 200 MB size limit any more")

# ---------- 混在一起导 ----------
md = EX.export_many([{"agent": "claude", "id": cl.stem}], "md")["files"][0]
other = T / "x" / "from-codex.md"; other.write_text(Path(md).read_text(encoding="utf-8").replace('"agent": "claude"', '"agent": "codex"').replace('"agent":"claude"', '"agent":"codex"'), encoding="utf-8")
ok("从其他应用" in err(other), f"md exported from another app by an older version → refused, says why ({err(other)[:30]})")
batch = [ex["path"], md, str(unk), str(other)]
bd = EX.import_files(batch, dry=True)
ok(not bd["ok"] and sum(1 for r in bd["rows"] if "error" in r) == 2 and [r.get("agent") for r in bd["rows"] if "error" not in r] == ["claude", "claude"],
   "mixed batch preview: 2 recognised (jsonl + md), 2 errors")
bi = EX.import_files(batch, desktop=False, dry=False)
ok(len(bi["made"]) == 2 and len(bi["errors"]) == 2 and "random.jsonl" in bi["errors"][0], "mixed batch import: 2 made, the other two reported")
ok(all(Path(x["file"]).exists() for x in bi["made"]) and bi["made"][1]["how"] == "lossless", "all written; md still lossless")
S.undo(bi["op"])
ok(not any(Path(x["file"]).exists() for x in bi["made"]), "undo the whole mixed batch")

# ---------- 接口 ----------
r = ui._import({"files": [{"name": "a.jsonl", "text": Path(ex["path"]).read_text(encoding="utf-8")}], "dry": True})
ok(r["ok"] and [x["agent"] for x in r["rows"]] == ["claude"], "API accepts .jsonl as text")
try:
    ui._import({"files": [{"name": "c.txt", "text": "x"}], "dry": True}); ok(False, "API refuses .txt")
except ValueError as e:
    ok(".jsonl" in str(e), "API refuses other files, message lists .jsonl")

# ---------- 页面 / 英文 ----------
html = (ROOT / "cc_sessionsync" / "index.html").read_text(encoding="utf-8")
ok('accept=".md,.markdown,.html,.htm,.jsonl"' in html and "导入 .md / .html / .jsonl" in html, "page: picker accepts .jsonl, button renamed")
ok("原始 jsonl 也能用「导入 .md / .html / .jsonl」导回来" in html and "/api/import/upload" in html and "自检通过" in html, "page: export hint, binary (chunked raw) upload, self-check shown")
en = json.loads((ROOT / "cc_sessionsync" / "i18n" / "en.json").read_text(encoding="utf-8"))
ok(all(en.get(k) for k in ("导入 .md / .html / .jsonl", "原始 jsonl", "自检通过", "自检提示", "这个 .jsonl 不是 Claude Code 的会话记录。")), "English strings for the import dialog")

print("FAILS:", FAILS) if FAILS else print("ALL OK")
sys.exit(1 if FAILS else 0)
