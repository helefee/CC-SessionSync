# -*- coding: utf-8 -*-
"""造一套假的 Claude 数据（两个 Claude 账号、几段 Claude Code 会话、用量），给界面截图和手工测试用。
用法：python tests/demo_env.py <目录> [--serve 8799]   —— 只写 <目录>，不碰真实数据。
--serve：设好环境变量后在那个端口起界面（不开浏览器）。"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
NOW = datetime.now(timezone.utc).replace(microsecond=0)
U = lambda: str(uuid.uuid4())


def env_for(T: Path) -> dict:
    H = T / "home"
    return dict(HOME=str(H), USERPROFILE=str(H), XDG_CONFIG_HOME=str(T / "cfg"), APPDATA=str(T / "cfg"), LOCALAPPDATA=str(T / "la"),
                CLAUDE_CONFIG_DIR=str(H / ".claude"), CODEX_HOME=str(H / ".codex"), CC_SESSIONSYNC_HOME=str(T / "ss"),
                CC_SESSIONSYNC_FAKE_APP=str(T / "desktop-running"),
                CC_SESSIONSYNC_FAKE_PROCS=str(T / "noprocs.json"),
                CC_SESSIONSYNC_NO_WATCHER="1", CC_SESSIONSYNC_KEYSTORE="file", PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                CC_SESSIONSYNC_UPDATE_URL=(T / "release.json").as_uri())


def iso(d: datetime) -> str:
    return d.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def claude_transcript(f: Path, sid: str, cwd: str, turns: list[tuple[str, str]], when: datetime, model="claude-sonnet-4-5"):
    f.parent.mkdir(parents=True, exist_ok=True)
    L, parent = [], None
    for i, (q, a) in enumerate(turns):
        t = when + timedelta(minutes=3 * i)
        u = U()
        L.append({"type": "user", "uuid": u, "parentUuid": parent, "sessionId": sid, "cwd": cwd, "timestamp": iso(t), "version": "2.1.0",
                  "message": {"role": "user", "content": q}})
        m = U()
        L.append({"type": "assistant", "uuid": m, "parentUuid": u, "sessionId": sid, "cwd": cwd, "timestamp": iso(t + timedelta(seconds=40)),
                  "requestId": "req_" + U()[:12],
                  "message": {"id": "msg_" + U()[:12], "role": "assistant", "model": model, "type": "message",
                              "content": [{"type": "text", "text": a}],
                              "usage": {"input_tokens": 1200 + 37 * i, "output_tokens": 380 + 11 * i,
                                        "cache_creation_input_tokens": 5200 if i == 0 else 600, "cache_read_input_tokens": 18000 + 900 * i}}})
        parent = m
    f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in L) + "\n", encoding="utf-8")
    t = (when + timedelta(minutes=3 * len(turns))).timestamp()
    os.utime(f, (t, t))


def agentic_transcript(f: Path, sid: str, cwd: str, when: datetime, model="claude-sonnet-4-5"):
    """截图用：像真的 agent 那样多轮调用工具的 Claude Code 会话（每次调用都有 usage，缓存逐步变大），外加一个子代理。"""
    import random
    rnd = random.Random(11)
    plan = [("结账页偶尔重复扣款，帮我查一下", [["Grep", "Read"], ["Read", "Read"], ["Bash"], ["Edit"], ["Bash"], []]),
            ("顺便补上单测", [["Read"], ["Write"], ["Bash"], ["Edit", "Bash"], []]),
            ("把改动总结成 PR 描述", [["Bash"], []])]
    L, parent, t, ctx = [], None, when, 9000
    for q, steps in plan:
        u = U()
        L.append({"type": "user", "uuid": u, "parentUuid": parent, "sessionId": sid, "cwd": cwd, "timestamp": iso(t), "version": "2.1.0",
                  "message": {"role": "user", "content": q}})
        parent, fresh = u, 1800 + rnd.randint(0, 900)
        for j, tools in enumerate(steps):
            t += timedelta(seconds=rnd.randint(6, 40))
            out = rnd.randint(150, 700) if tools else rnd.randint(900, 2400)
            cw = fresh + rnd.randint(200, 2600)
            content = [{"type": "text", "text": "先看一下相关代码。" if j == 0 else ("改好了，测试全过。" if not tools else "继续。")}]
            ids = []
            for n in tools:
                ids.append("toolu_" + U()[:12])
                content.append({"type": "tool_use", "id": ids[-1], "name": n, "input": {"path": "src/checkout.ts"} if n != "Bash" else {"command": "npm test"}})
            m = U()
            L.append({"type": "assistant", "uuid": m, "parentUuid": parent, "sessionId": sid, "cwd": cwd, "timestamp": iso(t), "requestId": "req_" + U()[:12],
                      "message": {"id": "msg_" + U()[:12], "role": "assistant", "model": model, "type": "message", "content": content,
                                  "stop_reason": "tool_use" if tools else "end_turn",
                                  "usage": {"input_tokens": rnd.randint(3, 40) if j else fresh, "output_tokens": out, "cache_read_input_tokens": ctx,
                                            "cache_creation_input_tokens": cw, "cache_creation": {"ephemeral_5m_input_tokens": cw, "ephemeral_1h_input_tokens": 0}}}})
            parent, ctx = m, ctx + cw
            if tools:
                t += timedelta(seconds=rnd.randint(2, 25))
                r = U()
                L.append({"type": "user", "uuid": r, "parentUuid": parent, "sessionId": sid, "cwd": cwd, "timestamp": iso(t),
                          "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "content": "ok"} for i in ids]}})
                parent = r
        t += timedelta(minutes=rnd.randint(2, 6))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in L) + "\n", encoding="utf-8")
    sub, st = f.with_suffix("") / "subagents" / "agent-explore.jsonl", when + timedelta(seconds=30)
    sub.parent.mkdir(parents=True, exist_ok=True)
    S = []
    for k in range(3):
        st += timedelta(seconds=12)
        S.append({"type": "assistant", "uuid": U(), "sessionId": sid, "cwd": cwd, "isSidechain": True, "timestamp": iso(st), "requestId": "req_" + U()[:12],
                  "message": {"id": "msg_" + U()[:12], "model": "claude-haiku-4-5-20251001", "content": [{"type": "tool_use", "id": "toolu_" + U()[:10], "name": "Grep", "input": {}}] if k < 2 else [],
                              "usage": {"input_tokens": 2400 if k == 0 else 20, "output_tokens": 220, "cache_read_input_tokens": 3000 * k, "cache_creation_input_tokens": 2500}}})
    sub.write_text("\n".join(json.dumps(x) for x in S) + "\n", encoding="utf-8")
    os.utime(f, (t.timestamp(), t.timestamp()))


def build(T: Path, extra: bool = False) -> dict:
    """extra=True（截图用）：再加一个商店版目录里的团队号、一个只在命令行用过的会话、账号名缓存。"""
    H = T / "home"
    H.mkdir(parents=True, exist_ok=True)
    (T / "noprocs.json").write_text("[]")
    A1, O1, A2, O2 = U(), U(), U(), U()
    root = T / "cfg/Claude/claude-code-sessions"
    talks = [
        ("重构支付模块的回调", "/work/shop", [("支付回调总是超时，帮我看看 webhook 处理", "先看 handlers/pay.py：同步调用了下游接口，改成丢队列。"),
                                       ("顺便加个重试", "加了指数退避重试，最多 5 次。")]),
        ("给 README 写英文版", "/work/cc-tools", [("把 README 翻成英文", "写好了 README.en.md。")]),
        ("排查 CI 偶发失败", "/work/shop", [("CI 里 test_orders 偶尔挂", "是时区相关：用了本地时间，改成 UTC 后稳定了。"),
                                       ("再跑十遍确认", "跑了 10 遍全过。"), ("提个 PR", "开好了 #42。")]),
        ("数据库迁移脚本", "/work/infra", [("写个把 orders 表拆成两张的迁移", "写好了 0042_split_orders.py，带回滚。")]),
        ("登录页暗色模式", "/work/web", [("登录页加暗色模式", "加了 prefers-color-scheme，按钮和输入框都调了。")]),
        ("周报脚本", "/work/infra", [("每周一自动汇总 PR", "写了 weekly.py，用 gh api 拉数据。")]),
    ]
    sessions = []
    for i, (title, cwd, turns) in enumerate(talks):
        sid = U()
        slug = cwd.replace("/", "-")
        when = NOW - timedelta(days=i * 2 + 1, hours=i)
        claude_transcript(H / ".claude/projects" / slug / f"{sid}.jsonl", sid, cwd, turns, when,
                          model="claude-opus-4-1" if i == 2 else "claude-sonnet-4-5")
        sessions.append((sid, title, cwd, when))
    # 旧号 A1 有 4 个，新号 A2（桌面端当前）有 2 个
    for k, (sid, title, cwd, when) in enumerate(sessions):
        a, o = (A1, O1) if k < 4 else (A2, O2)
        d = root / a / o
        d.mkdir(parents=True, exist_ok=True)
        ms = int(when.timestamp() * 1000)
        (d / f"local_{U()}.json").write_text(json.dumps({"sessionId": f"local_{k}", "cliSessionId": sid, "title": title, "cwd": cwd,
                                                          "createdAt": ms, "lastActivityAt": ms + 600000, "isArchived": False}, ensure_ascii=False), encoding="utf-8")
    # 第三个账号：商店版（MSIX）虚拟化目录里的一个团队号，有 1 个会话；再来一个只在命令行用过的会话（→ 未知账号）
    A3, O3 = U(), U()
    sid3 = U()
    if extra:
        w3 = NOW - timedelta(days=4, hours=5)
        claude_transcript(H / ".claude/projects/-work-mobile" / f"{sid3}.jsonl", sid3, "/work/mobile",
                          [("App 启动白屏", "是 splash 里同步读了配置，改成异步。"), ("加个启动耗时埋点", "加好了，上报到 /metrics。")], w3)
        d3 = T / "la/Packages/Claude_pzs8sxrjxfjjc/LocalCache/Roaming/Claude/claude-code-sessions" / A3 / O3
        d3.mkdir(parents=True, exist_ok=True)
        ms3 = int(w3.timestamp() * 1000)
        (d3 / f"local_{U()}.json").write_text(json.dumps({"sessionId": "local_m", "cliSessionId": sid3, "title": "App 启动白屏", "cwd": "/work/mobile",
                                                           "createdAt": ms3, "lastActivityAt": ms3 + 600000, "isArchived": False}, ensure_ascii=False), encoding="utf-8")
        sid4 = U()
        claude_transcript(H / ".claude/projects/-work-scratch" / f"{sid4}.jsonl", sid4, "/work/scratch",
                          [("随手写个正则：匹配手机号", "^1[3-9]\\d{9}$")], NOW - timedelta(hours=7))
        sid6 = U()
        agentic_transcript(H / ".claude/projects/-work-shop" / f"{sid6}.jsonl", sid6, "/work/shop", NOW - timedelta(hours=2))
        ssd = T / "ss"
        ssd.mkdir(parents=True, exist_ok=True)
        (ssd / "claude-accounts.json").write_text(json.dumps({A1: {"email": "old.account@example.com", "name": "Old Account", "from": "demo"},
                                                              A3: {"email": "team@corp.example", "name": "Team Corp", "from": "demo"}}), encoding="utf-8")
        # 用量图表（截图用）：各会话的子代理记录里放两周的请求，多个模型 / 项目；不会出现在会话列表里
        import random
        rnd = random.Random(7)
        models = [("claude-opus-5-5", 5), ("claude-sonnet-5-5", 3), ("claude-haiku-4-5-20251001", 2)]
        for k, (sid, title, cwd, when) in enumerate(sessions):
            sub = H / ".claude/projects" / cwd.replace("/", "-") / sid / "subagents" / "agent-demo.jsonl"
            sub.parent.mkdir(parents=True, exist_ok=True)
            L = []
            for n in range(60 + 25 * (k % 3)):
                t = NOW - timedelta(days=rnd.uniform(0, 14) ** 1.15 % 14, minutes=rnd.uniform(0, 600))
                m = rnd.choices([x for x, _ in models], [w for _, w in models])[0]
                cw = rnd.randint(0, 9000)
                L.append({"type": "assistant", "uuid": U(), "sessionId": sid, "cwd": cwd, "isSidechain": True, "timestamp": iso(t), "requestId": "req_" + U()[:12],
                          "message": {"id": "msg_" + U()[:12], "model": m, "stop_reason": "end_turn", "usage": {
                              "input_tokens": rnd.randint(5, 900), "output_tokens": rnd.randint(200, 6000), "cache_read_input_tokens": rnd.randint(20000, 220000),
                              "cache_creation_input_tokens": cw, "cache_creation": {"ephemeral_5m_input_tokens": cw // 3, "ephemeral_1h_input_tokens": cw - cw // 3}}}})
            sub.write_text("\n".join(json.dumps(x) for x in L) + "\n", encoding="utf-8")
        if os.environ.get("CCSS_DEMO_BIGRATIO"):       # 截图 / 复现用：真实世界的极端比例（缓存读 2.5B、缓存写 73M、新输入 1.2 万，最近 11 个小时）
            bsid, bcwd = sessions[0][0], sessions[0][2]
            bf = H / ".claude/projects" / bcwd.replace("/", "-") / bsid / "subagents" / "agent-bigratio.jsonl"
            bf.parent.mkdir(parents=True, exist_ok=True)
            rb, L = random.Random(11), []
            for n in range(5828):
                t = NOW - timedelta(hours=rb.triangular(0, 11, 8), seconds=rb.uniform(0, 60))
                out = rb.randint(300, 2750); th = int(out * rb.uniform(.3, .58)); cw = rb.randint(2000, 23000)
                L.append({"type": "assistant", "uuid": U(), "sessionId": bsid, "cwd": bcwd, "isSidechain": True, "timestamp": iso(t), "requestId": "req_" + U()[:12],
                          "message": {"id": "msg_" + U()[:12], "model": "claude-opus-5-5", "stop_reason": "end_turn", "usage": {
                              "input_tokens": rb.choice((1, 1, 2, 2, 3, 4)), "output_tokens": out, "output_tokens_details": {"thinking_tokens": th},
                              "cache_read_input_tokens": rb.randint(250000, 612000), "cache_creation_input_tokens": cw,
                              "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": cw}}}})
            bf.write_text("\n".join(json.dumps(x) for x in L) + "\n", encoding="utf-8")
        # API 模式（3P）：桌面端的 Claude-3p 目录，设备号 + 占位组织；一个能打开的会话、一个对话文件已经没了的
        P3 = T / "la/Claude-3p"
        dev = "d838cbef-0000-4c1c-987b-000000000001"
        (P3 / "configLibrary").mkdir(parents=True, exist_ok=True)
        (P3 / "ant-did").write_text(base64.b64encode(dev.encode()).decode())
        (P3 / "configLibrary/_meta.json").write_text('{"appliedId":"demo"}')
        (P3 / "configLibrary/demo.json").write_text(json.dumps({"inferenceProvider": "gateway", "inferenceGatewayApiKey": "sk-demo-NOT-SHOWN", "inferenceGatewayBaseUrl": "https://gw.example.invalid"}))
        (P3 / "claude_desktop_config.json").write_text(json.dumps({"deploymentMode": "1p"}))
        b3 = P3 / "claude-code-sessions" / dev / "00000000-0000-4000-8000-000000000001"
        b3.mkdir(parents=True, exist_ok=True)
        sid5, w5 = U(), NOW - timedelta(days=2, hours=3)
        claude_transcript(H / ".claude/projects/-work-gateway" / f"{sid5}.jsonl", sid5, "/work/gateway",
                          [("用公司网关跑一下这个脚本", "跑完了：12 个用例全过。")], w5, model="claude-sonnet-4-6")
        for nm, sid, title, w in (("a", sid5, "网关上试跑脚本", w5), ("b", U(), "以前在网关上聊的（文件没了）", NOW - timedelta(days=9))):
            ms5 = int(w.timestamp() * 1000)
            (b3 / f"local_{U()}.json").write_text(json.dumps({"sessionId": "local_3p" + nm, "cliSessionId": sid, "title": title, "cwd": "/work/gateway",
                                                              "model": "claude-sonnet-4-6", "createdAt": ms5, "lastActivityAt": ms5 + 600000, "isArchived": False}, ensure_ascii=False), encoding="utf-8")
    else:
        A3 = None
    ldb = T / "cfg/Claude/Local Storage/leveldb"
    ldb.mkdir(parents=True, exist_ok=True)
    (ldb / "000003.log").write_bytes(b'{"eventName":"e","clientTimestamp":"%s","accountUuid":"%s","organizationUuid":"%s"}'
                                     % (iso(NOW).encode(), A2.encode(), O2.encode()))
    (H / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": A2, "organizationUuid": O2, "emailAddress": "zhang.wei@example.com",
                                                                  "displayName": "Zhang Wei"}}), encoding="utf-8")
    (H / ".claude/settings.json").write_text(json.dumps({"model": "sonnet"}), encoding="utf-8")
    (T / "release.json").write_text(json.dumps({"tag_name": "v9.9.9", "name": "v9.9.9", "draft": False, "prerelease": False,
                                                 "html_url": "https://github.com/helefee/CC-SessionSync/releases/tag/v9.9.9",
                                                 "body": "- （演示用的假版本）\n- 修：托盘菜单偶尔不刷新",
                                                 "published_at": iso(NOW - timedelta(hours=3)),
                                                 "assets": [{"name": "CCSessionSync-Setup-9.9.9.exe", "size": 31457280,
                                                             "browser_download_url": "https://example.invalid/CCSessionSync-Setup-9.9.9.exe"},
                                                            {"name": "CCSessionSync-Setup-9.9.9.exe.sha256", "size": 90,
                                                             "browser_download_url": "https://example.invalid/CCSessionSync-Setup-9.9.9.exe.sha256"}]}),
                                   encoding="utf-8")
    return {"A1": A1, "A2": A2, "A3": A3, "sessions": sessions}


if __name__ == "__main__":
    T = Path(sys.argv[1]).resolve()
    info = build(T, extra="--serve" in sys.argv or "--extra" in sys.argv)
    if "--serve" in sys.argv:
        port = sys.argv[sys.argv.index("--serve") + 1]
        env = dict({k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "CODEX_", "CC_SESSIONSYNC_")) or k in ("CC_SESSIONSYNC_FAKE_INSTALL", "CC_SESSIONSYNC_FAKE_PROCTABLE", "CC_SESSIONSYNC_SYNC_DELAY")}, **env_for(T))
        os.execvpe(sys.executable, [sys.executable, "-m", "cc_sessionsync", "ui", "--port", port, "--no-browser"],
                   dict(env, PYTHONPATH=str(HERE.parent)))
    print(json.dumps({"dir": str(T), "accounts": [info["A1"], info["A2"]]}))
