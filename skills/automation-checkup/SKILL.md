---
name: automation-checkup
description: "只读体检常浩 Mac 自建的 launchd、Hermes、crontab 任务和常驻服务，排查漏跑、漏报或机器人无响应。不改文件、不启停，点名处理须逐条确认。整机体检和云端工作流另走。"
hooks:
  PreToolUse:
    - matcher: "Bash|Monitor|Edit|Write|mcp__terminal__run_in_terminal|mcp__plugin_desktop-commander_desktop-commander__start_process"
      hooks:
        - type: command
          command: "python3 \"$HOME/.claude/skills/automation-checkup/scripts/confirm_gate.py\""
metadata:
  version: "2.0.0"
  governance:
    network: none
    external-writes: required
    destructive-actions: guarded
    credentials: none
    dependencies:
      - python3
---

# 自动化体检

把常浩 Mac 上自建的定时任务和常驻服务查一遍，告诉他哪些停了、为什么、坏了影响什么、要不要管。

## 边界

- 体检和回复全程只读：不加载、不卸载、不重启、不结束进程，不改也不挪文件。
- 体检时不运行任何 `hermes` 命令，一跑就会触发它自己的启动维护；他点名要动 Hermes 任务的，先把这一点告诉他。不读进程的环境变量，`ps e` 会露出登录令牌。
- 他点名处理哪条，一次一条：说清做什么、会不会对外发东西、怎么回退，他同意才动。
- 他说「都处理」「你看着办」，只有挪文件的整理项可以列一张清单一次确认。重启、手动触发、重新加载、改配置，仍然一条一条问。
- 不删，只挪到 `~/Library/LaunchAgents.retired/<今天日期>/`，在那里的 `说明.txt` 记一行怎么挪回。
- 原因在项目代码或依赖里的不在这里修，按那个项目自己的流程走。
- 改 `config.json` 先给他看改什么。

## 走法

```bash
python3 ~/.claude/skills/automation-checkup/scripts/checkup.py   # Codex 用 ~/.agents/skills/…
```
