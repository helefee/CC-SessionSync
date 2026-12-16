# -*- coding: utf-8 -*-
import os, sys, pathlib, json, tempfile, time
from pathlib import Path
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
T = Path(tempfile.mkdtemp(prefix="det27-")); H = T / "home"; H.mkdir()
os.environ.update(HOME=str(H), USERPROFILE=str(H), CC_SESSIONSYNC_HOME=str(T / "ab"), APPDATA=str(H / "AppData/Roaming"), LOCALAPPDATA=str(H / "AppData/Local"))
for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "CC_SESSIONSYNC_FAKE_APPS", "CC_SESSIONSYNC_FAKE_WSL"): os.environ.pop(k, None)
from cc_sessionsync import detect
FAILS = []
def T_(c, m): print(("PASS " if c else "FAIL ") + m); c or FAILS.append(m)
U = "C:\\Users\\Friend"
cases = [
  ("claude.exe", U + "\\.local\\bin\\claude.exe", "claude", "cli", "native installer"),
  ("CLAUDE.EXE", U.upper() + "\\.LOCAL\\BIN\\CLAUDE.EXE", "", "cli", "native, upper case"),
  ("node.exe", "C:\\Program Files\\nodejs\\node.exe", '"C:\\Program Files\\nodejs\\node.exe" ' + U + "\\AppData\\Roaming\\npm\\node_modules\\@anthropic-ai\\claude-code\\cli.js --resume", "npm", "npm (node cli.js)"),
  ("Node.exe", "", "node /usr/lib/node_modules/@Anthropic-AI/claude-code/cli.mjs", "npm", "npm, mixed case, posix slashes"),
  ("claude.exe", U + "\\AppData\\Roaming\\npm\\node_modules\\@anthropic-ai\\claude-code\\bin\\claude.exe", "", "npm", "npm package native bin"),
  ("Claude.exe", U + "\\AppData\\Local\\AnthropicClaude\\app-0.14.10\\Claude.exe", "", "desktop", "desktop Squirrel"),
  ("Claude.exe", "C:\\Program Files\\WindowsApps\\Claude_0.14.10.0_x64__pzs8sxrjxfjjc\\app\\Claude.exe", "", "desktop", "desktop MSIX"),
  ("claude.exe", U + "\\AppData\\Roaming\\Claude\\claude-code\\2.1.3\\claude.exe", "", "desktop-cli", "desktop-bundled claude-code"),
  ("claude.exe", U + "\\.vscode\\extensions\\anthropic.claude-code-2.0.9-win32-x64\\resources\\native-binary\\claude.exe", "", "vscode", "VS Code ext native"),
  ("node.exe", "", "node " + U + "\\.cursor\\extensions\\anthropic.claude-code-1.0.0\\cli.js", "vscode", "Cursor ext node"),
  ("wsl.exe", "C:\\Windows\\System32\\wsl.exe", "", "wsl", "WSL"),
  ("codex.exe", "D:\\bin\\codex.exe", "codex", None, "other agents are not tracked"),
  ("node.exe", "", "node server.js", None, "unrelated node"),
  ("Code.exe", "C:\\VSCode\\Code.exe", "", None, "VS Code itself"),
]
for n, e, c, want, m in cases:
    got = detect.classify(n, e, c); T_(got == want, f"classify {m}: {got}")
def fake(ps):
    f = T / "procs.json"; f.write_text(json.dumps(ps)); os.environ["CC_SESSIONSYNC_FAKE_PROCS"] = str(f)
def sett(d):
    (T / "ab").mkdir(exist_ok=True); (T / "ab/settings.json").write_text(json.dumps(d))
# 1 nothing at all
fake([]); sett({}); r = detect.report()
T_(not r["claude"]["available"] and r["claude"]["state"] == "none" and "~/.claude" in r["claude"]["why"].replace("\\", "/"), "nothing → hidden, reason lists checked paths")
# 2 friend case: npm claude running only (no claude.exe)
fake([{"name": "node.exe", "exe": "C:\\nodejs\\node.exe", "cmd": "node C:\\npm\\node_modules\\@anthropic-ai\\claude-code\\cli.js"}])
r = detect.report(); T_(r["claude"]["available"] and r["claude"]["state"] == "running" and r["claude"]["kinds"] == ["npm"], "npm-only claude → running")
# 3 data only (no process): recent session file
fake([]); p = H / ".claude/projects/D--x"; p.mkdir(parents=True); (p / "a.jsonl").write_text("{}")
r = detect.report(); T_(r["claude"]["available"] and r["claude"]["state"] == "recent", "no process but recent sessions → shown (recent)")
os.utime(p / "a.jsonl", (time.time() - 5 * 86400,) * 2); r = detect.report()
T_(r["claude"]["available"] and r["claude"]["state"] == "data", "old data → still shown (data)")
import shutil; shutil.rmtree(H / ".claude")
# 4 CLAUDE_CONFIG_DIR
cd = T / "cfgdir"; cd.mkdir(); os.environ["CLAUDE_CONFIG_DIR"] = str(cd); r = detect.report()
T_(r["claude"]["available"] and r["claude"]["dirs"][0]["label"].startswith("环境变量"), "CLAUDE_CONFIG_DIR checked + counts"); del os.environ["CLAUDE_CONFIG_DIR"]
# 5 MSIX virtualized dir
m = H / "AppData/Local/Packages/Claude_pzs8sxrjxfjjc/LocalCache/Roaming/Claude/claude-code-sessions/a/o"; m.mkdir(parents=True); (m / "local_1.json").write_text("{}")
r = detect.report(); T_(r["claude"]["available"] and any("MSIX" in d["label"] and d["exists"] for d in r["claude"]["dirs"]), "MSIX virtualized dir found")
from cc_sessionsync import claude_sync
_p = sys.platform; sys.platform = "win32"
try: T_("Packages" in str(claude_sync.claude_app_dir()), "claude_app_dir falls back to MSIX path when %APPDATA%\\Claude missing")
finally: sys.platform = _p
shutil.rmtree(H / "AppData/Local/Packages")
# 6 always show + manual dir
sett({"claude_show": "always"}); r = detect.report(); T_(r["claude"]["available"] and r["claude"]["state"] == "forced", "always-show override")
md = T / "mydir"; (md / "projects/p").mkdir(parents=True); (md / "projects/p/s.jsonl").write_text("{}")
sett({"claude_dir": str(md)}); r = detect.report(); T_(r["claude"]["available"] and r["claude"]["dirs"][0]["label"] == "设置里指定的" and r["claude"]["state"] == "recent", "manual data dir")
sett({})
# 7 WSL running, claude inside WSL
fake([{"name": "wslhost.exe", "exe": "C:\\Windows\\System32\\wslhost.exe"}]); W = T / "wsl"; (W / "Ubuntu/home/u/.claude/projects/p").mkdir(parents=True)
(W / "Ubuntu/home/u/.claude/projects/p/s.jsonl").write_text("{}")
os.environ.update(CC_SESSIONSYNC_FAKE_WSL="Ubuntu", CC_SESSIONSYNC_WSL_ROOT=str(W)); r = detect.report()
T_(r["claude"]["available"] and r["claude"]["state"] == "recent" and "WSL" in r["claude"]["why"] and any(d["label"] == "WSL Ubuntu" and d["exists"] for d in r["claude"]["dirs"]), "WSL: dirs inside the distro found")
del os.environ["CC_SESSIONSYNC_FAKE_WSL"]
# 8 denied processes counted, never crash
fake([{"name": "node.exe", "denied": True}, {"name": "claude.exe", "exe": U + "\\.local\\bin\\claude.exe"}]); r = detect.report()
T_(r["procs"]["denied"] == 1 and r["claude"]["running"], "access-denied counted, others still matched")
# 9 diag text: masked home, Claude Code only
t = detect.text(r); T_(str(H) not in t and "~" in t and "[Claude Code]" in t and "Codex" not in t, "diag text masks home, Claude Code only")
print("FAILS", FAILS)
sys.exit(1 if [v for k, v in list(globals().items()) if k in ("fails", "FAILS") and v] else 0)
