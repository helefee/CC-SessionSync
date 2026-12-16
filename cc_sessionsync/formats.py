# -*- coding: utf-8 -*-
"""格式自检（0.3.8）：Claude Code 的会话记录格式是不是本程序认识的那种；变了就说清楚哪儿变了、有几个会话读不出来，
而不是悄悄少几个会话。

一项结果：{agent, name, status: ok | fail | absent（warn 只在自检自己出错时用）, format, read, raw, unread, issues[], fix}
- ok：格式认识，会话都读得出来；
- fail：有会话读不出来；
- absent：没装 / 没数据，不提示。

只读，每个文件只读开头一小段。结果缓存一分钟；签名（问题种类）变了才发一次通知。"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import paths

STATE = paths.HOME / "formats.json"
NAMES = {"claude": "Claude Code"}
SAMPLE = 120                  # 最多看最近的多少个文件
HEAD = 256 * 1024             # 每个文件最多读开头多少字节

CLAUDE_CONV = {"user", "assistant"}

_cache: dict = {"at": 0.0, "res": None}


def _r(agent: str, status: str, fmt: str = "", read: int | None = None, raw: int | None = None, issues: list | None = None, fix: str = "") -> dict:
    unread = max(0, (raw or 0) - (read or 0)) if raw is not None and read is not None else None
    return {"agent": agent, "name": NAMES[agent], "status": status, "format": fmt, "read": read, "raw": raw, "unread": unread,
            "issues": issues or [], "fix": fix}


def _newest(files, n: int = SAMPLE) -> list[Path]:
    fs = []
    for f in files:
        try:
            fs.append((f.stat().st_mtime, f))
        except OSError:
            pass
    fs.sort(key=lambda x: -x[0])
    return [f for _, f in fs[:n]]


def _lines(f: Path, limit: int = HEAD) -> list[bytes]:
    with open(f, "rb") as fh:
        b = fh.read(limit)
    ls = b.splitlines()
    if len(b) == limit and ls:
        ls = ls[:-1]                       # 最后一行可能被截断
    return [x for x in ls if x.strip()]


# ---------- 看格式 ----------

def probe_claude() -> dict:
    root = paths.CLAUDE_HOME / "projects"
    if not root.is_dir():
        return _r("claude", "absent")
    files = _newest(root.glob("*/*.jsonl"))
    if not files:
        return _r("claude", "absent")
    bad, noconv, shape, types = 0, 0, 0, {}
    for f in files:
        try:
            ls = _lines(f)
        except OSError:
            bad += 1
            continue
        if not ls:
            continue
        ok_json, conv = 0, 0
        for ln in ls:
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            ok_json += 1
            t = d.get("type")
            types[t] = types.get(t, 0) + 1
            if t in CLAUDE_CONV:
                m = d.get("message")
                if not isinstance(m, dict) or not isinstance(m.get("content"), (str, list)):
                    shape += 1
                else:
                    conv += 1
        if ok_json < len(ls) / 2:
            bad += 1
        elif not conv and any(t in CLAUDE_CONV for t in types):
            noconv += 1
    issues, st = [], "ok"
    if bad:
        issues.append(f"{bad} 个记录文件大半行不是 JSON（格式变了或文件写坏了）")
        st = "fail"
    if shape:
        issues.append(f"{shape} 条问 / 答记录没有 message.content（字段改名了？）")
        st = "fail"
    unread = bad + (noconv if shape else 0)
    return _r("claude", st, f"jsonl（看了最近 {len(files)} 个文件）", len(files) - unread, len(files), issues,
              "" if st == "ok" else "可能是 Claude Code 新版本改了记录格式：先升级 CC Session Sync；还不行把「诊断 → 复制诊断报告」发给作者")


PROBES = {"claude": probe_claude}


def check(agent: str) -> dict:
    try:
        return PROBES[agent]()
    except Exception as e:                       # 自检自己出错不能拖垮别的
        return _r(agent, "warn", "", None, None, [f"自检出错：{type(e).__name__}: {e}"], "")


def check_all(max_age: float = 60, force: bool = False) -> dict:
    if not force and _cache["res"] and time.time() - _cache["at"] < max_age:
        return _cache["res"]
    t0 = time.time()
    items = [check(a) for a in PROBES]
    bad = [x for x in items if x["status"] in ("warn", "fail")]
    sig = "|".join(sorted(f"{x['agent']}:{x['status']}:{len(x['issues'])}" for x in bad))
    res = {"items": items, "problems": len(bad), "fail": sum(1 for x in bad if x["status"] == "fail"), "sig": sig,
           "time": time.time(), "ms": int((time.time() - t0) * 1000)}
    _cache.update(at=time.time(), res=res)
    _notify(res)
    return res


def _notify(res: dict) -> None:
    """有新问题（签名变了）时记一条事件 / 通知；同样的问题不重复提醒。"""
    try:
        prev = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    except Exception:
        prev = {}
    if res["sig"] == prev.get("sig"):
        return
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"sig": res["sig"], "time": res["time"], "seen": prev.get("seen") if res["sig"] == prev.get("seen_sig") else None},
                                    ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    if not res["sig"]:
        return
    try:
        from . import events
        bad = [x for x in res["items"] if x["status"] in ("warn", "fail")]
        events.add("format", "会话格式变了：" + "、".join(x["name"] for x in bad),
                   "；".join(f"{x['name']}：{x['issues'][0]}" for x in bad if x["issues"])[:300], {"page": "diag"})
    except Exception:
        pass


def seen() -> dict:
    """用户点了「知道了」：同样的问题不再在顶上提示（诊断里照样看得到）。"""
    res = check_all()
    try:
        STATE.write_text(json.dumps({"sig": res["sig"], "time": res["time"], "seen": True, "seen_sig": res["sig"]}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return {"ok": True}


def banner() -> dict | None:
    """顶上提示条用：有问题且没点过「知道了」时给一个简短说明。"""
    res = check_all()
    if not res["problems"]:
        return None
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        st = {}
    if st.get("seen") and st.get("seen_sig") == res["sig"]:
        return None
    bad = [x for x in res["items"] if x["status"] in ("warn", "fail")]
    return {"level": "fail" if res["fail"] else "warn", "apps": [x["name"] for x in bad],
            "unread": sum(x["unread"] or 0 for x in bad), "sig": res["sig"],
            "text": "；".join(f"{x['name']}：{x['issues'][0]}" for x in bad if x["issues"])}


def selfcheck_items() -> list[dict]:
    """给「诊断自检」用的条目（没装的应用不出现）。"""
    out = []
    for x in check_all(force=True)["items"]:
        if x["status"] == "absent":
            continue
        n = f"{x['read']} 个会话读得出来" if x["read"] is not None else ""
        if x["unread"]:
            n += f"，{x['unread']} 个读不出来"
        det = "；".join(filter(None, [x["format"], n] + x["issues"]))
        out.append({"id": f"format-{x['agent']}", "name": f"{x['name']} 存储格式", "status": {"ok": "pass"}.get(x["status"], x["status"]),
                    "detail": det, "fix": x["fix"]})
    return out
