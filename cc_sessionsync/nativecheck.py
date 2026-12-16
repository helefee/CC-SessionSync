# -*- coding: utf-8 -*-
"""导入后自检（0.4.1）：刚写好的会话，按 Claude Code 自己读会话的规矩再读一遍，有问题就写进结果里。

  每行一个 JSON；uuid / parentUuid 连成一条链；sessionId 和文件名一致；内容块的类型、图片（base64、类型、≤5 MB）；
  每个 tool_use 的结果必须就在下一条用户消息里（Claude 的接口就是这么要求的），不能有对不上的 tool_result；文字块不能是空的。
只读，不改任何东西；一行一行读，几百 MB 的会话也不整份进内存。"""
from __future__ import annotations

import base64
import json
from datetime import datetime
from pathlib import Path

IMG_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
IMG_MAX = 5 * 1024 * 1024            # 单张（解码后）：Claude 的上限是 5 MB


def _b64_ok(data, mt) -> str | None:
    if mt not in IMG_TYPES:
        return f"图片类型 {mt} 不认识"
    try:
        raw = base64.b64decode(str(data or ""), validate=True)
    except Exception:
        return "图片的 base64 解不开"
    if not raw:
        return "图片是空的"
    if len(raw) > IMG_MAX:
        return "图片超过 5 MB"
    return None


def _time_ok(ts) -> bool:
    try:
        datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def check_claude(f: Path) -> dict:
    issues: list[str] = []
    sid = Path(f).stem
    seen, prev_tools = set(), None
    n, last_type, has_title = 0, None, False
    with open(f, "rb") as fh:                                  # 0.4.8：一行一行读，几百 MB 的会话也不整份进内存
        for i, ln in enumerate(fh):
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except Exception:
                issues.append(f"第 {i + 1} 行不是 JSON")
                continue
            if not isinstance(r, dict):
                issues.append(f"第 {i + 1} 行不是对象")
                continue
            if r.get("type") == "custom-title":
                has_title = True
            if r.get("type") not in ("user", "assistant"):
                continue
            where = f"第 {n + 1} 条消息"
            if r.get("sessionId") != sid:
                issues.append(f"{where}：sessionId 和文件名不一致")
            u = r.get("uuid")
            if not isinstance(u, str) or u in seen:
                issues.append(f"{where}：uuid 缺了或重复")
            p = r.get("parentUuid")
            if (n == 0 and p is not None) or (n > 0 and p not in seen):
                issues.append(f"{where}：parentUuid 接不上前一条")
            seen.add(u)
            if not _time_ok(r.get("timestamp")):
                issues.append(f"{where}：时间解不开")
            m = r.get("message") or {}
            if m.get("role") != r["type"]:
                issues.append(f"{where}：message.role 和 type 不一致")
            c = m.get("content")
            blocks = [{"type": "text", "text": c}] if isinstance(c, str) else c if isinstance(c, list) else None
            if blocks is None:
                issues.append(f"{where}：content 既不是文字也不是列表")
                blocks = []
            ok_types = {"text", "image", "tool_result", "document"} if r["type"] == "user" else {"text", "tool_use", "thinking", "redacted_thinking"}
            results, uses = set(), set()
            for b in blocks:
                t = b.get("type") if isinstance(b, dict) else None
                if t not in ok_types:
                    issues.append(f"{where}：内容块类型 {t} 不该出现在 {r['type']} 消息里")
                    continue
                if t == "text" and not (isinstance(b.get("text"), str) and b["text"].strip()):
                    issues.append(f"{where}：有空的文字块（Claude 接口会拒绝）")
                if t == "image":
                    s_ = b.get("source") or {}
                    e = "图片不是 base64" if s_.get("type") != "base64" else _b64_ok(s_.get("data"), s_.get("media_type"))
                    if e:
                        issues.append(f"{where}：{e}")
                if t == "tool_use":
                    if not (isinstance(b.get("id"), str) and b["id"] and isinstance(b.get("name"), str) and isinstance(b.get("input"), dict)):
                        issues.append(f"{where}：tool_use 缺 id / name / input")
                    uses.add(b.get("id"))
                if t == "tool_result":
                    results.add(b.get("tool_use_id"))
                    rc = b.get("content")
                    if not (isinstance(rc, str) and rc.strip() or isinstance(rc, list) and rc):
                        issues.append(f"{where}：tool_result 是空的")
            if r["type"] == "user":
                if prev_tools and not prev_tools <= results:
                    issues.append(f"{where}：前一条的工具调用没有全部在这里给结果")
                if results - (prev_tools or set()):
                    issues.append(f"{where}：有 tool_result 对不上前一条的工具调用")
                prev_tools = None
            else:
                if prev_tools:
                    issues.append(f"{where}：工具调用后面没有紧跟结果")
                prev_tools = uses or None
            n, last_type = n + 1, r["type"]
            if len(issues) > 200:
                break
    if not n:
        issues.append("一条消息都没有")
    if prev_tools:
        issues.append("最后停在工具调用上，没有结果")
    if n and last_type != "assistant":
        issues.append("最后一条不是助手的回复（接着聊时历史会接不上）")
    if not has_title:
        issues.append("没有标题记录")
    return {"ok": not issues, "issues": issues[:30], "by": "按 Claude Code 的会话规矩"}
