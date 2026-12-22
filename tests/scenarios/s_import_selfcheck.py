# -*- coding: utf-8 -*-
"""0.6.2 导入自检不再误报：新版 Claude Code 自己写的记录形状都算正常（一条回复拆成几条记录、中间夹着附件 / 系统记录、
并行工具的结果挂在旁支上、上下文压缩、主文件里的子代理记录、停在工具调用 / 用户消息上、结果对不上、接口出错的空回复——
接着聊时 Claude Code 2.1.346 会自己处理，实测过）；真坏掉的（不是 JSON、会话号不对、uuid 重复、链断了 / 绕圈、图片坏了、
内容块放错角色、缺字段、空文字块、空的工具结果、没标题、没消息）照样报。全在临时目录、假数据。"""
import json, sys, tempfile, uuid
from datetime import datetime, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
T = Path(tempfile.mkdtemp(prefix="ccss-nc-"))
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
from cc_sessionsync import nativecheck as NC


class Tx:
    """按新版 Claude Code 的样子攒记录：每条记录一个 uuid，parentUuid 默认接上一条（附件、系统记录也算）。"""
    def __init__(s):
        s.sid, s.recs, s.last, s.k = str(uuid.uuid4()), [], None, 0

    def add(s, type_, parent="prev", **kw):
        u = kw.pop("uuid", None) or str(uuid.uuid4())
        s.k += 1
        r = {"parentUuid": s.last if parent == "prev" else parent, "isSidechain": False, "userType": "external", "cwd": "/w",
             "sessionId": s.sid, "version": "2.1.346", "type": type_, "uuid": u,
             "timestamp": (datetime(2026, 12, 1, 8) + timedelta(seconds=s.k)).isoformat(timespec="milliseconds") + "Z"}
        r.update(kw)
        s.recs.append(r)
        s.last = u
        return u

    def user(s, content, **kw):
        return s.add("user", message={"role": "user", "content": content}, **kw)

    def asst(s, blocks, mid=None, **kw):
        return s.add("assistant", message={"id": mid or "msg_" + uuid.uuid4().hex[:12], "type": "message", "role": "assistant", "model": "claude-opus-4-5",
                                           "content": blocks, "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}, **kw)

    def write(s, title=True, extra_lines=()):
        f = T / f"{s.sid}.jsonl"
        lines = [json.dumps(r, ensure_ascii=False) for r in s.recs] + list(extra_lines)
        if title:
            lines.append(json.dumps({"type": "custom-title", "customTitle": "测试", "sessionId": s.sid}, ensure_ascii=False))
        f.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return f


TU = lambda i: {"type": "tool_use", "id": f"toolu_{i}", "name": "Bash", "input": {"command": f"echo {i}"}}
TR = lambda i: [{"type": "tool_result", "tool_use_id": f"toolu_{i}", "content": f"out {i}"}]


def modern() -> Tx:
    """一段新版 Claude Code 的会话：上面说的「正常」形状全都有。"""
    t = Tx()
    t.user("帮我查两个文件")
    t.add("attachment", attachment={"type": "todo_reminder"})                       # 附件记录夹在中间，下一条的 parent 指向它
    t.asst([{"type": "thinking", "thinking": "先并行查。", "signature": "x"}], mid="msg_par")    # 一条回复拆成几条记录
    a = t.asst([TU("a")], mid="msg_par")
    t.asst([TU("b")], mid="msg_par")
    t.user(TR("a"), parent=a)                                                       # 并行工具：前一个的结果挂在旁支上
    t.user(TR("b"))
    t.add("system", subtype="stop_hook_summary", content="")
    t.asst([{"type": "text", "text": "都查好了。"}])
    t.asst([{"type": "text", "text": ""}], isApiErrorMessage=True)                # 接口出错时它自己写的空回复
    t.add("system", parent=None, subtype="compact_boundary", content="Conversation compacted", logicalParentUuid=t.last)   # 压缩
    t.user("This session is being continued from a previous conversation…", isCompactSummary=True)
    side = t.last
    t.add("user", isSidechain=True, agentId="a1", message={"role": "user", "content": "子代理的任务"})   # 老版本：子代理记录写在主文件里
    t.last = side
    t.asst([{"type": "text", "text": "接着来。"}])
    t.user(TR("ghost"))                                                             # 结果对不上任何工具调用
    t.asst([TU("x")])                                                               # 停在工具调用上
    return t


# ---- 正常的都通过 ----
f = modern().write()
r = NC.check_claude(f)
ok(r["ok"], f"modern Claude Code transcript passes (split replies, attachments, side-branch results, compact, sidechain, orphan result, ends on tool call): {r['issues'][:3]}")
t = modern()
t.user("最后停在用户消息上")
r = NC.check_claude(t.write())
ok(r["ok"], f"ending on a user message passes: {r['issues'][:2]}")


# ---- 真坏掉的照样报 ----
def bad(mut, want, label):
    t = modern()
    lines = mut(t) or ()
    r = NC.check_claude(t.write(title=label != "no title", extra_lines=lines))
    ok(not r["ok"] and any(want in x for x in r["issues"]), f"still flagged: {label} ({(r['issues'] or ['—'])[0]})")


def loop(t):
    t.recs[0]["parentUuid"] = t.recs[-1]["uuid"]
    for r_ in t.recs:
        if r_.get("subtype") == "compact_boundary":
            r_["parentUuid"] = t.recs[-1]["uuid"]


bad(lambda t: ["{这不是 JSON"], "不是 JSON", "line that is not JSON")
bad(lambda t: t.recs[0].update(sessionId=str(uuid.uuid4())), "sessionId 和文件名不一致", "wrong sessionId")
bad(lambda t: t.recs[-1].update(uuid=t.recs[-3]["uuid"]), "uuid 重复", "duplicate uuid")
bad(lambda t: t.recs[-1].update(parentUuid=str(uuid.uuid4())), "指向文件里没有的记录", "parentUuid points to a missing record")
bad(loop, "绕成了圈", "parentUuid loop")
bad(lambda t: t.user([{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "不是base64"}}]), "base64 解不开", "broken image")
bad(lambda t: t.user([{"type": "text", "text": "看看"}, {"type": "text", "text": "  "}]), "空的文字块", "empty text block next to real text")
bad(lambda t: t.asst([{"type": "tool_result", "tool_use_id": "toolu_x", "content": "x"}]), "不该出现在", "tool_result inside an assistant message")
bad(lambda t: t.asst([{"type": "tool_use", "name": "Bash", "input": {}}]), "缺 id / name / input", "tool_use without id")
bad(lambda t: t.user([{"type": "tool_result", "tool_use_id": "toolu_x", "content": ""}]), "tool_result 是空的", "empty tool_result")
bad(lambda t: t.recs[-1]["message"].update(role="user"), "role 和 type 不一致", "role doesn't match type")
bad(lambda t: None, "没有标题记录", "no title")
e = T / "empty.jsonl"
e.write_text(json.dumps({"type": "custom-title", "customTitle": "空", "sessionId": "empty"}) + "\n", encoding="utf-8")
ok(not NC.check_claude(e)["ok"] and "一条消息都没有" in NC.check_claude(e)["issues"], "still flagged: no messages at all")

# ---- 大文件：记录链只存哈希，一行一行读 ----
t = Tx()
for i in range(20000):
    t.user(f"问题 {i}")
    t.asst([{"type": "text", "text": f"回答 {i}"}])
big = t.write()
r = NC.check_claude(big)
ok(r["ok"], f"40000-message transcript passes ({big.stat().st_size // 1048576} MB)")

print("FAILS:", FAILS) if FAILS else print("ALL PASS")
sys.exit(1 if FAILS else 0)
