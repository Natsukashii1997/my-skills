# automation-checkup 修订记录

版本号写在 SKILL.md frontmatter 的 `metadata.version`，和这里最上面一条一致。升版本规则见仓库 `templates/CHANGELOG.md`；每次升版本后重跑 evals。还没过准入（闸 2），所以是 0.x；0.2.1 及以前按 git 提交补记。

## 0.2.2 - 2026-12-08

ai-landing-method 退役（my-skills#197，常浩 2026-12-08「直接退役了吧」）。

- 改动：description「不适用」里飞书多维表格、飞书工作流等云端自动化的设计或诊断，原来写「用 ai-landing-method」，改成「不归本 skill，直接对话处理」。适用范围不变。
- 新增：按 AGENTS.md「存量 skill 下次改动时先补三样」补上版本号、本修订记录和 `evals.md`（4 条，其中 2 条是不该用的）。

## 0.2.1 - 2026-11-30

- 改动：任务显示名换成统一后的项目名（d07219d，my-skills#156）。

## 0.2.0 - 2026-11-20

- 新增：任务该跑没跑、晚点或失败时，自动附上那段时间 `pmset` 的睡眠记录；核对网关代理变量名（e190bdd，my-skills#113 复盘 P9、#119）。

## 0.1.1 - 2026-11-07

- 改动：description「不适用」里云端自动化的设计或诊断改为交给 ai-landing-method（两份 lumiedu skill 退役，c23059c，my-skills#55）。

## 0.1.0 - 2026-11-05

- 新增：只读检查本机 launchd 任务、hermes 定时任务和 crontab，出「需要处理 / 注意 / 正常」三档报告，和上次对比（1286fe9，my-skills#30）。
