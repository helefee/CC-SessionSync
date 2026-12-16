# -*- coding: utf-8 -*-
"""数据目录。缺省 ~/.cc-sessionsync：设置（settings.json）、同步备份（claude-sync-bak/）、
排队（pending-jobs.json）、回收站（trash/）都在这里。

    CC_SESSIONSYNC_HOME   改数据目录
    CLAUDE_CONFIG_DIR     和 Claude Code 自己认的一样
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parent
HOME = Path(os.environ.get("CC_SESSIONSYNC_HOME") or Path.home() / ".cc-sessionsync")
HOME.mkdir(parents=True, exist_ok=True)


def _set_dir(k: str) -> str | None:
    """settings.json 里手动指定的数据目录（「诊断」里选的）。环境变量优先。"""
    try:
        v = json.loads((HOME / "settings.json").read_text(encoding="utf-8")).get(k) or ""
        return v if v and Path(v).is_dir() else None
    except Exception:
        return None


CLAUDE_HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or _set_dir("claude_dir") or Path.home() / ".claude")
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or _set_dir("codex_dir") or Path.home() / ".codex")   # 只给 legacy.py 用：把 0.3.4 以前改过的 Codex 配置恢复原样

FROZEN = "__compiled__" in globals() or getattr(sys, "frozen", False)


def _exe_path() -> str:
    """编译版自己的 exe 完整路径（Nuitka 里 sys.executable 是程序目录下一个并不存在的 python.exe，还可能是 8.3 短路径）。"""
    p = sys.argv[0]
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        b = ctypes.create_unicode_buffer(32768)
        if k.GetModuleFileNameW(None, b, 32768):
            p = b.value
        if k.GetLongPathNameW(p, b, 32768):
            p = b.value
    return os.path.abspath(p)


EXE = _exe_path() if FROZEN else sys.executable      # 安装版：CCSessionSync.exe 的完整路径
APP_DIR = Path(EXE).parent if FROZEN else None


def self_cmd(*args: str) -> list[str]:
    """再起一个自己跑子命令（排队等桌面端退出的后台进程、取 key 命令用）：安装版是 CCSessionSync.exe <子命令>。"""
    if FROZEN:
        return [EXE, *args]
    return [sys.executable, "-m", "cc_sessionsync", *args]


def self_cwd() -> str:
    return str(PKG.parent)
