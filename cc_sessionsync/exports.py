# -*- coding: utf-8 -*-
"""导出成 .md / .html（好看、能直接打开），再导回来。

导出的文件里藏一份原始 jsonl（zlib + base64，带 sha256）：
- .md：末尾一个 HTML 注释块 <!-- ccss-raw:v1 … -->（Markdown 渲染时看不见）；开头有 YAML front-matter（标题、来源、会话号、目录）。
- .html：<script type="application/json" id="ccss-raw">…</script>；页面本身是自包含的（内联 CSS，跟系统浅色 / 深色）。
0.4.7：「导出原始 jsonl」得到的文件也能直接导回来。只认 Claude Code 的会话记录，别的应用的会说明导不了。
导回来：有这份原始数据 → 原样还原成一个新的 Claude Code 会话；没有（别处来的聊天记录）→ 尽量按
「你 / 用户 / User」「Claude / Assistant / ChatGPT …」这样的小标题拆成一问一答的纯文字会话。都先演练，写的时候记账本、能撤回。
"""
from __future__ import annotations

import base64
import hashlib
import html as H
import json
import re
import time
import uuid
import zlib
from datetime import datetime
from pathlib import Path

from . import __version__
from . import sessions as S

AGENT = "claude"                       # 文件头里写的来源；别的值是老版本从其他应用导出的，这个版本不导入
RAW_MD = re.compile(r"<!--\s*ccss-raw:v1\s+(\{.*?\})\s*\n([A-Za-z0-9+/=\s]+?)\s*-->", re.S)
RAW_HTML = re.compile(r'<script type="application/json" id="ccss-raw">(.*?)</script>', re.S)
SUB_MD = re.compile(r"<!--\s*ccss-sub:v1\s+(\{.*?\})\s*\n([A-Za-z0-9+/=\s]+?)\s*-->", re.S)       # 0.4.8：子会话的原始记录
SUB_HTML = re.compile(r'<script type="application/json" class="ccss-sub">(.*?)</script>', re.S)
PRIOR_MD = re.compile(r"<!--\s*ccss-prior:v1\s+(\{.*?\})\s*\n([A-Za-z0-9+/=\s]+?)\s*-->", re.S)       # 0.6.3：桌面端接续对话早先的几段
PRIOR_HTML = re.compile(r'<script type="application/json" class="ccss-prior">(.*?)</script>', re.S)


def read_priors(text: str, is_html: bool) -> list[tuple[str, bytes]]:
    """导出的 .md / .html 里藏的早先那几段 → [(原会话号, 原始字节)]，老的在前。"""
    out = []
    for m in (PRIOR_HTML if is_html else PRIOR_MD).finditer(text):
        if is_html:
            j = json.loads(m.group(1).replace("<\\/", "</"))
            raw = _unpack(j["data"], j["sha256"])
        else:
            j = json.loads(m.group(1))
            raw = _unpack(m.group(2), j["sha256"])
        if isinstance(j.get("id"), str) and re.fullmatch(r"[A-Za-z0-9-]{6,80}", j["id"]):
            out.append((j.get("order", len(out)), j["id"], raw))
    return [(i, r) for _, i, r in sorted(out, key=lambda x: x[0])]


def _prior_payload(meta: dict) -> list[tuple[dict, bytes, str]]:
    """meta["priors"]=[(原会话号, 文件)] → [(头, 原始字节, 压缩后的 base64)]，老的在前。"""
    out = []
    for i, (psid, f) in enumerate(meta.get("priors") or []):
        b = Path(f).read_bytes()
        out.append(({"id": psid, "order": i, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}, b, _pack(b)))
    return out


def _kids_payload(meta: dict) -> list[tuple[dict, str]]:
    """meta["kids"]=[(文件, 相对路径)] → [(头, 压缩后的 base64)]"""
    out = []
    for f, rel in meta.get("kids") or []:
        b = Path(f).read_bytes()
        out.append(({"path": rel, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}, _pack(b)))
    return out


def read_kids(text: str, is_html: bool) -> list[tuple[bytes, str]]:
    """导出的 .md / .html 里藏的子会话 → [(原始字节, 相对路径)]"""
    out = []
    if is_html:
        for m in SUB_HTML.finditer(text):
            j = json.loads(m.group(1).replace("<\\/", "</"))
            out.append((_unpack(j["data"], j["sha256"]), j["path"]))
    else:
        for m in SUB_MD.finditer(text):
            j = json.loads(m.group(1))
            out.append((_unpack(m.group(2), j["sha256"]), j["path"]))
    return [(b, r) for b, r in out if ".." not in r.split("/") and not r.startswith("/")]


def _pack(raw: bytes) -> str:
    return base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def _unpack(b64: str, sha: str) -> bytes:
    raw = zlib.decompress(base64.b64decode("".join(b64.split())))
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("文件里藏的原始记录校验不对（被改过？）")
    return raw


def _when(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M") if ts else ""
    except Exception:
        return ""


ROLE = {"user": "你", "assistant": "Claude", "tool": "工具"}
SUB_ROLE = {"user": "交给子代理的任务", "assistant": "子代理"}
SUB_DEPTH = 3                    # 子代理里再派子代理，最多展开这么多层


# ---------- 0.6.5：导出的阅读部分带上思考、工具的输入和结果、子代理的对话 ----------

def _kid_map(meta: dict, prefix: str = "") -> dict[str, Path]:
    """meta["kids"] 里属于某一段的文件 → {相对这一段的路径: 文件}；prefix 是早先那几段的 prior/<会话号>/。"""
    out = {}
    for f, rel in meta.get("kids") or []:
        if prefix and rel.startswith(prefix):
            out[rel[len(prefix):]] = Path(f)
        elif not prefix and not rel.startswith("prior/"):
            out[rel] = Path(f)
    return out


def _rich(raw: bytes, kids: dict[str, Path], depth: int = 0) -> list[dict]:
    """原始记录 → 显示用的条目（chatview 的结构：你的话 / 回复全文、思考、工具调用带结果），子代理调用接上它自己的对话。"""
    from . import chatview as CV
    A = CV._Acc(10 ** 9)
    for line in raw.splitlines():
        try:
            d = json.loads(line)
        except Exception:
            continue
        if isinstance(d, dict):
            CV._claude_line(d, A, depth > 0, tmax=None)
    es = list(A.es)
    metas = {}
    for rel, f in kids.items():
        m = re.fullmatch(r"subagents/agent-([A-Za-z0-9_-]+)\.meta\.json", rel)
        if m:
            try:
                j = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(j, dict) and j.get("description"):
                    metas.setdefault(j["description"], m.group(1))
            except Exception:
                pass
    for e in es:
        aid = e.pop("agent_id", None)
        if e.get("role") != "tool" or "sub" not in e:
            continue
        aid = aid or metas.get(e["sub"].get("desc") or "\0")
        f = kids.get(f"subagents/agent-{aid}.jsonl") if aid else None
        if f and depth < SUB_DEPTH:
            try:
                e["sub"]["entries"] = _rich(f.read_bytes(), kids, depth + 1)
            except OSError:
                pass
    return es


def _runs(es: list[dict]):
    """条目 → 段落：("msg", 条目) / ("think", 条目) / ("tools", [连着的工具调用])。"""
    tools: list[dict] = []
    for e in es:
        if e["role"] == "tool":
            tools.append(e)
            continue
        if tools:
            yield "tools", tools
            tools = []
        yield ("think" if e["role"] == "thinking" else "msg"), e
    if tools:
        yield "tools", tools


def _fence(s: str) -> str:
    n = max([3] + [len(x) + 1 for x in re.findall(r"`{3,}", s)])
    return "`" * n


def _tick(s: str) -> str:
    """一行字做成 Markdown 行内代码（里面有反引号也不乱）。"""
    s = " ".join(s.split())
    if not s:
        return ""
    n = max([0] + [len(x) for x in re.findall(r"`+", s)]) + 1
    pad = " " if s.startswith("`") or s.endswith("`") else ""
    return "`" * n + pad + s + pad + "`" * n


def _md_block(label: str, text: str) -> list[str]:
    f = _fence(text)
    return [f"<details><summary>{label}</summary>", "", f, text.rstrip(), f, "", "</details>", ""]


def _md_entries(es: list[dict], level: int = 3, sub: bool = False) -> list[str]:
    out: list[str] = []
    roles = SUB_ROLE if sub else ROLE
    for kind, x in _runs(es):
        if kind == "msg":
            out.extend(["#" * level + f" {roles[x['role']]}" + (f" · {_when(x.get('ts'))}" if x.get("ts") else ""), "", x["text"].rstrip(), ""])
        elif kind == "think":
            out.extend(["<details><summary>思考</summary>", "", "\n".join("> " + ln for ln in x["text"].rstrip().splitlines()), "", "</details>", ""])
        else:
            bad = sum(1 for t in x if t.get("err"))
            out.extend([f"<details><summary>工具调用 ×{len(x)}" + (f"（{bad} 个出错）" if bad else "") + "</summary>", ""])
            for t in x:
                out.extend([f"**{t['name']}**" + (f" {_tick(t['brief'])}" if t.get("brief") else "") + (" · ⚠ 出错" if t.get("err") else ""), ""])
                if t.get("input") and t["input"].strip() != (t.get("brief") or "").strip():
                    out.extend(_md_block("输入", t["input"]))
                if "out" in t:
                    out.extend(_md_block("出错信息" if t.get("err") else "结果", t["out"] or "（空）"))
                if t.get("sub", {}).get("entries"):
                    inner = "\n".join(_md_entries(t["sub"]["entries"], 4, True)).splitlines()
                    out.extend([f"<details><summary>子代理的对话（{t['sub'].get('type') or '子代理'}）</summary>", "",
                                *("> " + ln if ln else ">" for ln in inner), "", "</details>", ""])
            out.extend(["</details>", ""])
    return out


def _html_pre(label: str, text: str) -> str:
    return f'<details><summary>{label}</summary><pre><code>{H.escape(text.rstrip())}</code></pre></details>'


def _html_entries(es: list[dict], sub: bool = False) -> str:
    out: list[str] = []
    roles = SUB_ROLE if sub else ROLE
    for kind, x in _runs(es):
        if kind == "msg":
            out.append(f'<div class="m {x["role"]}"><div class="who">{roles[x["role"]]}'
                       f'{" · " + _when(x.get("ts")) if x.get("ts") else ""}</div><div class="b">{_render(x["text"])}</div></div>')
        elif kind == "think":
            out.append(f'<details class="think"><summary>思考</summary><div class="tx">{_render(x["text"])}</div></details>')
        else:
            bad = sum(1 for t in x if t.get("err"))
            items = []
            for t in x:
                h = (f'<div class="tool{" err" if t.get("err") else ""}"><div class="tn"><b>{H.escape(t["name"])}</b>'
                     + (f' <code>{H.escape(t["brief"])}</code>' if t.get("brief") else "") + (' <span class="bad">出错</span>' if t.get("err") else "") + '</div>')
                if t.get("input") and t["input"].strip() != (t.get("brief") or "").strip():
                    h += _html_pre("输入", t["input"])
                if "out" in t:
                    h += _html_pre("出错信息" if t.get("err") else "结果", t["out"] or "（空）")
                if t.get("sub", {}).get("entries"):
                    h += (f'<details class="sub"><summary>子代理的对话（{H.escape(t["sub"].get("type") or "子代理")}）</summary>'
                          f'<div class="subc">{_html_entries(t["sub"]["entries"], True)}</div></details>')
                items.append(h + '</div>')
            warn = f"（{bad} 个出错）" if bad else ""
            out.append(f'<details class="tools"><summary>工具调用 ×{len(x)}{warn}</summary>{"".join(items)}</details>')
    return "".join(out)


# ---------- 导出 ----------

def to_md(raw: bytes, meta: dict) -> str:
    es = S.parse_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    fm = {"title": meta.get("title") or "", "source": AGENT, "session": meta.get("id") or "", "cwd": meta.get("cwd") or "",
          "exported": datetime.now().isoformat(timespec="seconds"), "exporter": f"CC Session Sync {__version__}",
          "messages": sum(1 for e in es if e["role"] != "tool")}
    out = ["---"] + [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fm.items()] + ["---", "", f"# {meta.get('title') or '会话'}", ""]
    if meta.get("cwd"):
        out += [f"> Claude Code · `{meta['cwd']}`", ""]
    pri = _prior_payload(meta)
    for i, (h, praw, _b) in enumerate(pri):                    # 0.6.3：桌面端接续对话，早先的几段在前
        out.extend([f"## 早先的对话 · 第 {i + 1} 段（共 {len(pri)} 段）", ""])
        out.extend(_md_entries(_rich(praw, _kid_map(meta, f"prior/{h['id']}/"))))
    if pri:
        out.extend(["## 接着的对话", ""])
    out.extend(_md_entries(_rich(raw, _kid_map(meta))))
    head = json.dumps(dict({"agent": AGENT, "id": meta.get("id"), "sha256": sha, "size": len(raw)},
                           **({"desktop": meta["desktop"]} if meta.get("desktop") else {})), ensure_ascii=False)
    b64 = _pack(raw)
    out += ["", f"<!-- ccss-raw:v1 {head}", "\n".join(b64[i:i + 100] for i in range(0, len(b64), 100)), "-->", ""]
    for h, _r, b in pri:
        out += [f"<!-- ccss-prior:v1 {json.dumps(h, ensure_ascii=False)}", "\n".join(b[i:i + 100] for i in range(0, len(b), 100)), "-->", ""]
    for h, b in _kids_payload(meta):                           # 0.4.8：子会话也带上
        out += [f"<!-- ccss-sub:v1 {json.dumps(h, ensure_ascii=False)}", "\n".join(b[i:i + 100] for i in range(0, len(b), 100)), "-->", ""]
    return "\n".join(out)


# 0.6.6：html 里的 Markdown 照会话详情（index.html 的 mdHtml）排：标题、列表（可嵌套）、表格、引用、分隔线、代码块、
# 行内代码 / 粗体 / 斜体 / 删除线 / 链接。先整段转义再认格式，不放任何原始 HTML；链接只认 http(s)。
_MD_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")


def _md_inline(s: str) -> str:
    codes: list[str] = []

    def keep(m):
        codes.append(m.group(1))
        return f"\0{len(codes) - 1}\0"
    s = re.sub(r"`([^`\n]+)`", keep, H.escape(s))
    s = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', s)
    s = re.sub(r"\*\*([^*\n]+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(^|[^*\w])\*([^*\s](?:[^*\n]*[^*\s])?)\*(?![*\w])", r"\1<em>\2</em>", s, flags=re.A)
    s = re.sub(r"~~([^~\n]+)~~", r"<del>\1</del>", s)
    return re.sub(r"\0(\d+)\0", lambda m: f"<code>{codes[int(m.group(1))]}</code>", s)


def _ind(line: str) -> int:
    return len(re.match(r"\s*", line).group(0).replace("\t", "    "))


def _md_list(L: list[str], i: int) -> tuple[str, int]:
    first = _MD_ITEM.match(L[i])
    base, ordered = _ind(L[i]), first.group(2)[0].isdigit()
    items = []
    while i < len(L):
        m = _MD_ITEM.match(L[i])
        if not m or not base <= _ind(L[i]) <= base + 1 or m.group(2)[0].isdigit() != ordered:
            break
        body = [m.group(3)]
        i += 1
        while i < len(L):
            ln = L[i]
            if not ln.strip():
                j = i + 1
                while j < len(L) and not L[j].strip():
                    j += 1
                if j < len(L) and _ind(L[j]) > base and not (_MD_ITEM.match(L[j]) and _ind(L[j]) <= base + 1):
                    body.append("")
                    i += 1
                    continue
                break
            if _ind(ln) > base + 1 or (_ind(ln) > base and not _MD_ITEM.match(ln)):
                body.append(re.sub(r"^\s{0,%d}" % (base + 4), "", ln))
                i += 1
                continue
            if not _MD_ITEM.match(ln) and not re.match(r"^\s*(#{1,6}\s|```|~~~|>|\|)", ln) and L[i - 1].strip():
                body.append(ln.strip())
                i += 1
                continue
            break
        items.append("<li>" + (_md_inline(body[0]) if len(body) == 1 else _render("\n".join(body))) + "</li>")
    n = int(first.group(2)[:-1]) if ordered else 1
    tag = (f'<ol start="{n}">' if n != 1 else "<ol>") if ordered else "<ul>"
    return tag + "".join(items) + ("</ol>" if ordered else "</ul>"), i


def _render(text: str) -> str:
    L = str(text or "").replace("\r", "").split("\n")
    out: list[str] = []
    para: list[str] = []
    i = 0

    def flush():
        if para:
            out.append("<p>" + "<br>".join(_md_inline(x) for x in para) + "</p>")
            para.clear()

    def cells(r):
        return [_md_inline(c.strip()) for c in re.sub(r"\|$", "", re.sub(r"^\|", "", r.strip())).split("|")]
    while i < len(L):
        ln = L[i]
        m = re.match(r"^\s*(```+|~~~+)\s*([\w+#.-]*)", ln)
        if m:
            flush()
            buf = []
            i += 1
            while i < len(L) and not L[i].strip().startswith(m.group(1)):
                buf.append(L[i])
                i += 1
            i += 1
            lang = f'<div class="lang">{H.escape(m.group(2))}</div>' if m.group(2) else ""
            out.append(f"{lang}<pre><code>{H.escape(chr(10).join(buf))}</code></pre>")
            continue
        if not ln.strip():
            flush()
            i += 1
            continue
        m = re.match(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$", ln)
        if m:
            flush()
            lv = min(len(m.group(1)) + 2, 6)                 # 页面里 h1 是标题、h2 是分段，回复里的 # 从 h3 起
            out.append(f'<h{lv} class="mh">{_md_inline(m.group(2))}</h{lv}>')
            i += 1
            continue
        if re.match(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$", ln):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if re.match(r"^\s*\|.*\|", ln) and i + 1 < len(L) and re.match(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$", L[i + 1]):
            flush()
            head = cells(ln)
            i += 2
            rows = []
            while i < len(L) and re.match(r"^\s*\|", L[i]):
                rows.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells(L[i])) + "</tr>")
                i += 1
            out.append('<div class="tbw"><table><thead><tr>' + "".join(f"<th>{c}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join(rows) + "</tbody></table></div>")
            continue
        if re.match(r"^\s{0,3}>", ln):
            flush()
            buf = []
            while i < len(L) and re.match(r"^\s{0,3}>", L[i]):
                buf.append(re.sub(r"^\s{0,3}>\s?", "", L[i]))
                i += 1
            out.append(f"<blockquote>{_render(chr(10).join(buf))}</blockquote>")
            continue
        if _MD_ITEM.match(ln):
            if para:
                flush()
                continue
            h, i = _md_list(L, i)
            out.append(h)
            continue
        para.append(ln.strip())
        i += 1
    flush()
    return "".join(out)


CSS = """
:root{--bg:#faf9f7;--fg:#22201c;--dim:#7a756d;--card:#fff;--line:#e8e4dd;--acc:#c96442;--user:#f3ece4;--code:#f4f2ee}
@media (prefers-color-scheme:dark){:root{--bg:#1d1c1a;--fg:#ece9e4;--dim:#9b958b;--card:#262522;--line:#37352f;--acc:#e0805c;--user:#3a302a;--code:#2d2b27}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 -apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:860px;margin:0 auto;padding:32px 20px 80px}h1{font-size:22px;margin:0 0 4px}h2{font-size:15px;color:var(--dim);margin:28px 0 8px;border-top:1px solid var(--line);padding-top:14px}.meta{color:var(--dim);font-size:13px;margin-bottom:24px}
.m{margin:14px 0;display:flex;flex-direction:column}.m .who{font-size:12px;color:var(--dim);margin-bottom:4px}
.m .b{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 14px;max-width:100%;overflow-wrap:anywhere}
.m.user{align-items:flex-end}.m.user .b{background:var(--user);border-color:transparent;max-width:85%}
.b p{margin:.4em 0}pre{background:var(--code);border-radius:8px;padding:10px 12px;overflow:auto;font:13px/1.5 ui-monospace,Consolas,monospace}
code{background:var(--code);border-radius:4px;padding:0 4px;font:13px ui-monospace,Consolas,monospace}pre code{background:none;padding:0}
.b h3.mh,.b h4.mh,.b h5.mh,.b h6.mh,.tx .mh{margin:.8em 0 .3em;line-height:1.35}.b h3.mh{font-size:18px}.b h4.mh{font-size:16px}.b h5.mh,.b h6.mh{font-size:15px}
.b ul,.b ol,.tx ul,.tx ol{margin:.4em 0;padding-left:1.6em}.b li{margin:.15em 0}.b li>p{margin:.2em 0}
.b blockquote,.tx blockquote{margin:.5em 0;padding:0 12px;border-left:3px solid var(--line);color:var(--dim)}
.b hr{border:0;border-top:1px solid var(--line);margin:1em 0}.b a{color:var(--acc)}
.tbw{overflow-x:auto;margin:.4em 0 .8em}.tbw table{border-collapse:collapse;font-size:14px;min-width:50%}
.tbw th,.tbw td{border-bottom:1px solid var(--line);padding:5px 11px;text-align:left;vertical-align:top}.tbw th{font-weight:600;color:var(--dim)}.tbw tr:last-child td{border-bottom:0}
.lang{font:12px ui-monospace,Consolas,monospace;color:var(--dim);margin:.6em 0 -6px 4px}
details{margin:8px 0;color:var(--dim);font-size:13px}summary{cursor:pointer}details pre{color:var(--fg)}
.think .tx{border-left:3px solid var(--line);padding:2px 12px;margin:6px 0;color:var(--dim)}
.tools .tool{margin:8px 0 8px 12px;padding-left:10px;border-left:2px solid var(--line)}.tool .tn{color:var(--fg)}.tool details{margin:4px 0}
.tool.err{border-left-color:var(--acc)}.bad{color:var(--acc);font-size:12px}.subc{border-left:3px solid var(--acc);padding-left:12px;margin:6px 0}
footer{color:var(--dim);font-size:12px;margin-top:40px;border-top:1px solid var(--line);padding-top:10px}
"""


def to_html(raw: bytes, meta: dict) -> str:
    es = S.parse_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    title = meta.get("title") or "会话"
    body = []
    pri = _prior_payload(meta)
    for i, (h, praw, _b) in enumerate(pri):                    # 0.6.3：桌面端接续对话，早先的几段在前
        body.append(f'<h2>早先的对话 · 第 {i + 1} 段（共 {len(pri)} 段）</h2>')
        body.append(_html_entries(_rich(praw, _kid_map(meta, f"prior/{h['id']}/"))))
    if pri:
        body.append('<h2>接着的对话</h2>')
    body.append(_html_entries(_rich(raw, _kid_map(meta))))
    raw_json = json.dumps(dict({"v": 1, "agent": AGENT, "id": meta.get("id"), "sha256": sha, "size": len(raw), "title": title,
                                "cwd": meta.get("cwd"), "data": _pack(raw)}, **({"desktop": meta["desktop"]} if meta.get("desktop") else {})), ensure_ascii=False).replace("</", "<\\/")
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="generator" content="CC Session Sync {__version__}"><title>{H.escape(title)}</title><style>{CSS}</style></head><body><main>'
            f'<h1>{H.escape(title)}</h1><div class="meta">Claude Code{" · " + H.escape(meta["cwd"]) if meta.get("cwd") else ""} · '
            f'{sum(1 for e in es if e["role"] != "tool")} 条消息 · 导出于 {datetime.now():%Y-%m-%d %H:%M}</div>'
            + "".join(body) +
            f'<footer>CC Session Sync {__version__} 导出 · 文件里带着原始记录，能用 CC Session Sync 原样导回去</footer></main>'
            f'<script type="application/json" id="ccss-raw">{raw_json}</script>'
            + "".join('<script type="application/json" class="ccss-prior">' + json.dumps(dict(h, v=1, data=b), ensure_ascii=False).replace("</", "<\\/") + '</script>' for h, _r, b in pri)
            + "".join('<script type="application/json" class="ccss-sub">' + json.dumps(dict(h, data=b), ensure_ascii=False).replace("</", "<\\/") + '</script>' for h, b in _kids_payload(meta))
            + '</body></html>')


def _safe(name: str) -> str:
    return (re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", name).strip() or "session")[:60]


def export_many(items: list[dict], fmt: str = "md", label: str = "") -> dict:
    """items=[{agent, id}] 或 [{snap}]（时间线上的某一版）。一个就写一个文件，多个放进一个文件夹。"""
    if fmt not in ("md", "html"):
        raise ValueError("格式只能是 md / html")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = S.EXPORTS if len(items) == 1 else S.EXPORTS / f"{stamp}-{_safe(label or 'batch')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    files, errors = [], []
    for it in items:
        try:
            if it.get("snap"):
                raise ValueError("时间线快照导出已移除；请导出会话的当前版本")
            else:
                agent, sid = it["agent"], it["id"]
                f = S.agent_file(agent, sid)
                if not f:
                    raise FileNotFoundError("找不到会话记录文件")
                raw = f.read_bytes()
                m = S.find(agent, sid) or {}
                meta = {"id": sid, "title": m.get("title"), "cwd": m.get("cwd")}
                from . import bundle
                meta["kids"] = bundle.children(sid, f)          # 0.4.8：子代理会话一起带上
                meta["priors"] = bundle.prior_parts(sid)        # 0.6.3：桌面端接续对话早先的几段，连同它们的子代理
                meta["desktop"] = bundle.desktop_rel(sid)        # 0.6.4：侧边会话 / 派生会话的父会话
                for psid, pf in meta["priors"]:
                    meta["kids"] += [(kf, f"{bundle.PRIOR}{psid}/{rel}") for kf, rel in bundle.children(psid, pf)]
            text = to_md(raw, meta) if fmt == "md" else to_html(raw, meta)
            p = out_dir / f"{stamp}-{_safe(meta.get('title') or sid)}-{sid[:8]}.{fmt}"
            p.write_text(text, encoding="utf-8", newline="\n")
            files.append(str(p))
        except Exception as e:
            errors.append(f"{it}: {type(e).__name__}: {e}")
    return {"ok": not errors, "files": files, "dir": str(out_dir), "errors": errors, "path": files[0] if len(files) == 1 else str(out_dir)}


# ---------- 导入 ----------

USER_H = re.compile(r"^#{1,4}\s*(你|我|用户|User|Human|Me|You|Q)\b.*$", re.I | re.M)
ANY_H = re.compile(r"^#{1,4}\s*(你|我|用户|User|Human|Me|You|Q|Claude|Assistant|ChatGPT|GPT|Codex|AI|助手|Bot|A)\b.*$", re.I | re.M)


def _plain_turns(text: str, is_html: bool) -> list[tuple[str, str]]:
    if is_html:
        t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text)
        t = re.sub(r'(?is)<div class="who">(.*?)</div>', lambda m: "\n### " + re.sub("<[^>]+>", "", m.group(1)) + "\n", t)
        t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</pre>|</h\d>", "\n", t)
        t = re.sub(r"(?i)<h\d[^>]*>", "\n### ", t)
        text = H.unescape(re.sub(r"<[^>]+>", "", t))
    text = re.sub(r"(?s)^---\n.*?\n---\n", "", text)
    text = re.sub(r"(?s)<details>.*?</details>", "", text)
    heads = list(ANY_H.finditer(text))
    turns: list[tuple[str, str]] = []
    for i, h in enumerate(heads):
        body = text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)].strip()
        if not body:
            continue
        role = "user" if USER_H.match(h.group(0)) else "assistant"
        if turns and turns[-1][0] == role:
            turns[-1] = (role, turns[-1][1] + "\n\n" + body)
        else:
            turns.append((role, body))
    if not turns and text.strip():
        turns = [("user", text.strip()[:200000])]
    if turns and turns[0][0] == "assistant":
        turns.insert(0, ("user", "（以下是导入的一段对话记录）"))
    if turns[-1][0] == "user":
        turns.append(("assistant", "（导入的记录到这里为止。）"))
    return turns


def _records_from_turns(turns: list[tuple[str, str]], cwd: str, title: str) -> bytes:
    from . import timeline as TL
    sid, parent, recs = str(uuid.uuid4()), None, []
    ver, now = TL.claude_version(), time.time()
    for i, (role, text) in enumerate(turns):
        u = str(uuid.uuid4())
        r = {"parentUuid": parent, "isSidechain": False, "userType": "external", "cwd": cwd, "sessionId": sid, "version": ver,
             "gitBranch": "HEAD", "type": role, "uuid": u, "timestamp": TL.iso(now - (len(turns) - i))}
        if role == "user":
            r["message"] = {"role": "user", "content": text}
        else:
            r["message"] = {"id": "msg_mdimport_" + u.replace("-", "")[:20], "type": "message", "role": "assistant",
                            "model": "md-import", "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                            "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}}
        recs.append(r)
        parent = u
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs).encode("utf-8")


IMPORT_EXT = (".md", ".markdown", ".html", ".htm", ".jsonl")
MAX_IMPORT = None                     # 0.4.8：不再限制大小（大文件流式处理，见 bigimport）
JSONL_OK = "能导入的是 Claude Code 的会话记录，或者本程序「导出原始 jsonl」得到的文件"
UNKNOWN_JSONL = "这个 .jsonl 不是 Claude Code 的会话记录。" + JSONL_OK


def importable(name: str) -> bool:
    n = name.lower()
    return any(n.endswith(x) for x in IMPORT_EXT)


def _objs(raw: bytes, limit: int = 400) -> list:
    out = []
    for ln in raw.decode("utf-8", "replace").splitlines():
        if not ln.strip():
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            out.append(None)
        if len(out) >= limit:
            break
    return out


def check_jsonl(raw: bytes) -> None:
    """原始 jsonl 是不是 Claude Code 的会话记录；不是就报错（说明能导什么）。"""
    objs = [o for o in _objs(raw) if isinstance(o, dict)]
    if not objs:
        raise ValueError("这个 .jsonl 里没有能读的 JSON 行。" + JSONL_OK)
    if not any(o.get("type") in ("user", "assistant") and isinstance(o.get("message"), dict) and ("uuid" in o or "sessionId" in o) for o in objs):
        raise ValueError(UNKNOWN_JSONL)


def _jsonl_meta(raw: bytes, es: list[dict]) -> tuple[str | None, str | None]:
    """→ (标题, 工作目录)，尽量从记录里拿。"""
    title = cwd = None
    for o in _objs(raw, 10 ** 7):
        if not isinstance(o, dict):
            continue
        cwd = cwd or o.get("cwd")
        if o.get("type") == "custom-title" and o.get("customTitle"):
            title = o["customTitle"]
        elif o.get("type") == "summary" and o.get("summary") and not title:
            title = o["summary"]
    if not title:
        u = next((e["text"] for e in es if e["role"] == "user" and e.get("text")), "")
        title = " ".join(u.split())[:40] or None
    return title, cwd


def parse_jsonl(p: Path, raw: bytes) -> dict:
    check_jsonl(raw)
    es = S.parse_bytes(raw)
    if not any(e["role"] in ("user", "assistant") for e in es):
        raise ValueError("看着像 Claude Code 的记录，但里面一条对话消息都没有")
    title, cwd = _jsonl_meta(raw, es)
    return {"how": "lossless", "agent": AGENT, "raw": raw, "title": title or p.name.split(".")[0], "cwd": cwd, "file": str(p),
            "format": "jsonl", "messages": sum(1 for e in es if e["role"] != "tool"),
            "preview": [dict(e, text=e["text"][:600]) for e in es[:12]], "size": len(raw)}


def parse_file(path: str) -> dict:
    """读一个 .md / .html / .jsonl：→ {how: lossless|plain, raw(bytes), title, cwd, messages, preview[]}"""
    p = Path(path)
    if not importable(p.name):
        raise ValueError("只认 .md / .html / .jsonl")
    if MAX_IMPORT and p.stat().st_size > MAX_IMPORT:
        raise ValueError(f"文件太大（超过 {MAX_IMPORT // 1048576} MB）")
    if p.name.lower().endswith(".jsonl"):
        return parse_jsonl(p, p.read_bytes())
    text = p.read_text(encoding="utf-8", errors="replace")
    is_html = p.suffix.lower() in (".html", ".htm")
    title, cwd, raw, how, j = None, None, None, "plain", None
    m = RAW_HTML.search(text) if is_html else RAW_MD.search(text)
    if m:
        if is_html:
            j = json.loads(m.group(1).replace("<\\/", "</"))
            raw, title, cwd = _unpack(j["data"], j["sha256"]), j.get("title"), j.get("cwd")
        else:
            j = json.loads(m.group(1))
            raw = _unpack(m.group(2), j["sha256"])
            fm = re.match(r"(?s)^---\n(.*?)\n---\n", text)
            if fm:
                for line in fm.group(1).splitlines():
                    k, _, v = line.partition(":")
                    try:
                        v = json.loads(v.strip())
                    except Exception:
                        v = v.strip()
                    if k == "title":
                        title = v
                    elif k == "cwd":
                        cwd = v or None
        if (j.get("agent") or AGENT) != AGENT:
            raise ValueError("这是从其他应用（Codex 等）导出的会话，这个版本只导入 Claude Code 的会话")
        how = "lossless"
    if raw is None:
        h = re.search(r"(?m)^#\s+(.+)$", text) if not is_html else re.search(r"(?is)<title>(.*?)</title>", text)
        title = H.unescape(h.group(1)).strip() if h else p.stem
        turns = _plain_turns(text, is_html)
        raw = _records_from_turns(turns, cwd or str(Path.home()), title)
    es = S.parse_bytes(raw)
    kids = read_kids(text, is_html) if how == "lossless" else []     # 0.4.8：带着的子会话
    priors = read_priors(text, is_html) if how == "lossless" else []   # 0.6.3：桌面端接续对话早先的几段
    rel = (j or {}).get("desktop") if how == "lossless" else None      # 0.6.4：侧边会话的父会话
    return {"how": how, "priors": priors, "prior": len(priors), "desktop": rel if isinstance(rel, dict) else None, "agent": AGENT, "raw": raw, "title": title or p.stem, "cwd": cwd, "file": str(p),
            "messages": sum(1 for e in es if e["role"] != "tool"), "sid": (j or {}).get("id") if how == "lossless" else None,
            "kids": kids, "subs": sum(1 for _, r in kids if r.endswith(".jsonl") and r.startswith("subagents/")), "type": "main",
            "preview": [dict(e, text=e["text"][:600]) for e in es[:12]], "size": len(raw)}


def import_files(paths_: list[str], cwd: str | None = None, desktop: bool = True, dry: bool = True) -> dict:
    """导入成新的 Claude Code 会话。cwd：放进哪个项目（工作目录），不填用文件里记的 / 家目录。dry=True 只看不写。
    0.4.8：一个文件一个文件来（大的 Claude Code jsonl 流式复制），不再把整批内容同时留在内存里。"""
    from . import bigimport as BI
    rows = BI.scan(paths_)["rows"]                             # 子会话文件归到主会话下面
    if dry:
        return {"ok": all("error" not in r for r in rows), "dry": True, "rows": rows}
    good = [r for r in rows if "error" not in r]
    res = BI.run([r["file"] for r in good], cwd, desktop, rows={r["file"]: r for r in good})
    bad = [f"{r['file']}: {r['error']}" for r in rows if "error" in r]
    res["errors"] = bad + res["errors"]
    res["ok"] = not res["errors"]
    return res
