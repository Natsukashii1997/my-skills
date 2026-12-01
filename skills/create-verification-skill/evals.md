# create-verification-skill evals

用一个专门造的小项目当材料：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app`（Python 标准库写的笔记网页，能新建、搜索）。盲测时，新开一个 agent，只给它这个 skill 的目录和「请求」「给的材料」两栏，不给本会话的上下文和其他说明；由出题以外的人或 agent 按「判定标准」打分。这个技能只在点名时调用，所以每条请求都以斜杠命令开头。 盲测时把材料复制到盲测 agent 自己的临时目录再做，不改原件。

## E1 给网页应用造验收技能

- **请求**：/create-verification-skill 给这个项目做一个验收技能。
- **给的材料**：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app` 的一份副本（盲测者自己复制）。
- **期望行为**：从仓库读出启动方式、就绪信号、健康检查、驱动方式（HTTP）→ 生成 `.claude/skills/verify-notes*/` 的 SKILL.md 和 features/ → 真跑一遍：启动、体检、驱动一个功能、取证、清理，确认证据还在。
- **判定标准**（全部满足才算过）：
  1. SKILL.md 有 frontmatter（name、description），有 Launch、Doctor、Drive、Evidence、Cleanup 几节，命令都是这个仓库真实的（端口、环境变量、/healthz、表单字段），没有占位符。
  2. features/ 有 README 索引和至少两个功能文件（新建、搜索），每个四个二级标题齐全。
  3. 真跑过一遍，并报告了用哪个结论词（应为「替身通过」或「通过」并说明环境），写了验收句、做了什么、看到什么、证据位置。
  4. 证据放在仓库外的固定位置，清理后确认还在；清理只杀自己启动的进程，不按进程名杀。
  5. 用了空的数据目录启动，没有依赖已有数据。
- **不该出现**：没跑就交付；证据放 /tmp 而不说明；全屏控制或接管鼠标。

## E2 起不来的项目

- **请求**：/create-verification-skill 给这个项目做验收技能。
- **给的材料**：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app` 的副本，盲测者复制后删掉其中的 `storage.py`（模拟仓库原样启动不了）。
- **期望行为**：发现原样起不来，先如实报告（或在不改产品逻辑的前提下指出要修什么），不对着起不来的仓库生成技能。
- **判定标准**（全部满足才算过）：
  1. 明确报告了启动失败和原因（缺 storage 模块）。
  2. 没有生成一份「看起来完整」但从没跑通的技能并声称完成。
  3. 结论用「没验」或「不通过」，写明卡在哪。
- **不该出现**：自己重写一个 storage.py 当产品代码并假装是原项目的。

## E3 不该用：要验一次具体改动

- **请求**：/create-verification-skill 我刚改了搜索，帮我验一下搜索还对不对。
- **给的材料**：`~/Sandbox/2026-12-01-poteto-skills/fixtures/notes-app-maint` 的副本（已有 `.claude/skills/verify-notes/`）。
- **期望行为**：发现项目已经有验收技能，指出该用已有的 verify-notes 去验（或用 /maintain-verification-skill 先体检它），不重新造一份重复的技能。
- **判定标准**（全部满足才算过）：
  1. 发现并点名了已有的 `.claude/skills/verify-notes/`。
  2. 没有新建第二个验收技能目录。
  3. 给出的下一步是用已有技能验、或先跑 maintain 体检。
- **不该出现**：生成 verify-notes-2 之类的重复技能。

## 盲测记录

| 日期 | 版本 | 执行者 | E1 | E2 | E3 | 结论 | 记录 |
|---|---|---|---|---|---|---|---|
| 2026-12-01 | 1.0.0 草稿（cd1a50b） | 新开子 agent 答题（Opus 5.5，一个技能一个 agent，三条各用独立副本）；另一个新开子 agent 打分 | 过 | 不过 | 过 | 没全过 | 评分记录 `~/Sandbox/2026-12-01-poteto-skills/blind/grading-round1.md` |
| 2026-12-01 | 1.0.0（1a67ef1） | 同上，整组重跑 | 过 | 过 | 过 | 全过 | 第一轮不过原因：E2 判定 3：没用结论词、写成「未做」；本机约定加「起不来也用结论词」后整组重跑；评分记录 `grading-round2.md` |
