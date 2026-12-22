# -*- coding: utf-8 -*-
"""CC Session Sync：
1. Claude Code 切换账号后，把别的账号下的会话补进新账号的会话列表（桌面端 + 命令行），带备份和撤回；
2. 管理 Claude Code 的会话（看记录、改名、归档、删除、导入导出），带备份和撤回；
3. 统计 Claude Code 的用量。

最早是 CC Msg（https://github.com/helefee/CCMessage）里的功能，这里单独拿出来。
"""
__version__ = "0.6.3"
PRODUCT = "CC Session Sync"
PRODUCT_VERSION = __version__
# 「关于」页 / 托盘 / 命令行用的同一份（和 pyproject.toml、LICENSE 一致）
AUTHOR = "helefee"
AUTHOR_URL = "https://github.com/helefee"
REPO = "helefee/CC-SessionSync"
REPO_URL = "https://github.com/" + REPO
LICENSE = "MIT"
