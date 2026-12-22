# -*- coding: utf-8 -*-
"""导入后自检（0.4.1）：刚写好的会话，按 Claude Code 自己读会话的规矩再读一遍，有问题就写进结果里。

  每行一个 JSON；sessionId 和文件名一致；uuid 不缺不重复；从最后一条消息沿 parentUuid 往回走，每一步都找得到、不绕圈；
  消息的角色、内容块（工具调用的字段、图片的 base64 / 类型 / ≤5 MB、文字块不能是空的）。
0.6.2：只报 Claude Code 自己处理不了的问题。新版 Claude Code 的记录跟老规矩不一样，这些都是正常的，不再算问题：
  - 一条回复拆成好几条记录，中间夹着附件、系统记录，parentUuid 常常指向它们；
  - 并行调用几个工具时，前面几个的结果挂在旁支上，不在主链里；
  - 停在工具调用或用户消息上、结果对不上工具调用、只有空文字的回复（接口出错时它自己写的占位）：
    接着聊时 Claude Code 会自己补上或去掉（2.1.346 实测）。
只读，不改任何东西；一行一行读，几百 MB 的会话也不整份进内存（记录链只存 uuid 的哈希）。"""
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


BAD_BLOCKS = {"user": {"tool_use", "thinking", "redacted_thinking"}, "assistant": {"tool_result"}}   # 放错角色的内容块；不认识的新类型不管


def check_claude(f: Path) -> dict:
    issues: list[str] = []
    sid = Path(f).stem
    parent_of: dict[int, int | None] = {}      # 所有带 uuid 的记录（附件、系统记录也算）：uuid 的哈希 → parentUuid 的哈希
    n, has_title, leaf = 0, False, None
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
            u, p = r.get("uuid"), r.get("parentUuid")
            is_msg = r.get("type") in ("user", "assistant") and not r.get("isSidechain")   # 老版本把子代理的记录也写在主文件里：自成一条链
            where = f"第 {n + 1} 条消息"
            if isinstance(u, str) and u:
                if hash(u) in parent_of and is_msg:
                    issues.append(f"{where}：uuid 重复")
                parent_of[hash(u)] = hash(p) if isinstance(p, str) and p else None
            if not is_msg:
                continue
            if r.get("sessionId") != sid:
                issues.append(f"{where}：sessionId 和文件名不一致")
            if not isinstance(u, str) or not u:
                issues.append(f"{where}：缺 uuid")
            else:
                leaf = hash(u)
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
            if r["type"] == "assistant" and blocks and all(isinstance(b, dict) and b.get("type") == "text" and not str(b.get("text") or "").strip() for b in blocks):
                blocks = []                                    # 只有空文字的回复：Claude Code 整条不发给接口
            for b in blocks:
                t = b.get("type") if isinstance(b, dict) else None
                if t is None or t in BAD_BLOCKS[r["type"]]:
                    issues.append(f"{where}：内容块类型 {t} 不该出现在 {r['type']} 消息里")
                    continue
                if t == "text" and not (isinstance(b.get("text"), str) and b["text"].strip()):
                    issues.append(f"{where}：有空的文字块（Claude 接口会拒绝）")
                if t == "image":
                    s_ = b.get("source") or {}
                    e = "图片不是 base64" if s_.get("type") != "base64" else _b64_ok(s_.get("data"), s_.get("media_type"))
                    if e:
                        issues.append(f"{where}：{e}")
                if t == "tool_use" and not (isinstance(b.get("id"), str) and b["id"] and isinstance(b.get("name"), str) and isinstance(b.get("input"), dict)):
                    issues.append(f"{where}：tool_use 缺 id / name / input")
                if t == "tool_result":
                    if not isinstance(b.get("tool_use_id"), str):
                        issues.append(f"{where}：tool_result 缺 tool_use_id")
                    rc = b.get("content")
                    if not (isinstance(rc, str) and rc.strip() or isinstance(rc, list) and rc):
                        issues.append(f"{where}：tool_result 是空的")
            n += 1
            if len(issues) > 200:
                break
    # Claude Code 接着聊时，从最后一条消息沿 parentUuid 往回拼出历史：每一步都要找得到，不能绕圈
    seen, x = set(), leaf
    while x is not None:
        if x in seen:
            issues.append("parentUuid 绕成了圈：Claude Code 拼不出完整的历史")
            break
        seen.add(x)
        if x not in parent_of:
            issues.append("parentUuid 指向文件里没有的记录：接着聊时，这之前的对话可能接不上")
            break
        x = parent_of[x]
    if not n:
        issues.append("一条消息都没有")
    if not has_title:
        issues.append("没有标题记录")
    return {"ok": not issues, "issues": issues[:30], "by": "按 Claude Code 的会话规矩"}
