# -*- coding: utf-8 -*-
"""写入 Claude Code 会话的薄封装（导入用）。

时间线 UI / 快照恢复 / 版本浏览已移除；本模块只保留：
- write_claude_session / register_desktop / _finish_regs / _claude_records_from
- 写会话要用的小工具：项目目录名（和 Claude Code 一样的规则）、版本号、桌面端登记条目
供 bigimport / 文件导入把 .md/.html/.jsonl 写成新的 Claude Code 会话。
磁盘上的 sessions.sqlite 不删；删除会话前 sessions.backup() 仍可能写入。
账号同步的备份与「同步记录」撤销走另一套（~/.cc-sessionsync 同步账本），与本模块无关。
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import apps
from . import sessions as S

DEFAULT_VERSION = "2.1.302"
KEEP_KEYS = ("model", "effort", "sessionSettings", "permissionMode", "remoteMcpServersConfig",
             "chromePermissionMode", "cliBinaryPin")


# ---------- 小工具：项目目录名、版本号、桌面端登记 ----------

def _js_hash(s: str) -> int:
    """Claude Code 的字符串哈希（按 UTF-16 码元的 Java 式 31 进制，32 位有符号）。"""
    h = 0
    b = s.encode("utf-16-le")
    for i in range(0, len(b), 2):
        h = (h * 31 + (b[i] | b[i + 1] << 8)) & 0xFFFFFFFF
    return h - (1 << 32) if h & 0x80000000 else h


def _b36(n: int) -> str:
    n = abs(n)
    s = ""
    while True:
        n, r = divmod(n, 36)
        s = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + s
        if not n:
            return s


def project_slug(cwd: str) -> str:
    """和 Claude Code 一样把工作目录变成 ~/.claude/projects 下的文件夹名：非字母数字换成 -，太长截到 200 再加哈希。"""
    s = re.sub(r"[^A-Za-z0-9]", "-", cwd)
    return s if len(s) <= 200 else f"{s[:200]}-{_b36(_js_hash(cwd))}"


def norm_cwd(cwd: str | None) -> str:
    c = str(cwd or "").strip()
    if c.startswith("\\\\?\\"):
        c = c[4:]
    if len(c) > 3 and c.endswith(("\\", "/")):
        c = c[:-1]
    return c


def iso(ts) -> str:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(timezone.utc) \
            .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except Exception:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def claude_version() -> str:
    """本机最近一份 Claude Code 会话记录里的版本号（新记录写同一个版本，免得太老被认不出）。"""
    try:
        fs = sorted((S.claude_home() / "projects").glob("*/*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:5]
    except OSError:
        fs = []
    for f in fs:
        try:
            with open(f, "rb") as fh:
                for i, line in enumerate(fh):
                    if i > 50:
                        break
                    v = json.loads(line).get("version")
                    if v:
                        return v
        except Exception:
            continue
    return DEFAULT_VERSION


def _desktop_target() -> dict | None:
    from . import claude_sync
    fs = claude_sync.folders()
    if not fs:
        return None
    key = claude_sync.current_key("desktop")
    return next((f for f in fs if f["key"] == key), None) or fs[0]


def _desktop_entry(tdir: Path, cli_sid: str, cwd: str, title: str, mtime: float, prior: list | None = None) -> dict:
    """桌面端会话列表里的一条新登记；模型等设置照抄最近那个会话的。"""
    tmpl = {}
    try:
        fs = sorted(tdir.glob("local_*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        tmpl = json.loads(fs[0].read_text(encoding="utf-8")) if fs else {}
    except (OSError, ValueError):
        pass
    ms = int(mtime * 1000)
    e = {**{k: tmpl[k] for k in KEEP_KEYS if k in tmpl}, "sessionId": f"local_{uuid.uuid4()}", "cliSessionId": cli_sid,
         "cwd": cwd, "originCwd": cwd, "lastActivityAt": ms, "lastFocusedAt": ms, "createdAt": ms, "isArchived": False,
         "title": title, "titleSource": "user"}
    if prior:                                                  # 0.6.3：接续对话早先的几段（老的在前），桌面端会接起来显示
        e["priorCliSessionIds"] = list(prior)
    return e


def resume_cmd(cwd: str, sid: str) -> str:
    q = f'"{cwd}"' if any(c in cwd for c in ' &()') else cwd
    return f"cd {q} && claude --resume {sid}"


# ---------- 写 ----------

def remap_derived(j: dict, remap: dict | None) -> None:
    """0.6.3：「派生自」记录里指向一起导入的早先几段的会话号，换成它们的新会话号。"""
    if remap and j.get("type") == "derived-from" and isinstance(j.get("sessions"), list):
        for s in j["sessions"]:
            if isinstance(s, dict) and s.get("id") in remap:
                s["id"] = remap[s["id"]]


def _claude_records_from(data: bytes, new_sid: str, title: str, remap: dict | None = None) -> tuple[list[str], str | None]:
    """→ (jsonl 各行, 工作目录)：换会话号、换标题，其余原样。"""
    lines, cwd = [], None
    for line in data.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        try:
            j = json.loads(line)
        except Exception:
            lines.append(line)
            continue
        if isinstance(j, dict):
            cwd = cwd or j.get("cwd")
            if "sessionId" in j:
                j["sessionId"] = new_sid
            if j.get("type") == "custom-title":
                continue                                       # 老标题不要了，下面加新的
            remap_derived(j, remap)
        lines.append(json.dumps(j, ensure_ascii=False))
    lines.append(json.dumps({"type": "custom-title", "customTitle": title, "sessionId": new_sid}, ensure_ascii=False))
    return lines, cwd


def write_claude_session(data: bytes, title: str, cwd: str | None, led: dict, desktop: bool = True,
                         remap: dict | None = None, prior: list | None = None) -> dict:
    """写一个新的 Claude Code 会话；desktop=True 时在当前账号的桌面端列表登记（开着就排队）。
    0.6.3：remap = 早先几段 旧会话号→新会话号；prior = 登记里的 priorCliSessionIds（新的会话号，老的在前）。"""
    sid = str(uuid.uuid4())
    lines, cwd2 = _claude_records_from(data, sid, title, remap)
    cwd = norm_cwd(cwd or cwd2) or str(Path.home())
    f = S.claude_home() / "projects" / project_slug(cwd) / f"{sid}.jsonl"
    S._atomic(f, ("\n".join(lines) + "\n").encode("utf-8"))
    led["steps"].append({"t": "created", "path": str(f)})
    try:                                                       # 新会话也进备份库
        with S._db_lock:
            c = S._db()
            S._store(c, "claude", sid, f, "restored")
            c.commit()
            c.close()
    except Exception:
        pass
    res = {"id": sid, "file": str(f), "cwd": cwd, "title": title, "resume": resume_cmd(cwd, sid)}
    if desktop:
        reg = {"sid": sid, "cwd": cwd, "title": title, "mtime": time.time()}
        if prior:
            reg["prior"] = list(prior)
        led.setdefault("regs", []).append(reg)
        res["desktop"] = "pending"
    return res


def register_desktop(op: str, regs: list[dict]) -> dict:
    """在当前账号的桌面端会话列表里登记（桌面端没开时才调；开着由 apps 排队，等退出后在后台进程里调）。"""
    d = S.OPS / op
    led = json.loads((d / "ledger.json").read_text(encoding="utf-8"))
    t = _desktop_target()
    if not t:
        return {"ok": False, "error": "没找到桌面端的会话列表文件夹（没装 Claude 桌面端？）；命令行 claude --resume 照样能用"}
    tdir = Path(t["path"])
    done = []
    for r in regs:
        e = _desktop_entry(tdir, r["sid"], r["cwd"], r["title"], r["mtime"], r.get("prior"))
        p = tdir / f"{e['sessionId']}.json"
        S._atomic(p, json.dumps(e, ensure_ascii=False, indent=1).encode("utf-8"))
        led["steps"].append({"t": "created", "path": str(p)})
        done.append(e["sessionId"])
    led["desktop"] = {"key": t["key"], "entries": done}
    S._save_led(d, led)
    return {"ok": True, "registered": len(done), "folder": t["key"]}


def _finish_regs(od: Path, led: dict) -> dict | None:
    regs = led.get("regs") or []
    S._save_led(od, led)
    if not regs:
        return None
    return apps.run_or_defer("claude", "desktop-register", {"op": od.name, "regs": regs}, f"在桌面端登记 {len(regs)} 个恢复的会话")
