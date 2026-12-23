# -*- coding: utf-8 -*-
"""0.4.8：会话的「类型和关系」跟着导出 / 导入走（主会话 + 子代理会话）。

Claude Code 把子代理（Task / Agent 工具）的记录放在主会话旁边：
  projects/<项目>/<会话号>.jsonl                       主会话
  projects/<项目>/<会话号>/subagents/agent-<id>.jsonl  子代理（isSidechain=true，agentId，sessionId=主会话号）
  projects/<项目>/<会话号>/subagents/agent-<id>.meta.json（有的版本有）、<会话号>/tool-results/…（大的工具输出）
  老版本：projects/<项目>/agent-<id>.jsonl（sessionId=主会话号）

「导出原始 jsonl」：主文件照旧是一个 .jsonl（别的工具也能直接用）；有子会话的，旁边多一个同名文件夹
  <导出文件名>.ccss/  ←  manifest.json（ccss-bundle/1：类型 main/subagent、主会话号、agentId、标题、工作目录）+ 子会话文件（相对路径不变）
.md / .html 导出：子会话的原始记录也藏在文件里（ccss-sub:v1 块），一样能无损导回来。
0.6.3：桌面端的「接续」对话（登记里 priorCliSessionIds，老的在前）：早先的记录文件也一起导出——
  .jsonl 放在 <导出文件>.ccss/prior/<会话号>.jsonl（它旁边的子代理等放在 prior/<会话号>/ 下），manifest 里 prior 列出顺序；
  .md / .html 藏在 ccss-prior:v1 块里（它的子代理是路径带 prior/<会话号>/ 前缀的 ccss-sub 块）。
  导入：早先的几段各写成一个新会话，当前这段的「派生自」改指新的会话号，桌面端登记里 priorCliSessionIds 也是新的。
0.6.4：桌面端的侧边会话 / 派生会话（登记里 spawnedFrom）：导出时记下父会话的命令行会话号（parent_cli）和 spawnedFrom 的其余字段
  （.md / .html 在原始记录的头里，.jsonl 在 manifest 的 main.desktop）；导入时父会话在本机、或者这一批一起导入了，就把关系接上，
  不在就照旧显示为独立会话。
导入：子会话写到新会话的 <新会话号>/subagents/ 下，sessionId 统一换成新会话号，agentId 不动（主会话里的 agentId 也不动），
Claude Code 里照样是「主会话 + 子代理」的层级。批量 / 文件夹导入时，子会话文件归到它的主会话下，不会被当成单独的会话导入。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path


SIDE = ".ccss"
FORMAT = "ccss-bundle/1"


def sidecar_dir(export_file: Path) -> Path:
    return export_file.with_name(export_file.name + SIDE)


def _first_obj(f: Path, n: int = 40) -> dict:
    """前几行里第一条带 sessionId 的记录。"""
    try:
        with open(f, "rb") as fh:
            for i, ln in enumerate(fh):
                if i >= n:
                    break
                try:
                    o = json.loads(ln)
                except Exception:
                    continue
                if isinstance(o, dict) and o.get("sessionId"):
                    return o
    except OSError:
        pass
    return {}


def _sub_info(f: Path, rel: str, parent: str) -> dict:
    o = _first_obj(f)
    aid = o.get("agentId") or (f.stem[6:] if f.stem.startswith("agent-") else f.stem)
    meta = {}
    mf = f.with_name(f.stem + ".meta.json")
    if mf.exists():
        try:
            meta = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    return {"path": rel, "type": "subagent", "agentId": aid, "parent": parent, "size": f.stat().st_size,
            "agentType": meta.get("agentType") or meta.get("subagent_type"), "title": meta.get("description") or meta.get("title")}


# ---------- 找子会话 ----------

def claude_children(main: Path, sid: str) -> list[tuple[Path, str]]:
    """主会话文件旁边属于它的文件 → [(文件, 相对路径)]：<会话号>/ 下面的全部（子代理、meta、tool-results…）+ 老版本的 agent-*.jsonl。"""
    out: list[tuple[Path, str]] = []
    d = main.parent / sid
    if d.is_dir():
        out += [(f, f.relative_to(d).as_posix()) for f in sorted(d.rglob("*")) if f.is_file()]
    have = {r for _, r in out}
    for f in sorted(main.parent.glob("agent-*.jsonl")):                 # 老版本：放在项目目录顶层
        if f"subagents/{f.name}" not in have and _first_obj(f).get("sessionId") == sid:
            out.append((f, f"subagents/{f.name}"))
    return out


def children(sid: str, main: Path) -> list[tuple[Path, str]]:
    try:
        return claude_children(main, sid)
    except Exception:
        return []


def manifest(sid: str, kids: list[tuple[Path, str]], title: str | None, cwd: str | None, main_name: str) -> dict:
    subs, extra = [], []
    for f, rel in kids:
        if f.name.endswith(".jsonl") and rel.startswith("subagents/"):
            subs.append(_sub_info(f, rel, sid))
        else:
            extra.append({"path": rel, "size": f.stat().st_size})
    return {"format": FORMAT, "agent": "claude", "main": {"file": main_name, "id": sid, "type": "main", "title": title, "cwd": cwd},
            "children": subs, "files": extra}


# ---------- 0.6.3：桌面端的接续对话 ----------

PRIOR = "prior/"


def prior_parts(sid: str) -> list[tuple[str, Path]]:
    """桌面端登记里这个对话早先的记录文件（priorCliSessionIds，老的在前）→ [(会话号, 文件)]；已经被清理掉的跳过。"""
    from . import sessions as S
    try:
        regs = S._claude_registry().get(sid) or []
    except Exception:
        return []
    ids: list[str] = []
    for r in sorted(regs, key=lambda r: -len(r["data"].get("priorCliSessionIds") or [])):
        for x in r["data"].get("priorCliSessionIds") or []:
            if isinstance(x, str) and x and x != sid and x not in ids:
                ids.append(x)
    out = []
    for x in ids:
        f = S.claude_file(x)
        if f:
            out.append((x, f))
    return out


def desktop_rel(sid: str) -> dict | None:
    """0.6.4：桌面端登记里这个会话是不是某个会话的侧边会话 / 派生会话 → {spawnedFrom: 除父登记号外的字段, parent_cli, parent_title}"""
    from . import sessions as S, claude_sync as C
    try:
        regs = S._claude_registry().get(sid) or []
        cur = C.visible_key()
    except Exception:
        return None
    for r in sorted(regs, key=lambda r: r["key"] != cur):          # 当前账号的登记优先
        sf = C._spawn(r["data"])
        if not sf:
            continue
        psid, d = sf["sessionId"], Path(r["path"]).parent
        pdata = None
        try:
            pdata = json.loads((d / C._parent_name(psid)).read_text(encoding="utf-8"))
        except Exception:
            for f in d.glob("local_*.json"):
                try:
                    j = json.loads(f.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if psid in (j.get("sessionId"), j.get("cliSessionId")) or j.get("sessionId") == "local_" + psid:
                    pdata = j
                    break
        pc = (pdata or {}).get("cliSessionId")
        if isinstance(pc, str) and pc and pc != sid:
            return {"spawnedFrom": {k: v for k, v in sf.items() if k != "sessionId"}, "parent_cli": pc,
                    "parent_title": (pdata or {}).get("title") or sf.get("title") or sf.get("name")}
    return None


def split_prior(kids: list) -> tuple[list, dict[str, list]]:
    """带回来的文件里，prior/<会话号>/… 是早先那几段的子代理等：分出来 → (当前这段的, {会话号: [(源, 相对路径)]})"""
    mine, pri = [], {}
    for src, rel in kids:
        if rel.startswith(PRIOR):
            psid, _, rest = rel[len(PRIOR):].partition("/")
            if rest:
                pri.setdefault(psid, []).append((src, rest))
            continue
        mine.append((src, rel))
    return mine, pri


# ---------- 导出 ----------

def export_sidecar(sid: str, main: Path, out: Path, title: str | None = None, cwd: str | None = None) -> dict | None:
    """有子会话、或者是桌面端的接续对话，就在导出文件旁边建 <导出文件>.ccss/ 文件夹；都没有就什么也不做。"""
    kids = children(sid, main)
    priors = prior_parts(sid)
    drel = desktop_rel(sid)
    if not kids and not priors and not drel:
        return None
    d = sidecar_dir(out)
    d.mkdir(parents=True, exist_ok=True)
    files = list(kids)
    for psid, pf in priors:
        files.append((pf, f"{PRIOR}{psid}.jsonl"))
        files += [(f, f"{PRIOR}{psid}/{rel}") for f, rel in children(psid, pf)]
    for f, rel in files:
        t = d / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, t)
    man = manifest(sid, kids, title, cwd, out.name)
    man["prior"] = [{"id": psid, "file": f"{PRIOR}{psid}.jsonl"} for psid, _ in priors]
    if drel:
        man["main"]["desktop"] = drel
    (d / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"dir": str(d), "subs": len(man["children"]), "files": len(files), "prior": len(priors), "side": bool(drel)}


# ---------- 导入：一个主文件带了哪些子会话 ----------

def find(p: Path, sid: str | None) -> dict:
    """导入时：这个主文件带的子会话 → {"kids": [(文件, 相对路径)], "children": [...清单...], "where": 说明}"""
    d = sidecar_dir(p)
    if d.is_dir():
        kids = [(f, f.relative_to(d).as_posix()) for f in sorted(d.rglob("*")) if f.is_file() and f.name != "manifest.json"]
        try:
            man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        except Exception:
            man = manifest(sid or "", [k for k in kids if not k[1].startswith(PRIOR)], None, None, p.name)
        prior = []                                             # 0.6.3：早先那几段，按 manifest 的顺序（老的在前）
        for e in man.get("prior") or []:
            rel = e.get("file") or ""
            if isinstance(e.get("id"), str) and rel.startswith(PRIOR) and ".." not in rel and (d / rel).is_file():
                prior.append((e["id"], d / rel))
        kids = [k for k in kids if not any(k[1] == f"{PRIOR}{ps}.jsonl" for ps, _ in prior)]
        rel = (man.get("main") or {}).get("desktop")
        return {"kids": kids, "children": man.get("children") or [], "where": d.name, "prior": prior, "desktop": rel if isinstance(rel, dict) else None}
    if sid and p.stem == sid:               # 直接从 Claude Code 的项目目录里选的原始文件
        kids = claude_children(p, sid)
        if kids:
            return {"kids": kids, "children": manifest(sid, kids, None, None, p.name)["children"], "where": sid, "prior": []}
    return {"kids": [], "children": [], "where": None, "prior": []}


def rewrite_line(ln: bytes, old: str | None, new: str) -> bytes:
    """子会话的一行：sessionId（= 主会话号）换成新的，别的不动。"""
    s = ln.strip()
    if not s:
        return b""
    if old:
        pat = b'"sessionId":"' + old.encode() + b'"'
        if s.count(pat) == 1:
            return s.replace(pat, b'"sessionId":"' + new.encode() + b'"') + b"\n"
    try:
        j = json.loads(s)
    except Exception:
        return s + b"\n"
    if isinstance(j, dict) and "sessionId" in j and (old is None or j["sessionId"] == old):
        j["sessionId"] = new
    return json.dumps(j, ensure_ascii=False).encode("utf-8") + b"\n"


def write_claude_kids(kids: list, old_sid: str | None, new_sid: str, dst_dir: Path, led: dict, stop=lambda: False) -> int:
    """把子会话写到 <项目>/<新会话号>/ 下（只换会话号，其余原样）。kids：[(Path 或 bytes, 相对路径)]。→ 写了几个子会话"""
    if not kids:
        return 0
    dst_dir.mkdir(parents=True, exist_ok=True)
    led["steps"].append({"t": "created", "path": str(dst_dir)})   # 撤回时整个文件夹挪进回收站
    n = 0
    for src, rel in kids:
        if stop():
            from .bigimport import Cancelled
            raise Cancelled()
        t = dst_dir / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        is_sub = rel.endswith(".jsonl") and rel.startswith("subagents/")
        if not is_sub:                                           # meta.json、tool-results…：原样
            if isinstance(src, (bytes, bytearray)):
                t.write_bytes(src)
            else:
                shutil.copyfile(src, t)
            continue
        old = old_sid
        lines = src.splitlines(True) if isinstance(src, (bytes, bytearray)) else None
        with open(t, "wb") as fo:
            if lines is not None:
                for ln in lines:
                    fo.write(rewrite_line(ln, old, new_sid))
            else:
                with open(src, "rb") as fi:
                    for ln in fi:
                        fo.write(rewrite_line(ln, old, new_sid))
        n += 1
    return n
