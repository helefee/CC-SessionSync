# -*- coding: utf-8 -*-
"""0.6.5 导出的 .md / .html 读起来完整：思考、每个工具调用的输入和结果（出错的标出来）、子代理的对话接在派它的那次调用下面；
桌面端接续对话早先那几段里的子代理也一样。工具结果里有 ``` 或 HTML 也不会把文件弄乱；导回去的仍是原样的记录。全在临时目录、假数据。"""
import json, os, re, sys, tempfile, uuid
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import demo_env
T = Path(tempfile.mkdtemp(prefix="ccss-rich-"))
os.environ.update(demo_env.env_for(T), CC_SESSIONSYNC_NO_WATCH="1", CC_SESSIONSYNC_NO_USAGE="1", CC_SESSIONSYNC_NO_BACKUP="1")
demo_env.build(T)
FAILS = []
def ok(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
from chat_fixture import claude_rich
from cc_sessionsync import exports as EX, sessions as S

PD = T / "home/.claude/projects/-work-chat"
sid = str(uuid.uuid4())
claude_rich(PD, sid, "/work/chat")
main = PD / f"{sid}.jsonl"

def export(fmt, s=sid):
    r = EX.export_many([{"agent": "claude", "id": s}], fmt)
    ok(r["ok"], f"{fmt} export ok {r['errors']}")
    return Path(r["path"]), Path(r["path"]).read_text(encoding="utf-8")

def body_md(t):          # 只看阅读部分，不看藏在后面的原始记录
    return t.split("<!-- ccss-raw:v1")[0]

def body_html(t):
    return t.split('<script type="application/json" id="ccss-raw">')[0]

for fmt, body in (("md", body_md), ("html", body_html)):
    p, t = export(fmt)
    b = body(t)
    ok("思考" in b and "多半是 handler 没传进去" in b, f"{fmt}: thinking shown")
    ok("工具调用 ×5" in b and "1 个出错" in b, f"{fmt}: tool group with error count")
    ok("src/login.tsx:12:" in b and "The file has been updated." in b, f"{fmt}: tool results shown")
    ok("submits the form" in b and "出错信息" in b, f"{fmt}: failed tool's error output shown and labelled")
    ok("npm run lint" in b, f"{fmt}: full multi-line command shown, not just first line")
    ok("--- 原来" in b and "+++ 改成" in b and "login(form)" in b, f"{fmt}: Edit input shows old / new")
    ok("子代理的对话" in b and "Explore" in b and "src/signup-form.tsx" in b and "找出项目里所有没做校验的表单" in b, f"{fmt}: subagent conversation inlined")
    ok(b.index("找出项目里所有没做校验的表单") > b.index("检查其它表单"), f"{fmt}: subagent sits under its Task call")
    ok(b.count("我先看一下登录组件和相关测试。") == 1 and "找到原因了" in b, f"{fmt}: replies still there")
    back = EX.parse_file(str(p))
    ok(back.get("raw") == main.read_bytes(), f"{fmt}: embedded raw record unchanged")
    ok(len(back.get("kids") or []) == 2, f"{fmt}: subagent files still embedded")
    ok(f"{len([e for e in S.parse_bytes(main.read_bytes()) if e['role'] != 'tool'])} 条消息" in t or fmt == "md", f"{fmt}: message count unchanged")

# 子代理记录文件不在了：照样导出，只是不展开
sid2 = str(uuid.uuid4()); claude_rich(PD, sid2, "/work/chat", agent_id="feedbeef00000002")
for f in (PD / sid2 / "subagents").iterdir():
    f.unlink()
_, t = export("md", sid2)
ok("工具调用 ×5" in body_md(t) and "子代理的对话" not in body_md(t), "missing subagent file: exported without the inline conversation")

# 结果里有 ``` / 反引号 / HTML：md 的代码块不提前结束，html 不出现原样标签
sid3 = str(uuid.uuid4())
evil = "line1\n```\n# 不该变成标题\n````\n<script>alert(1)</script>\n<details>"
L = [{"type": "user", "uuid": str(uuid.uuid4()), "sessionId": sid3, "timestamp": "2026-11-01T08:00:00.000Z", "message": {"role": "user", "content": "跑一下"}},
     {"type": "assistant", "uuid": str(uuid.uuid4()), "sessionId": sid3, "timestamp": "2026-11-01T08:00:01.000Z",
      "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "echo `date` && cat x"}}]}},
     {"type": "user", "uuid": str(uuid.uuid4()), "sessionId": sid3, "timestamp": "2026-11-01T08:00:02.000Z",
      "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tu1", "content": evil}]}},
     {"type": "assistant", "uuid": str(uuid.uuid4()), "sessionId": sid3, "timestamp": "2026-11-01T08:00:03.000Z",
      "message": {"role": "assistant", "content": [{"type": "redacted_thinking", "data": "xx"}, {"type": "text", "text": "跑完了"}]}}]
(PD / f"{sid3}.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in L) + "\n", encoding="utf-8")
_, t = export("md", sid3)
b = body_md(t)
m = re.search(r"\n(`{4,})\n(.*?)\n\1\n", b, re.S)
ok(m and m.group(2) == evil, "md: result containing ``` fenced with a longer fence, content intact")
ok("``echo `date` && cat x``" in b, "md: inline code with backticks stays one span")
ok(b.count("<details><summary>") == b.count("</details>"), "md: collapsible blocks balanced despite <details> in tool output")
_, t = export("html", sid3)
b = body_html(t)
ok("<script>alert(1)</script>" not in b and "&lt;script&gt;alert(1)&lt;/script&gt;" in b, "html: tool output escaped")
ok("跑完了" in b and b.count("思考") == 0, "html: redacted thinking (no text) skipped quietly")

# 接续对话早先那段带的子代理：放在「早先的对话」下面展开
psid = str(uuid.uuid4()); claude_rich(PD, psid, "/work/chat", agent_id="0123456789abcdef")
csid = str(uuid.uuid4()); demo_env.claude_transcript(PD / f"{csid}.jsonl", csid, "/work/chat", [("接着问的问题", "接着的回答")], datetime(2026, 12, 1, tzinfo=timezone.utc))
kids = [(f, f"prior/{psid}/subagents/{f.name}") for f in (PD / psid / "subagents").iterdir()]
meta = {"id": csid, "title": "接续", "cwd": "/work/chat", "priors": [(psid, PD / f"{psid}.jsonl")], "kids": kids}
for fmt, fn, body in (("md", EX.to_md, body_md), ("html", EX.to_html, body_html)):
    b = body(fn((PD / f"{csid}.jsonl").read_bytes(), meta))
    i_prior, i_next = b.index("早先的对话"), b.index("接着的对话")
    i_sub = b.find("src/signup-form.tsx")
    ok(i_prior < i_sub < i_next, f"{fmt}: earlier part's subagent conversation shown inside the earlier part")
    ok("接着问的问题" in b[i_next:], f"{fmt}: current part after it")

# 0.6.6：html 里回复的 Markdown 排好版（标题、列表、表格、引用……），不是原样文字；原始 HTML 一律转义，链接只认 http(s)
_, t = export("html")
b = body_html(t)
ok('<h4 class="mh">找到原因了</h4>' in b and "## 找到原因了" not in b, "html: heading rendered")
ok("<ol><li>注册页</li><li>找回密码页</li></ol>" in b, "html: ordered list rendered")
ok("<th>文件</th><th>状态</th>" in b and "<td>login.tsx</td><td>已修</td>" in b and "|---|" not in b, "html: table rendered")
ok("<blockquote><p>要我一起补上吗？</p></blockquote>" in b and "<strong>空函数</strong>" in b, "html: quote and bold rendered")
R = EX._render
ok(R("- a\n  - b\n- c") == "<ul><li><p>a</p><ul><li>b</li></ul></li><li>c</li></ul>", "nested list")
ok(R("3. x\n4. y").startswith('<ol start="3">'), "ordered list keeps its start number")
ok(R("*斜* ~~删~~ a*b*c") == "<p><em>斜</em> <del>删</del> a*b*c</p>", "italic / strike, a*b*c left alone")
ok(R("[ok](https://x.y/?a=1&b=2) [no](javascript:alert(1))") ==
   '<p><a href="https://x.y/?a=1&amp;b=2" target="_blank" rel="noopener noreferrer">ok</a> [no](javascript:alert(1))</p>', "only http(s) links")
ok("<script>" not in R('<script>x</script>\n# <img src=x onerror=y>\n| <b> | c |\n|--|--|\n| "q" | `<i>` |'), "raw HTML escaped everywhere")
ok(R("```py\nif a < b:\n    pass\n```") == '<div class="lang">py</div><pre><code>if a &lt; b:\n    pass</code></pre>', "fenced code keeps indentation, escaped")

print(f"\n{len(FAILS)} failed" if FAILS else "\nALL PASS")
sys.exit(1 if FAILS else 0)
